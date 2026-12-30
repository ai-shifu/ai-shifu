"""The lesson SDK reader keeps retries, bounded delivery and request ownership."""

from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from contextvars import ContextVar
from threading import Event
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from flaskr.api import llm
from flaskr.api.llm import async_stream, sdk_stream
from flaskr.api.llm.async_stream import LessonStream

from tests.common.fixtures.llm_routes import install_llm_routes

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from concurrent.futures import Future
    from threading import Condition

pytestmark = pytest.mark.no_mock_llm


def _stream() -> object:
    return llm._iter_stream_with_precontent_retry(
        SimpleNamespace(logger=Mock()),
        "openai/test",
        "test",
        [{"role": "user", "content": "question"}],
        {"custom_llm_provider": "openai"},
        {"max_tokens": 1024, "extra_body": {"store": True}, "store": True},
        provider_key="openai",
        tool_calls_are_output=True,
        lesson_stream=True,
    )


def _frame(text: str = "", **fields: object) -> SimpleNamespace:
    delta = SimpleNamespace(content=text, **fields)
    choice = SimpleNamespace(delta=delta, finish_reason=None)
    return SimpleNamespace(id="lesson", choices=[choice])


def test_async_setup_uses_the_same_rate_limit_and_privacy_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reissue exactly once here, with the same routing and storage settings."""
    calls = []
    waits = []

    class LimitedError(Exception):
        status_code = 429
        response = SimpleNamespace(headers={"retry-after": "2"})

    async def completion(**kwargs: object) -> AsyncIterator[object]:
        calls.append(kwargs)
        if len(calls) == 1:
            raise LimitedError

        async def reply() -> AsyncIterator[object]:
            yield _frame("answer")

        return reply()

    monkeypatch.setattr(llm.litellm, "acompletion", completion, raising=False)
    monkeypatch.setattr(llm, "_wait_before_retry", lambda delay, _: waits.append(delay))
    assert [x.choices[0].delta.content for x in _stream()] == ["answer"]
    assert waits == [2.0]
    assert len(calls) == 2
    assert (
        calls[0]
        == calls[1]
        == {
            "model": "openai/responses/test",
            "messages": [{"role": "user", "content": "question"}],
            "stream": True,
            "custom_llm_provider": "openai",
            "max_tokens": 1024,
            "store": False,
            "extra_body": {},
        }
    )


@pytest.mark.parametrize("output", ["text", "tool"])
def test_errors_drain_ready_output_and_never_replay_after_content(
    monkeypatch: pytest.MonkeyPatch, output: str
) -> None:
    """Abandoned hidden reasoning stays hidden even when several frames are ready."""
    calls = []
    closed = []
    visible = (
        _frame("first")
        if output == "text"
        else _frame(
            tool_calls=[{"index": 0, "id": "a", "function": {"name": "remember"}}]
        )
    )

    async def completion(**_kwargs: object) -> AsyncIterator[object]:
        index = len(calls)
        calls.append(index)

        async def reply() -> AsyncIterator[object]:
            try:
                if index == 0:
                    yield _frame(reasoning_content="hidden")
                else:
                    yield visible
                    yield _frame("last")
                message = "interrupted"
                raise ConnectionError(message)
            finally:
                closed.append(index)

        return reply()

    monkeypatch.setattr(
        llm, "_retryable_stream_error_types", lambda: (ConnectionError,)
    )
    monkeypatch.setattr(llm.litellm, "acompletion", completion, raising=False)
    seen = []
    with pytest.raises(ConnectionError, match="interrupted"):
        seen.extend(_stream())
    assert calls == closed == [0, 1]
    assert seen[0] is visible
    assert [x.choices[0].delta.content for x in seen[1:]] == ["last"]


def test_close_releases_a_full_buffer_and_keeps_first_frame_separate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A paused consumer cannot make the SDK read arbitrarily far ahead."""
    monkeypatch.setattr(async_stream, "_BUFFER_SIZE", 2)
    full, closed = Event(), Event()
    seen = []

    async def completion(**_kwargs: object) -> AsyncIterator[int]:
        async def reply() -> AsyncIterator[int]:
            try:
                for i in range(100):
                    seen.append(i)
                    if i == 2:
                        full.set()
                    yield i
            finally:
                closed.set()

        return reply()

    monkeypatch.setattr(llm.litellm, "acompletion", completion, raising=False)
    source = LessonStream(None)
    stream = iter(source)
    try:
        assert next(stream) == 0
        assert seen == [0]
        assert next(stream) == 1
        assert full.wait(2)
        assert 3 <= len(seen) <= 4
    finally:
        stream.close()
        source.close()
    assert closed.is_set()


@pytest.mark.parametrize("lead", [{"role": "assistant"}, {"reasoning_content": "why"}])
def test_first_text_after_metadata_reaches_the_reader_before_the_next_pull(
    monkeypatch: pytest.MonkeyPatch, lead: dict[str, str]
) -> None:
    """Role and hidden reasoning can both arrive before displayable text."""
    from litellm.types.utils import ModelResponseStream

    displayed = Event()

    def frame(**delta: str) -> ModelResponseStream:
        return ModelResponseStream(id="same", choices=[{"delta": delta}])

    prelude, answer = frame(**lead), frame(content="Answer")

    async def completion(**_kwargs: object) -> AsyncIterator[ModelResponseStream]:
        async def reply() -> AsyncIterator[ModelResponseStream]:
            yield prelude
            yield frame(reasoning_content="more")
            yield answer
            assert displayed.is_set()
            yield frame(content=" one")
            yield frame(content=" two")

        return reply()

    monkeypatch.setattr(llm.litellm, "acompletion", completion, raising=False)
    stream = iter(LessonStream(None))
    try:
        assert next(stream) is prelude
        assert next(stream).choices[0].delta.reasoning_content == "more"
        assert next(stream) is answer
        displayed.set()
        assert "".join(item.choices[0].delta.content for item in stream) == " one two"
    finally:
        stream.close()


@pytest.mark.parametrize("during_setup", [True, False])
def test_cancel_releases_a_quiet_provider(
    monkeypatch: pytest.MonkeyPatch, during_setup: bool
) -> None:
    """A disconnected turn can stop either setup or a silent mid-stream wait."""
    requested, closed = Event(), Event()

    async def park() -> None:
        requested.set()
        try:
            await asyncio.wait_for(asyncio.Event().wait(), timeout=3)
        finally:
            closed.set()

    async def completion(**_kwargs: object) -> AsyncIterator[str]:
        if during_setup:
            await park()

        async def reply() -> AsyncIterator[str]:
            yield "visible"
            await park()

        return reply()

    monkeypatch.setattr(llm.litellm, "acompletion", completion, raising=False)
    seen = []
    with pytest.raises(asyncio.CancelledError):
        seen.extend(LessonStream(requested.is_set))
    assert seen == ([] if during_setup else ["visible"])
    assert closed.is_set()


def test_cancellation_stops_a_buffered_lesson_before_the_next_frame(
    monkeypatch: pytest.MonkeyPatch, sdk_done: Event
) -> None:
    """Do not hand out the rest of a burst when the learner has left."""
    cancel = Event()

    async def reply() -> AsyncIterator[object]:
        for text in ("first", "second", "undelivered"):
            yield _frame(text)

    completion = AsyncMock(return_value=reply())
    monkeypatch.setattr(llm.litellm, "acompletion", completion)
    output = iter(LessonStream(cancel.is_set))
    assert next(output).choices[0].delta.content == "first"
    assert next(output).choices[0].delta.content == "second"
    assert sdk_done.wait(3)
    cancel.set()
    with pytest.raises(asyncio.CancelledError):
        next(output)
    completion.assert_awaited_once()


def test_concurrent_streams_keep_their_context_and_sdk_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both streams can make progress on one loop, each with its own tracing context."""
    learner: ContextVar[str] = ContextVar("learner")
    both = asyncio.Event()
    opened = []
    closed = []

    async def completion(**_kwargs: object) -> AsyncIterator[str]:
        owner = learner.get()
        task = asyncio.current_task()
        opened.append(owner)
        if len(opened) == 2:
            both.set()
        await asyncio.wait_for(both.wait(), timeout=3)

        async def reply() -> AsyncIterator[str]:
            try:
                for _ in range(5):
                    await asyncio.sleep(0)
                    assert asyncio.current_task() is task
                    yield learner.get()
            finally:
                assert asyncio.current_task() is task
                closed.append(learner.get())

        return reply()

    def read(name: str) -> list[str]:
        token = learner.set(name)
        try:
            return list(LessonStream(None))
        finally:
            learner.reset(token)

    monkeypatch.setattr(llm.litellm, "acompletion", completion, raising=False)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(read, ("a", "b"))) == [["a"] * 5, ["b"] * 5]
    assert sorted(closed) == sorted(opened) == ["a", "b"]


def test_a_ready_lesson_can_progress_during_a_competing_burst(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A busy reader must share the loop even before its buffer fills."""
    ready = asyncio.Event()
    reads = []
    observed = []

    async def completion(*, model: str) -> AsyncIterator[str]:
        async def reply() -> AsyncIterator[str]:
            if model == "other":
                await ready.wait()
                observed.append(len(reads))
                yield "answer"
                return
            yield "first"
            ready.set()
            # All frames are immediately available, fewer than the buffer limit.
            for index in range(24):
                reads.append(index)
                yield str(index)

        return reply()

    monkeypatch.setattr(llm.litellm, "acompletion", completion)
    with closing(LessonStream(None, model="other")) as other:
        busy = list(LessonStream(None, model="busy"))
        assert list(other) == ["answer"]
    assert busy == ["first", *(str(index) for index in range(24))]
    assert 0 < observed[0] < len(reads)


def test_slow_usage_recovery_does_not_block_another_lesson(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The next request can finish while the SDK scans an earlier response."""
    from litellm.types.utils import Usage

    started, release = Event(), Event()
    report = Usage(prompt_tokens=9, completion_tokens=3, total_tokens=12)

    class ReportingStream:
        aclose = AsyncMock()

        async def __aiter__(self) -> AsyncIterator[str]:
            yield "first"

        def final_usage(self) -> Usage:
            started.set()
            assert release.wait(timeout=5)
            return report

    async def other() -> AsyncIterator[str]:
        yield "answer"

    first = ReportingStream()
    monkeypatch.setattr(sdk_stream, "_sdk_types", lambda: (ReportingStream, None, None))
    monkeypatch.setattr(
        llm.litellm, "acompletion", AsyncMock(side_effect=[first, other()])
    )
    stream = LessonStream(None)
    with ThreadPoolExecutor(max_workers=2) as pool:
        result = pool.submit(list, stream)
        try:
            assert started.wait(3)
            # Waiting for the executor must not hold the provider connection.
            first.aclose.assert_awaited_once()
            peer = pool.submit(lambda: list(LessonStream(None)))
            assert peer.result(timeout=2) == ["answer"]
        finally:
            release.set()
        assert result.result(timeout=3) == ["first"]
    assert stream.latest_usage is report
    first.aclose.assert_awaited_once()


def test_completed_stream_does_not_wait_for_the_next_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A busy loop may start other work immediately after the response closes."""
    closed, running, release = Event(), Event(), Event()

    def other_request() -> None:
        running.set()
        release.wait(timeout=5)

    async def completion(**_kwargs: object) -> AsyncIterator[str]:
        async def reply() -> AsyncIterator[str]:
            yield "answer"
            asyncio.get_running_loop().call_soon(other_request)
            closed.set()

        return reply()

    monkeypatch.setattr(llm.litellm, "acompletion", completion, raising=False)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(lambda: list(LessonStream(None)))
        try:
            assert running.wait(2)
            assert result.result(timeout=1) == ["answer"]
            assert closed.is_set()
        finally:
            release.set()


@pytest.fixture
def sdk_done(monkeypatch: pytest.MonkeyPatch) -> Event:
    """Signal after the SDK future settles, including any error from HTTP close."""
    done = Event()
    wake = async_stream._wake

    def notify(changed: Condition, future: Future) -> None:
        wake(changed, future)
        done.set()

    monkeypatch.setattr(async_stream, "_wake", notify)
    return done


@pytest.mark.parametrize("late", [False, True], ids=["paused", "already-failed"])
@pytest.mark.parametrize("with_usage", [True, False])
def test_disconnect_records_usage_and_ends_trace_when_http_close_fails(
    app: object,
    monkeypatch: pytest.MonkeyPatch,
    sdk_done: Event,
    with_usage: bool,
    late: bool,
) -> None:
    """Observe the same close failure whether the producer or reader stops first."""
    failure = ConnectionError("could not close HTTP response")
    response = httpx.Response(200, stream=httpx.ByteStream(b""))
    close_http = AsyncMock(side_effect=failure)
    monkeypatch.setattr(response, "aclose", close_http)

    class Reply:
        completion_stream = SimpleNamespace(response=response)
        aclose = AsyncMock()

        async def __aiter__(self) -> AsyncIterator[object]:
            if late:
                yield SimpleNamespace(
                    id="lesson",
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(content="first "), finish_reason=None
                        )
                    ],
                )
            yield SimpleNamespace(
                id="lesson",
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(content="partial"), finish_reason=None
                    )
                ],
                usage=SimpleNamespace(
                    prompt_tokens=9, completion_tokens=3, total_tokens=12
                )
                if with_usage
                else None,
            )

    reply = Reply()
    completion = AsyncMock(return_value=reply)
    record = Mock()
    span = Mock(trace_id="trace", id="span")
    install_llm_routes(monkeypatch, {"test-model": ("openai", "test-model")})
    monkeypatch.setattr(llm.litellm, "acompletion", completion)
    monkeypatch.setattr(llm, "record_llm_usage", record)
    chunks = llm.chat_llm(app, "learner", span, "test-model", [], lesson_stream=True)
    if late:
        assert next(chunks).result == "first "
    assert next(chunks).result == "partial"
    if late:
        assert sdk_done.wait(3)
    with pytest.raises(ConnectionError) as caught:
        chunks.close()
    assert caught.value is failure
    completion.assert_awaited_once()
    reply.aclose.assert_awaited_once()
    close_http.assert_awaited_once()
    record.assert_called_once()
    usage = record.call_args.kwargs
    assert usage["status"] == 1
    assert usage["error_message"] == "ConnectionError"
    assert (usage["input"], usage["output"], usage["total"]) == (
        (9, 3, 12) if with_usage else (0, 0, 0)
    )
    end = span.generation.return_value.end
    end.assert_called_once()
    assert end.call_args.kwargs["output"] == ("first partial" if late else "partial")
    assert end.call_args.kwargs["metadata"]["status"] == 1
    assert end.call_args.kwargs["metadata"]["error_type"] == "ConnectionError"


def test_success_is_only_reported_after_stream_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failure in the final close must still reach the gateway."""

    class Reply:
        async def __aiter__(self) -> AsyncIterator[str]:
            yield "answer"

        async def aclose(self) -> None:
            await asyncio.sleep(0)
            message = "could not close response"
            raise ConnectionError(message)

    async def completion(**_kwargs: object) -> Reply:
        return Reply()

    monkeypatch.setattr(llm.litellm, "acompletion", completion, raising=False)
    seen = []
    with pytest.raises(ConnectionError, match="could not close"):
        seen.extend(LessonStream(None))
    assert seen == ["answer"]


@pytest.mark.parametrize("provider", ["deepseek", "mistral", "future-provider"])
def test_lesson_reader_uses_the_shared_sdk_for_any_provider(
    monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    """A new route should not require an entry in another provider list."""
    calls = []

    async def completion(**kwargs: object) -> AsyncIterator[object]:
        calls.append(kwargs)

        async def reply() -> AsyncIterator[object]:
            yield _frame("answer")

        return reply()

    sync = Mock(return_value=iter(()))
    monkeypatch.setattr(llm.litellm, "completion", sync)
    monkeypatch.setattr(llm.litellm, "acompletion", completion, raising=False)
    messages = [{"role": "user", "content": "hi"}]
    response = llm._stream_litellm_completion(
        SimpleNamespace(logger=Mock()),
        "test",
        "test",
        messages,
        {"custom_llm_provider": provider},
        {"max_tokens": 1024},
        provider_key=provider,
        lesson_stream=True,
    )
    assert [chunk.choices[0].delta.content for chunk in response] == ["answer"]
    assert calls == [
        {
            "custom_llm_provider": provider,
            "model": "test",
            "messages": messages,
            "max_tokens": 1024,
            "stream": True,
        }
    ]
    sync.assert_not_called()


@pytest.mark.parametrize(
    ("provider", "client_in"),
    [
        ("deepseek", None),
        ("deepseek", "options"),
        ("openai", "options"),
        ("openai", "params"),
    ],
)
def test_default_and_explicit_sync_clients_stay_on_completion(
    monkeypatch: pytest.MonkeyPatch, provider: str, client_in: str | None
) -> None:
    completion = Mock(return_value=iter(()))
    monkeypatch.setattr(llm.litellm, "completion", completion)
    client = object()
    params = {"client": client} if client_in == "params" else {}
    options = {"client": client} if client_in == "options" else {}
    llm._stream_litellm_completion(
        SimpleNamespace(logger=Mock()),
        "test",
        "test",
        [],
        params,
        options,
        provider_key=provider,
        lesson_stream=client_in is not None,
    )
    completion.assert_called_once()
    assert "lesson_stream" not in completion.call_args.kwargs
    if client_in:
        assert completion.call_args.kwargs["client"] is client


@pytest.mark.parametrize(
    "key",
    [
        "client_session",
        "aclient_session",
        "module_level_client",
        "module_level_aclient",
    ],
)
def test_custom_module_clients_stay_with_the_original_caller(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    """A process-wide session can require its own event loop or thread."""
    custom = object()
    monkeypatch.setitem(vars(llm.litellm), key, custom)
    completion = Mock(return_value=iter(()))
    monkeypatch.setattr(llm.litellm, "completion", completion)
    monkeypatch.setattr(llm, "LessonStream", Mock(side_effect=AssertionError))
    llm._stream_litellm_completion(
        SimpleNamespace(logger=Mock()), "test", "test", [], {}, {}, lesson_stream=True
    )
    completion.assert_called_once()
    assert vars(llm.litellm)[key] is custom


@pytest.mark.parametrize("custom", [True, False], ids=["caller", "sdk"])
def test_module_http_handler_respects_client_ownership(
    monkeypatch: pytest.MonkeyPatch, custom: bool
) -> None:
    """Only the default handler's transport can be replaced by the async SDK."""
    from litellm.llms.custom_httpx.http_handler import HTTPHandler

    completion = Mock()
    reader = Mock()
    monkeypatch.setattr(llm.litellm, "completion", completion)
    monkeypatch.setattr(llm, "LessonStream", reader)
    with httpx.Client(trust_env=False) as client:
        handler = HTTPHandler(client=client if custom else None)
        monkeypatch.setitem(vars(llm.litellm), "module_level_client", handler)
        try:
            llm._stream_litellm_completion(
                SimpleNamespace(logger=Mock()),
                "test",
                "test",
                [],
                {},
                {},
                lesson_stream=True,
            )
            if custom:
                completion.assert_called_once()
                reader.assert_not_called()
                assert handler.client is client
                assert not client.is_closed
            else:
                reader.assert_called_once()
                completion.assert_not_called()
        finally:
            handler.close()


@pytest.mark.parametrize(
    ("source", "key"),
    [
        ("global", "callbacks"),
        ("global", "success_callback"),
        ("global", "cache"),
        ("global", "post_call_rules"),
        ("global", "custom_provider_map"),
        ("params", "callbacks"),
        ("options", "success_callback"),
        ("options", "failure_callback"),
        ("options", "logger_fn"),
        ("options", "litellm_logging_obj"),
    ],
)
def test_custom_stream_hooks_keep_the_original_sdk_entrypoint(
    monkeypatch: pytest.MonkeyPatch, source: str, key: str
) -> None:
    # LiteLLM's async entrypoint only dispatches final success to a
    # CustomLogger. The sync entrypoint also dispatches per-event hooks.
    completion = Mock(return_value=iter(()))
    monkeypatch.setattr(llm.litellm, "completion", completion)
    monkeypatch.setattr(llm, "LessonStream", Mock(side_effect=AssertionError))
    hooks = [object()]
    if source == "global":
        monkeypatch.setattr(llm.litellm, key, hooks)
    llm._stream_litellm_completion(
        SimpleNamespace(logger=Mock()),
        "test",
        "test",
        [],
        {key: hooks} if source == "params" else {},
        {key: hooks} if source == "options" else {},
        lesson_stream=True,
    )
    completion.assert_called_once()
    if source != "global":
        assert completion.call_args.kwargs[key] is hooks


@pytest.mark.parametrize(
    ("alias", "owned", "reset"),
    [
        ("module level aclient", True, True),
        ("module level aclient", False, False),
        ("custom", True, False),
    ],
)
def test_fork_keeps_caller_clients_and_resets_the_sdk_default(
    monkeypatch: pytest.MonkeyPatch, alias: str, owned: bool, reset: bool
) -> None:
    parent = async_stream._Worker()
    old_lock = parent._lock
    monkeypatch.setattr(async_stream, "_worker", parent)
    client = SimpleNamespace(client_alias=alias, close=Mock())
    cache = SimpleNamespace(
        evicted_client_closer=SimpleNamespace(
            _is_owned=lambda value: owned and value is client
        )
    )
    state = vars(llm.litellm)
    monkeypatch.setitem(state, "module_level_aclient", client)
    monkeypatch.setitem(state, "in_memory_llm_clients_cache", cache)
    async_stream._after_fork()
    assert async_stream._worker._lock is not old_lock
    assert async_stream._worker._loop is None
    if reset:
        assert "module_level_aclient" not in state
    else:
        assert state["module_level_aclient"] is client
    client.close.assert_not_called()


@pytest.mark.parametrize("emit_tool_calls", [False, True])
@pytest.mark.parametrize(
    "stop", ["drain", "disconnect", "close-error", "waiting", "bad-cache"]
)
def test_buffered_lesson_usage_survives_disconnect(
    app: object,
    monkeypatch: pytest.MonkeyPatch,
    sdk_done: Event,
    emit_tool_calls: bool,
    stop: str,
) -> None:
    """Keep reported counts even when the reader stops before the usage frame."""
    received = Event()
    failure = ConnectionError("failed to close the provider")
    close_fails = stop in {"close-error", "bad-cache"}
    usage = SimpleNamespace(
        prompt_tokens=100,
        completion_tokens=3,
        total_tokens=103,
        prompt_tokens_details={
            "cached_tokens": "unknown" if stop == "bad-cache" else 30
        },
    )

    class Reply:
        aclose = AsyncMock(side_effect=failure if close_fails else None)

        async def __aiter__(self) -> AsyncIterator[object]:
            for text in ("A", "B", "C"):
                yield _frame(text)
            yield SimpleNamespace(id="lesson", choices=[], usage=usage)
            received.set()
            if stop == "waiting":
                await asyncio.Event().wait()

    reply = Reply()
    completion = AsyncMock(return_value=reply)
    record = Mock()
    span = Mock(trace_id="trace", id="span")
    install_llm_routes(monkeypatch, {"test-model": ("openai", "test-model")})
    monkeypatch.setattr(llm.litellm, "acompletion", completion)
    monkeypatch.setattr(llm, "record_llm_usage", record)
    chunks = llm.chat_llm(
        app,
        "learner",
        span,
        "test-model",
        [],
        lesson_stream=True,
        emit_tool_calls=emit_tool_calls,
    )
    assert next(chunks).result == "A"
    assert next(chunks).result == "B"
    assert received.wait(3)
    if stop != "waiting":
        assert sdk_done.wait(3)
    if stop == "drain":
        tail = list(chunks)
        assert "".join(chunk.result for chunk in tail) == "C"
        reports = [chunk.usage for chunk in tail if chunk.usage]
        assert [
            (u.prompt_tokens, u.completion_tokens, u.total_tokens, u.input_cache)
            for u in reports
        ] == ([(100, 3, 103, 30)] if emit_tool_calls else [])
    elif close_fails:
        with pytest.raises(ConnectionError) as caught:
            chunks.close()
        assert caught.value is failure
    else:
        chunks.close()

    completion.assert_awaited_once()
    reply.aclose.assert_awaited_once()
    record.assert_called_once()
    saved = record.call_args.kwargs
    assert (saved["input"], saved["output"], saved["total"], saved["input_cache"]) == (
        100,
        3,
        103,
        0 if stop == "bad-cache" else 30,
    )
    assert saved["extra"]["usage_source"] == "litellm"
    delivered = "ABC" if stop == "drain" else "AB"
    assert saved["extra"]["output_text"] == delivered
    end = span.generation.return_value.end
    end.assert_called_once()
    trace = end.call_args.kwargs
    assert trace["usage"] == {"input": 100, "output": 3, "total": 103}
    assert trace["output"] == delivered
    if stop == "drain":
        assert saved["status"] == 0
    else:
        error = "ConnectionError" if close_fails else "GeneratorExit"
        assert saved["status"] == trace["metadata"]["status"] == 1
        assert saved["error_message"] == trace["metadata"]["error_type"] == error


@pytest.mark.parametrize("disconnect", [False, True])
def test_abandoned_attempt_does_not_supply_buffered_usage(
    app: object, monkeypatch: pytest.MonkeyPatch, disconnect: bool
) -> None:
    """A retry without usage must not inherit another attempt's hidden frame."""

    async def abandoned() -> AsyncIterator[object]:
        frame = _frame(reasoning_content="hidden")
        frame.usage = SimpleNamespace(
            prompt_tokens=22, completion_tokens=1, total_tokens=23
        )
        yield frame
        message = "interrupted before content"
        raise ConnectionError(message)

    async def success() -> AsyncIterator[object]:
        yield _frame("OK")

    record = Mock()
    span = Mock(trace_id="trace", id="span")
    completion = AsyncMock(side_effect=[abandoned(), success()])
    install_llm_routes(monkeypatch, {"test-model": ("openai", "test-model")})
    monkeypatch.setattr(
        llm, "_retryable_stream_error_types", lambda: (ConnectionError,)
    )
    monkeypatch.setattr(llm.litellm, "acompletion", completion)
    monkeypatch.setattr(llm, "record_llm_usage", record)
    chunks = llm.chat_llm(app, "learner", span, "test-model", [], lesson_stream=True)
    assert next(chunks).result == "OK"
    if disconnect:
        chunks.close()
    else:
        assert list(chunks) == []
    assert completion.await_count == 2
    record.assert_called_once()
    saved = record.call_args.kwargs
    assert saved["extra"]["usage_source"] == "missing"
    assert (saved["input"], saved["output"], saved["status"]) == (0, 0, int(disconnect))
    span.generation.return_value.end.assert_called_once()
    assert span.generation.return_value.end.call_args.kwargs["usage"] is None


@pytest.mark.parametrize("reported", [False, True])
@pytest.mark.parametrize("close_fails", [False, True])
@pytest.mark.parametrize("reader_cancel", [False, True])
def test_disconnect_before_sdk_yields_stored_usage(
    app: object,
    monkeypatch: pytest.MonkeyPatch,
    reported: bool,
    close_fails: bool,
    reader_cancel: bool,
) -> None:
    """The pinned SDK stores provider reports before it emits the usage event."""
    from litellm.litellm_core_utils.streaming_handler import CustomStreamWrapper
    from litellm.types.utils import ModelResponseStream, Usage

    consumed = Event()
    failure = ConnectionError("failed to close the response")
    close = AsyncMock(side_effect=failure if close_fails else None)

    class Provider:
        response = httpx.Response(200, stream=httpx.ByteStream(b""))

        async def __aiter__(self) -> AsyncIterator[ModelResponseStream]:
            for text in ("A", "B"):
                yield ModelResponseStream(
                    id="lesson", choices=[{"delta": {"content": text}}]
                )
            if reported:
                yield ModelResponseStream(
                    id="lesson",
                    choices=[],
                    usage=Usage(
                        prompt_tokens=100,
                        completion_tokens=3,
                        total_tokens=103,
                        prompt_tokens_details={"cached_tokens": 30},
                    ),
                )
            consumed.set()
            await asyncio.Event().wait()

    monkeypatch.setattr(Provider.response, "aclose", close)
    wrapper = CustomStreamWrapper(
        Provider(),
        "gpt-4o",
        SimpleNamespace(model_call_details={}, completion_start_time=1),
        custom_llm_provider="openai",
        stream_options={"include_usage": True},
    )
    record = Mock()
    span = Mock(trace_id="trace", id="span")
    install_llm_routes(monkeypatch, {"test-model": ("openai", "test-model")})
    monkeypatch.setattr(llm.litellm, "acompletion", AsyncMock(return_value=wrapper))
    monkeypatch.setattr(llm, "record_llm_usage", record)
    cancel = Event()
    chunks = llm.chat_llm(
        app,
        "learner",
        span,
        "test-model",
        [],
        lesson_stream=True,
        retry_cancelled=cancel.is_set,
    )
    assert next(chunks).result == "A"
    assert next(chunks).result == "B"
    assert consumed.wait(3)
    assert not wrapper.sent_stream_usage
    cancel.set()
    stop = chunks.__next__ if reader_cancel else chunks.close
    expected = "CancelledError" if reader_cancel else "GeneratorExit"
    if close_fails:
        with pytest.raises(ConnectionError) as caught:
            stop()
        assert caught.value is failure
        expected = "ConnectionError"
    elif reader_cancel:
        with pytest.raises(asyncio.CancelledError):
            stop()
    else:
        stop()
    close.assert_awaited_once()
    record.assert_called_once()
    saved = record.call_args.kwargs
    assert (saved["input"], saved["output"], saved["total"], saved["input_cache"]) == (
        (100, 3, 103, 30) if reported else (0, 0, 0, 0)
    )
    assert saved["extra"]["usage_source"] == ("litellm" if reported else "missing")
    assert saved["error_message"] == expected
    end = span.generation.return_value.end
    end.assert_called_once()
    assert end.call_args.kwargs["usage"] == (
        {"input": 100, "output": 3, "total": 103} if reported else None
    )


@pytest.mark.parametrize("stop", ["pending", "joining", "partly-delivered"])
def test_disconnect_before_sdk_parses_buffered_usage(
    app: object, monkeypatch: pytest.MonkeyPatch, stop: str
) -> None:
    """Keep a real provider report without pulling another packet on close."""
    from litellm.litellm_core_utils.streaming_handler import CustomStreamWrapper
    from litellm.llms.custom_httpx.sse_lines import aiter_sse_lines
    from litellm.llms.openai.chat.gpt_transformation import (
        OpenAIChatCompletionStreamingHandler,
    )

    ready, release, stopped = Event(), Event(), Event()
    send = asyncio.Event()

    def packet(**fields: object) -> str:
        data = {
            "object": "chat.completion.chunk",
            "id": "1",
            "created": 1,
            "model": "gpt-4o",
        }
        return "data: " + json.dumps({**data, **fields}) + "\n\n"

    async def packets() -> AsyncIterator[str]:
        for text in ("A", "B", "C"):
            if text == "C" and stop != "partly-delivered":
                await send.wait()
                if stop == "joining":
                    yield ": heartbeat\n\n" * 32
            yield packet(choices=[{"index": 0, "delta": {"content": text}}])
        yield packet(
            choices=[],
            usage={
                "prompt_tokens": 100,
                "completion_tokens": 3,
                "total_tokens": 103,
                "prompt_tokens_details": {"cached_tokens": 30},
            },
        )
        if stop != "joining":
            ready.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    original = sdk_stream.join_ready_text

    def join(frames: list[str]) -> list[str]:
        if stop == "joining" and len(frames) > 32:
            ready.set()
            assert release.wait(5)
        return original(frames)

    if stop != "joining":
        monkeypatch.setattr(async_stream, "_BUFFER_SIZE", 1)
    monkeypatch.setattr(sdk_stream, "join_ready_text", join)
    adapter = OpenAIChatCompletionStreamingHandler(
        aiter_sse_lines(packets()), sync_stream=False
    )
    response = adapter.http_response = httpx.Response(
        200, headers={"content-type": "text/event-stream"}, stream=httpx.ByteStream(b"")
    )
    wrapper = CustomStreamWrapper(
        adapter,
        "gpt-4o",
        SimpleNamespace(model_call_details={}, completion_start_time=1),
        custom_llm_provider="openai",
        stream_options={"include_usage": True},
    )
    record = Mock()
    span = Mock(trace_id="trace", id="span")
    install_llm_routes(monkeypatch, {"test-model": ("openai", "test-model")})
    monkeypatch.setattr(llm.litellm, "acompletion", AsyncMock(return_value=wrapper))
    monkeypatch.setattr(llm, "record_llm_usage", record)
    chunks = llm.chat_llm(app, "learner", span, "test-model", [], lesson_stream=True)
    try:
        assert next(chunks).result == "A"
        assert next(chunks).result == "B"
        async_stream._worker.loop().call_soon_threadsafe(send.set)
        assert ready.wait(3)
        assert wrapper.final_usage() is None
        chunks.close()
    finally:
        release.set()
        chunks.close()
    assert stopped.is_set()
    assert response.is_closed
    assert wrapper.final_usage() is None
    record.assert_called_once()
    saved = record.call_args.kwargs
    assert saved["status"] == 1
    assert saved["extra"]["usage_source"] == "litellm"
    assert saved["extra"]["output_text"] == "AB"
    assert (saved["input"], saved["output"], saved["total"], saved["input_cache"]) == (
        100,
        3,
        103,
        30,
    )
    end = span.generation.return_value.end
    end.assert_called_once()
    assert end.call_args.kwargs["output"] == "AB"
    assert end.call_args.kwargs["usage"] == {
        "input": 100,
        "output": 3,
        "total": 103,
    }
