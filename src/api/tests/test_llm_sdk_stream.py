"""The lesson reader must preserve SDK call ownership and accounting."""

from __future__ import annotations

import asyncio
import json
import threading
from contextlib import aclosing, suppress
from contextvars import Context, ContextVar
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, Mock

import httpcore
import httpcore2
import pytest
from flaskr.api import llm
from flaskr.api.llm import sdk_stream as sdk

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from types import ModuleType

    import httpx
    import httpx2

pytestmark = pytest.mark.no_mock_llm


@pytest.mark.parametrize("ids", [("", ""), ("lesson", "run")])
@pytest.mark.parametrize("entry", ["async", "sync", "fallback"])
def test_delayed_sdk_finalizer_leaves_the_collecting_context_untouched(
    ids: tuple[str, str], entry: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from litellm.litellm_core_utils.litellm_logging import (
        Logging,
        session_id_var,
        trace_id_var,
    )
    from litellm.litellm_core_utils.streaming_handler import CustomStreamWrapper

    log = object.__new__(Logging)
    log.model_call_details = {}
    log._own_trace_id, log._own_session_id = ids
    log._pre_call_trace_id, log._pre_call_session_id = "previous", "outer"
    wrapper = CustomStreamWrapper([], "example", log)

    async def close() -> None:
        trace_id_var.set(ids[0])
        session_id_var.set(ids[1])
        if entry == "async":
            await sdk.StreamSession(wrapper).close()
        else:
            # Cover both an ordinary sync call and the sync fallback
            # for a lesson with an explicit transport.
            reply = Mock(return_value=wrapper)
            monkeypatch.setattr(llm.litellm, "completion", reply)
            monkeypatch.setattr(CustomStreamWrapper, "__iter__", lambda _: iter(()))
            assert not list(
                llm._iter_stream_with_precontent_retry(
                    SimpleNamespace(logger=Mock()),
                    "example",
                    "example",
                    [],
                    {},
                    {"client": object()} if entry == "fallback" else {},
                    lesson_stream=entry == "fallback",
                )
            )
            reply.assert_called_once()
        assert (trace_id_var.get(), session_id_var.get()) == ("previous", "outer")

    asyncio.run(close())
    # Cyclic GC can invoke __del__ in an unrelated task, even inside
    # another ContextVar.set. Exercise this deterministically without GC.
    collecting = Context()
    if any(ids):
        collecting.run(trace_id_var.set, ids[0])
        collecting.run(session_id_var.set, ids[1])
    before = dict(collecting)
    collecting.run(wrapper.__del__)
    assert dict(collecting) == before
    # Keep explicit closes working. Another live wrapper may even share
    # this exact logger and still need its abandoned-stream cleanup.
    assert "_restore_correlation_context_if_unclaimed" not in vars(log)
    other = CustomStreamWrapper([], "example", log)
    abandoned = collecting.copy()
    abandoned.run(other.__del__)
    assert abandoned.run(trace_id_var.get) == "previous"
    assert abandoned.run(session_id_var.get) == "outer"
    abandoned.run(other.close)
    sdk.after_sdk_close(other)
    collecting.run(wrapper.close)
    assert collecting.run(trace_id_var.get) == "previous"
    assert collecting.run(session_id_var.get) == "outer"


def test_guard_preserves_explicit_instance_restore_and_unclosed_stream() -> None:
    from litellm.litellm_core_utils.litellm_logging import Logging
    from litellm.litellm_core_utils.streaming_handler import CustomStreamWrapper

    log = object.__new__(Logging)
    log.model_call_details = {}
    wrapper = CustomStreamWrapper([], "example", log)
    sdk.after_sdk_close(wrapper)
    name = "_restore_consumer_correlation_context"
    assert name not in vars(wrapper)
    callback = Mock()
    setattr(wrapper, name, callback)
    wrapper.close()
    sdk.after_sdk_close(wrapper)
    assert getattr(wrapper, name) is callback
    callback.assert_called_once_with()


class _Wrapper(SimpleNamespace):
    async def _async_build_complete_streaming_response(self) -> object:
        return await self.build()


@pytest.fixture
def stream(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Create a response wrapper without application or SDK callbacks."""
    monkeypatch.setattr(sdk, "_sdk_types", lambda: (_Wrapper, None, None))
    for name in (
        *sdk._CALLBACKS,
        "post_call_rules",
        "pre_call_rules",
        "custom_provider_map",
        "cache",
    ):
        monkeypatch.setattr(
            sdk.litellm, name, None if name == "cache" else [], raising=False
        )
    return _Wrapper(
        is_mock=False,
        build=AsyncMock(),
        logging_obj=SimpleNamespace(),
        send_stream_usage=True,
        sent_stream_usage=False,
        sent_last_chunk=True,
        completion_stream=None,
        chunks=[object()],
        aclose=AsyncMock(),
    )


def test_inactive_cache_handlers_do_not_disable_other_requests(
    monkeypatch: pytest.MonkeyPatch, stream: SimpleNamespace
) -> None:
    # LiteLLM registers these strings when a provider uses a private cache,
    # even with no completion cache. The registration outlives that call.
    for name in ("input_callback", "success_callback", "_async_success_callback"):
        monkeypatch.setattr(sdk.litellm, name, ["cache"])
    assert sdk._can_optimize(stream)
    monkeypatch.setattr(sdk.litellm, "cache", object())
    assert not sdk._can_optimize(stream)


@pytest.mark.parametrize(
    "key", ["callbacks", "failure_callback", "_async_input_callback"]
)
def test_unrecognized_cache_markers_fall_back(
    monkeypatch: pytest.MonkeyPatch, stream: SimpleNamespace, key: str
) -> None:
    monkeypatch.setattr(sdk.litellm, key, ["cache"])
    assert not sdk._can_optimize(stream)


@pytest.mark.usefixtures("stream")
def test_lesson_skips_only_inapplicable_nested_filters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        llm, "_litellm_minimum_thinking_params", lambda *_: {"reasoning_effort": "none"}
    )
    provider = {"custom_llm_provider": "example", "api_key": "unused"}
    args = {
        "stream_options": {"include_usage": True},
        "temperature": 0.2,
        "tools": [{"type": "function", "function": {"name": "recall"}}],
    }
    original = llm._prepare_litellm_request_kwargs("example", "test", provider, args)
    ordinary = llm._prepare_litellm_request_kwargs(
        "example", "test", provider, args, lesson_stream=True
    )
    assert "extra_body.thinking" in original["additional_drop_params"]
    assert ordinary == {
        **original,
        "additional_drop_params": [
            path for path in original["additional_drop_params"] if "." not in path
        ],
    }
    assert "thinking" in ordinary["additional_drop_params"]

    def check_full(params: dict, kwargs: dict) -> None:
        assert llm._prepare_litellm_request_kwargs(
            "example", "test", params, kwargs, lesson_stream=True
        ) == llm._prepare_litellm_request_kwargs("example", "test", params, kwargs)

    for key in (
        "extra_body",
        "generationConfig",
        "generation_config",
        "thinking",
        "reasoning_effort",
        "vendor_setting",
        "client",
    ):
        check_full(provider, {**args, key: {"thinking": {"type": "enabled"}}})
    check_full(provider, {**args, "additional_drop_params": ["custom.option"]})
    check_full({**provider, "client": "custom"}, args)
    monkeypatch.setattr(sdk.litellm, "callbacks", [object()])
    check_full(provider, args)
    monkeypatch.setattr(sdk.litellm, "callbacks", [])
    monkeypatch.setattr(sdk, "_sdk_types", lambda: None)
    check_full(provider, args)


@pytest.mark.parametrize(
    "key",
    [
        "pre_call_rules",
        "custom_provider_map",
        "post_call_rules",
        "callbacks",
        "_async_success_callback",
        "input_callback",
        "failure_callback",
    ],
)
def test_custom_rules_and_callbacks_keep_the_full_stream(
    monkeypatch: pytest.MonkeyPatch, stream: SimpleNamespace, key: str
) -> None:
    monkeypatch.setattr(sdk.litellm, key, [object()])
    assert not sdk._can_optimize(stream)


def test_request_specific_callbacks_keep_the_full_stream(
    stream: SimpleNamespace,
) -> None:
    stream.logging_obj.dynamic_async_success_callbacks = [object()]
    assert not sdk._can_optimize(stream)


def test_sdk_disconnect_drain_keeps_ownership_of_reads(stream: SimpleNamespace) -> None:
    stream.drains_upstream_on_disconnect = True
    assert not sdk._can_optimize(stream)


def test_single_chunk_limit_keeps_original_sdk_chunks(
    stream: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Combining even two short deltas can cross a one-chunk limit."""
    monkeypatch.setattr(sdk.litellm, "REPEATED_STREAMING_CHUNK_LIMIT", 1)
    assert not sdk._can_optimize(stream)


@pytest.mark.parametrize("client", [sdk.httpx, sdk.httpx2])
@pytest.mark.parametrize("bound", [False, True])
def test_custom_http_stream_stays_on_its_opening_task(
    monkeypatch: pytest.MonkeyPatch,
    stream: SimpleNamespace,
    client: ModuleType,
    bound: bool,
) -> None:
    async def lines(response: httpx.Response | httpx2.Response) -> AsyncIterator[str]:
        async for text in response.aiter_text():
            yield text

    monkeypatch.setattr(sdk, "_sdk_types", lambda: (_Wrapper, lines, None))

    class Body(client.AsyncByteStream):
        def __init__(self) -> None:
            self.owner = asyncio.current_task()

        async def __aiter__(self) -> AsyncIterator[bytes]:
            await asyncio.sleep(0)
            assert asyncio.current_task() is self.owner
            yield b"data: test\n\n"

        async def aclose(self) -> None:
            assert asyncio.current_task() is self.owner

    def reply(
        request: httpx.Request | httpx2.Request,
    ) -> httpx.Response | httpx2.Response:
        return client.Response(
            200,
            request=request,
            headers={"content-type": "text/event-stream"},
            stream=Body(),
        )

    async def scenario() -> None:
        transport = client.MockTransport(reply)
        async with client.AsyncClient(transport=transport) as http:
            request = http.build_request("GET", "https://test.invalid")
            response = (
                await http.send(request, stream=True) if bound else reply(request)
            )
            adapter = stream.completion_stream = SimpleNamespace(
                response=response, streaming_response=lines(response)
            )
            session = sdk.StreamSession(stream)
            session.start()
            try:
                assert [line async for line in adapter.streaming_response] == [
                    "data: test\n\n"
                ]
            finally:
                await session.close()
            assert response.is_closed

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("content_type", "join"),
    [
        ("application/x-ndjson", True),
        ("application/ndjson; charset=utf-8", True),
        ("application/json", False),
        ("text/event-stream", False),
    ],
)
def test_json_lines_only_on_a_matching_stream(
    monkeypatch: pytest.MonkeyPatch,
    stream: SimpleNamespace,
    content_type: str,
    join: bool,
) -> None:
    async def lines() -> AsyncIterator[str]:
        for text in "abcdef":
            yield json.dumps(
                {
                    "model": "local",
                    "response": text,
                    "created_at": "2026-10-02T15:30:00Z",
                    "done": False,
                }
            )

    monkeypatch.setattr(sdk, "_sdk_types", lambda: (_Wrapper, lines, None))

    async def scenario() -> None:
        adapter = stream.completion_stream = SimpleNamespace(
            response=sdk.httpx.Response(200, headers={"content-type": content_type}),
            streaming_response=lines(),
        )
        session = sdk.StreamSession(stream)
        session.start()
        try:
            output = adapter.streaming_response
            assert json.loads(await anext(output))["response"] == "a"
            stream.response_uptil_now = "a"
            session.received()
            rest = [json.loads(s)["response"] async for s in output]
            assert rest == (["b", "cde", "f"] if join else list("bcdef"))
        finally:
            await session.close()

    asyncio.run(asyncio.wait_for(scenario(), timeout=3))


def test_read_ahead_preserves_first_frame_and_never_waits_for_a_third() -> None:
    async def scenario() -> None:
        closed = asyncio.Event()
        quiet = asyncio.Event()
        reads = []

        async def source() -> AsyncIterator[str]:
            try:
                reads.append(1)
                yield "first"
                reads.append(2)
                yield "second"
                await quiet.wait()
            finally:
                closed.set()

        reader = sdk._ReadAhead()
        async with aclosing(reader.events(source())) as output:
            assert await anext(output) == "first"
            await asyncio.sleep(0)
            assert reads == [1]
            reader.enabled = True
            assert await anext(output) == "second"
        assert closed.is_set()

    asyncio.run(asyncio.wait_for(scenario(), timeout=3))


@pytest.mark.parametrize(
    ("client", "core"), [(sdk.httpx, httpcore), (sdk.httpx2, httpcore2)]
)
def test_session_closes_the_buffered_iterator_before_returning(
    monkeypatch: pytest.MonkeyPatch,
    stream: SimpleNamespace,
    client: ModuleType,
    core: ModuleType,
) -> None:
    """A provider iterator may leave the decoder open after the first frame."""

    async def lines(response: httpx.Response | httpx2.Response) -> AsyncIterator[str]:
        async for text in response.aiter_text():
            yield text

    async def packets() -> AsyncIterator[bytes]:
        yield b"first"
        yield b"second"
        yield b"third"

    async def handle(
        _pool: object, _request: object
    ) -> httpcore.Response | httpcore2.Response:
        return core.Response(
            200, headers={"content-type": "text/event-stream"}, content=packets()
        )

    monkeypatch.setattr(sdk, "_sdk_types", lambda: (_Wrapper, lines, None))
    monkeypatch.setattr(core.AsyncConnectionPool, "handle_async_request", handle)

    async def scenario() -> None:
        async with client.AsyncClient(trust_env=False) as http:
            request = http.build_request("GET", "https://test.invalid")
            response = await http.send(request, stream=True)
            original = lines(response)
            adapter = stream.completion_stream = SimpleNamespace(
                response=response, streaming_response=original
            )
            session = sdk.StreamSession(stream)
            session.start()
            output = adapter.streaming_response
            assert output is not original
            assert await anext(output) == "first"
            stream.response_uptil_now = "first"
            session.received()
            assert await anext(output) == "second"
            await session.close()
            assert response.is_closed
            with pytest.raises(StopAsyncIteration):
                await anext(output)

    asyncio.run(asyncio.wait_for(scenario(), timeout=3))


@pytest.mark.parametrize("client", [sdk.httpx, sdk.httpx2])
@pytest.mark.parametrize("blocked", [False, True], ids=["eof", "cancel"])
def test_terminal_event_does_not_hide_read_ahead_close_failure(
    monkeypatch: pytest.MonkeyPatch,
    stream: SimpleNamespace,
    client: ModuleType,
    blocked: bool,
) -> None:
    """A provider can stop on [DONE] without asking the reader for EOF."""
    failure = ConnectionError("HTTP body close failed")
    started = asyncio.Event()

    async def close_body() -> None:
        started.set()
        if blocked:
            await asyncio.sleep(0)
        raise failure

    async def lines(response: httpx.Response | httpx2.Response) -> AsyncIterator[str]:
        async for text in response.aiter_lines():
            yield text

    monkeypatch.setattr(sdk, "_sdk_types", lambda: (_Wrapper, lines, None))

    async def scenario() -> None:
        body = client.ByteStream(b"first\n[DONE]\n")
        close = AsyncMock(side_effect=close_body)
        monkeypatch.setattr(body, "aclose", close)
        response = client.Response(
            200, headers={"content-type": "text/event-stream"}, stream=body
        )
        adapter = stream.completion_stream = SimpleNamespace(
            response=response, streaming_response=lines(response)
        )
        session = sdk.StreamSession(stream)
        session.start()
        output = adapter.streaming_response
        assert await anext(output) == "first"
        stream.response_uptil_now = "first"
        session.received()
        assert await anext(output) == "[DONE]"
        await started.wait()
        assert response.is_closed
        with pytest.raises(ConnectionError) as caught:
            await session.close()
        assert caught.value is failure
        close.assert_awaited_once()
        stream.aclose.assert_awaited_once()
        with pytest.raises(StopAsyncIteration):
            await anext(output)

    asyncio.run(asyncio.wait_for(scenario(), timeout=3))


@pytest.mark.parametrize("during_close", [True, False])
def test_read_ahead_does_not_wait_for_delivery_of_a_trailing_line(
    monkeypatch: pytest.MonkeyPatch, during_close: bool
) -> None:
    """The decoder can flush its last line after HTTPX closes the response."""

    async def scenario() -> None:
        started, release, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def close_body() -> None:
            started.set()
            await release.wait()
            finished.set()

        body = sdk.httpx.ByteStream(b"first\ntail")
        monkeypatch.setattr(body, "aclose", close_body)
        response = sdk.httpx.Response(200, stream=body)
        reader = sdk._ReadAhead()
        reader._response = response
        output = reader.events(response.aiter_lines())
        assert await anext(output) == "first"
        pull = asyncio.create_task(anext(output))
        await started.wait()
        if during_close:
            pull.cancel()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await pull
        else:
            release.set()
            assert await pull == "tail"
        await reader.close()
        assert finished.is_set()

    asyncio.run(asyncio.wait_for(scenario(), timeout=3))


def test_read_failure_follows_the_available_frames() -> None:
    async def source() -> AsyncIterator[str]:
        yield "first"
        yield "second"
        message = "interrupted"
        raise ConnectionError(message)

    async def scenario() -> None:
        reader = sdk._ReadAhead()
        reader.enabled = True
        async with aclosing(reader.events(source())) as output:
            assert await anext(output) == "first"
            assert await anext(output) == "second"
            with pytest.raises(ConnectionError, match="interrupted"):
                await anext(output)

    asyncio.run(asyncio.wait_for(scenario(), timeout=3))


@pytest.mark.parametrize(
    "batch",
    [["data: x", ""] * 32, ["data: " + "x" * 32768, "", "data: y", ""]],
    ids=["many-lines", "large-payload"],
)
@pytest.mark.parametrize("cancel", [False, True], ids=["complete", "disconnect"])
def test_large_batches_leave_the_sdk_loop_free(batch: list[str], cancel: bool) -> None:
    """Other tasks can run while this request is combining buffered events."""
    release, finished = threading.Event(), threading.Event()

    async def scenario() -> None:
        started = asyncio.Event()
        closed = asyncio.Event()
        loop = asyncio.get_running_loop()
        reader = sdk._ReadAhead()

        async def source() -> AsyncIterator[str]:
            try:
                yield "first"
                for frame in batch:
                    yield frame
                if cancel:
                    await asyncio.Event().wait()
            finally:
                closed.set()

        def join(frames: list[str]) -> list[str]:
            if frames != ["first"]:
                loop.call_soon_threadsafe(started.set)
                release.wait(timeout=3)
                finished.set()
            return sdk.join_ready_text(frames)

        reader.join = join
        async with aclosing(reader.events(source())) as output:
            assert await anext(output) == "first"
            reader.enabled = True
            pull = asyncio.create_task(anext(output))
            try:
                await started.wait()
                if cancel:
                    pull.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await pull
                    assert closed.is_set()
                    assert not finished.is_set()
                else:
                    assert not finished.is_set()
                    release.set()
                    assert await pull == batch[0]
                    assert [item async for item in output] == batch[1:]
            finally:
                release.set()

    asyncio.run(asyncio.wait_for(scenario(), timeout=5))


def test_reader_drains_progressing_reads_and_flushes_on_idle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    batches = []

    def observe(frames: list[str]) -> list[str]:
        batches.append(frames)
        return frames

    monkeypatch.setattr(sdk, "join_ready_text", observe)
    monkeypatch.setattr(sdk, "_BURST_SECONDS", 30)

    async def scenario() -> None:
        closed = asyncio.Event()
        waiting = asyncio.Event()

        async def source() -> AsyncIterator[str]:
            try:
                yield "first"
                for item in "stream":
                    await asyncio.sleep(0)
                    yield item
                await waiting.wait()
            finally:
                closed.set()

        reader = sdk._ReadAhead()
        async with aclosing(reader.events(source())) as output:
            assert await anext(output) == "first"
            reader.enabled = True
            assert [await anext(output) for _ in range(6)] == list("stream")
            assert batches == [["first"], list("stream")]
            assert not waiting.is_set()
        assert closed.is_set()

    asyncio.run(asyncio.wait_for(scenario(), timeout=3))


@pytest.mark.parametrize("bound", ["_MAX_CHARS", "_MAX_LINES"])
def test_slow_consumer_bounds_read_ahead(
    monkeypatch: pytest.MonkeyPatch, bound: str
) -> None:
    monkeypatch.setattr(sdk, bound, 7)

    async def scenario() -> None:
        read = []

        async def source() -> AsyncIterator[str]:
            for n in range(100):
                read.append(n)
                yield "x"

        reader = sdk._ReadAhead()
        reader.enabled = True
        async with aclosing(reader.events(source())) as output:
            assert await anext(output) == "x"
            await asyncio.sleep(0)
            assert read == list(range(7))

    asyncio.run(asyncio.wait_for(scenario(), timeout=3))


def test_unchanged_terminal_response_is_built_once(
    monkeypatch: pytest.MonkeyPatch, stream: SimpleNamespace
) -> None:
    class Response:
        pass

    monkeypatch.setattr(sdk.litellm, "ModelResponse", Response, raising=False)
    stream.build.return_value = Response()

    async def scenario() -> None:
        session = sdk.StreamSession(stream)
        session.start()
        usage_response = await stream._async_build_complete_streaming_response()
        stream.sent_stream_usage = True
        log_response = await stream._async_build_complete_streaming_response()
        assert usage_response is log_response is stream.build.return_value
        stream.build.assert_awaited_once()
        await session.close()
        stream.aclose.assert_awaited_once()
        assert "_async_build_complete_streaming_response" not in vars(stream)

    asyncio.run(scenario())


def test_sdk_builder_shares_the_setup_pool_and_request_context(
    monkeypatch: pytest.MonkeyPatch, stream: SimpleNamespace
) -> None:
    """The blocking builder must stay off the loop and see just this request."""
    owner = ContextVar("owner", default="unset")
    observed = []

    def assemble(_stream: object) -> object:
        observed.append((owner.get(), threading.get_ident()))
        return object()

    monkeypatch.setattr(
        _Wrapper, "_build_complete_streaming_response", assemble, raising=False
    )

    async def scenario() -> None:
        owner.set("lesson")
        setup = await asyncio.to_thread(threading.get_ident)
        session = sdk.StreamSession(stream)
        session.start()
        try:
            await stream._async_build_complete_streaming_response()
            assert observed == [("lesson", setup)]
            assert setup != threading.get_ident()
            stream.build.assert_not_called()
        finally:
            await session.close()

    asyncio.run(scenario())


def test_instance_sync_builder_does_not_replace_the_sdk_async_builder(
    stream: SimpleNamespace,
) -> None:
    """An instance override belongs only to its original SDK interface."""
    stream._build_complete_streaming_response = lambda: pytest.fail("sync override")

    async def scenario() -> None:
        session = sdk.StreamSession(stream)
        session.start()
        try:
            await stream._async_build_complete_streaming_response()
            stream.build.assert_awaited_once()
        finally:
            await session.close()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "changed", ["missing", "incomplete", "more", "replaced", "callbacks", "reopened"]
)
def test_no_reuse_of_partial_or_changed_responses(
    monkeypatch: pytest.MonkeyPatch, stream: SimpleNamespace, changed: str
) -> None:
    class Response:
        pass

    monkeypatch.setattr(sdk.litellm, "ModelResponse", Response, raising=False)

    async def scenario() -> None:
        stream.build.return_value = None if changed == "missing" else Response()
        stream.sent_last_chunk = changed != "incomplete"
        session = sdk.StreamSession(stream)
        session.start()
        await stream._async_build_complete_streaming_response()
        if changed == "more":
            stream.chunks.append(object())
        elif changed == "replaced":
            stream.chunks[-1] = object()
        elif changed == "callbacks":
            monkeypatch.setattr(sdk.litellm, "callbacks", [object()])
        stream.sent_last_chunk = changed != "reopened"
        stream.sent_stream_usage = True
        stream.build.return_value = Response()
        log_response = await stream._async_build_complete_streaming_response()
        assert log_response is stream.build.return_value
        assert stream.build.await_count == 2
        await session.close()

    asyncio.run(scenario())


def test_existing_instance_builder_is_preserved(stream: SimpleNamespace) -> None:
    builder = stream._async_build_complete_streaming_response = AsyncMock()
    session = sdk.StreamSession(stream)
    session.start()
    assert stream._async_build_complete_streaming_response is builder
    asyncio.run(session.close())
    assert stream._async_build_complete_streaming_response is builder


def test_custom_builder_installed_during_stream_is_preserved(
    stream: SimpleNamespace,
) -> None:
    session = sdk.StreamSession(stream)
    session.start()
    builder = stream._async_build_complete_streaming_response = AsyncMock()
    asyncio.run(session.close())
    assert stream._async_build_complete_streaming_response is builder


def test_close_during_lazy_open_releases_the_underlying_response(
    stream: SimpleNamespace,
) -> None:
    class Body(sdk.httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield b"data: [DONE]\n\n"

    async def release() -> None:
        stream.completion_stream = None

    session = sdk.StreamSession(stream)
    session.start()
    response = sdk.httpx.Response(200, stream=Body())
    stream.completion_stream = SimpleNamespace(response=response)
    stream.aclose.side_effect = release
    asyncio.run(session.close())
    assert stream.completion_stream is None
    assert response.is_closed


def test_early_session_close_surfaces_sdk_suppressed_transport_failure() -> None:
    """LiteLLM hides HTTP close errors; the lesson session must still raise them."""
    from datetime import UTC, datetime

    from litellm.litellm_core_utils.litellm_logging import Logging
    from litellm.litellm_core_utils.streaming_handler import CustomStreamWrapper
    from litellm.llms.custom_httpx.sse_lines import aiter_sse_lines
    from litellm.llms.openai.chat.gpt_transformation import (
        OpenAIChatCompletionStreamingHandler,
    )

    failure = ConnectionError("transport close failed")
    closes = 0

    class Body(sdk.httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield (
                b'data: {"id":"1","object":"chat.completion.chunk","created":1,'
                b'"model":"gpt-4o","choices":[{"index":0,"delta":{"content":"Hello"},'
                b'"finish_reason":null}]}\n\n'
            )
            yield b"data: [DONE]\n\n"

        async def aclose(self) -> None:
            nonlocal closes
            closes += 1
            raise failure

    async def scenario() -> None:
        response = sdk.httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=Body()
        )
        adapter = OpenAIChatCompletionStreamingHandler(
            aiter_sse_lines(response.aiter_text()), sync_stream=False
        )
        adapter.http_response = response
        wrapper = CustomStreamWrapper(
            adapter,
            "gpt-4o",
            Logging(
                model="gpt-4o",
                messages=[{"role": "user", "content": "hi"}],
                stream=True,
                call_type="completion",
                start_time=datetime.now(UTC),
                litellm_call_id="lesson",
                function_id="close",
            ),
            custom_llm_provider="openai",
        )
        session = sdk.StreamSession(wrapper)
        session.start()
        first = await anext(wrapper)
        assert first.choices[0].delta.content == "Hello"
        session.received()
        with pytest.raises(ConnectionError) as caught:
            await session.close()
        assert caught.value is failure
        assert closes == 1
        assert response.is_closed
        assert wrapper.completion_stream is None
        assert wrapper._closed

        direct = sdk.httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=Body()
        )
        with pytest.raises(ConnectionError) as direct_caught:
            await direct.aclose()
        assert direct_caught.value is failure

    asyncio.run(asyncio.wait_for(scenario(), timeout=3))


def test_session_close_does_not_raise_a_trailing_read_after_done() -> None:
    """A finished answer must stay successful when the next body read fails."""
    from datetime import UTC, datetime

    from litellm.litellm_core_utils.litellm_logging import Logging
    from litellm.litellm_core_utils.streaming_handler import CustomStreamWrapper
    from litellm.llms.custom_httpx.sse_lines import aiter_sse_lines
    from litellm.llms.openai.chat.gpt_transformation import (
        OpenAIChatCompletionStreamingHandler,
    )

    payload = (
        b'data: {"id":"1","object":"chat.completion.chunk","created":1,'
        b'"model":"gpt-4o","choices":[{"index":0,"delta":{"content":"Hello"},'
        b'"finish_reason":null}]}\n\n'
        b'data: {"id":"1","object":"chat.completion.chunk","created":1,'
        b'"model":"gpt-4o","choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\n'
        b"data: [DONE]\n\n"
    )

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.read(1024)
        writer.write(
            b"HTTP/1.1 200 OK\r\n"
            b"Content-Type: text/event-stream\r\n"
            b"Connection: close\r\n"
            b"Transfer-Encoding: chunked\r\n\r\n"
            + f"{len(payload):X}\r\n".encode()
            + payload
            + b"\r\n"
        )
        await writer.drain()
        await asyncio.sleep(0.05)
        writer.transport.abort()

    def make_wrapper(response: sdk.httpx.Response) -> CustomStreamWrapper:
        adapter = OpenAIChatCompletionStreamingHandler(
            aiter_sse_lines(response.aiter_text()), sync_stream=False
        )
        adapter.http_response = response
        return CustomStreamWrapper(
            adapter,
            "gpt-4o",
            Logging(
                model="gpt-4o",
                messages=[{"role": "user", "content": "hi"}],
                stream=True,
                call_type="completion",
                start_time=datetime.now(UTC),
                litellm_call_id="lesson",
                function_id="done",
            ),
            custom_llm_provider="openai",
        )

    async def consume(
        wrapper: CustomStreamWrapper, session: sdk.StreamSession | None
    ) -> list[str | None]:
        chunks: list[str | None] = []
        async for chunk in wrapper:
            if session is not None:
                session.received()
            chunks.append(chunk.choices[0].delta.content)
        return chunks

    async def scenario() -> None:
        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            async with sdk.httpx.AsyncClient(trust_env=False, timeout=1) as http:
                request = http.build_request("POST", f"http://127.0.0.1:{port}/")
                response = await http.send(request, stream=True)
                wrapper = make_wrapper(response)
                session = sdk.StreamSession(wrapper)
                session.start()
                assert await consume(wrapper, session) == ["Hello", None]
                await asyncio.sleep(0.1)
                await session.close()

                request = http.build_request("POST", f"http://127.0.0.1:{port}/")
                response = await http.send(request, stream=True)
                wrapper = make_wrapper(response)
                assert await consume(wrapper, None) == ["Hello", None]
                await asyncio.sleep(0.1)
                await wrapper.aclose()
                if not response.is_closed:
                    await response.aclose()
        finally:
            server.close()
            await server.wait_closed()

    asyncio.run(asyncio.wait_for(scenario(), timeout=3))


@pytest.mark.parametrize("stop", ["session", "delivery", "eof"])
def test_cancelling_read_ahead_finishes_http_cleanup(stop: str) -> None:
    """An interrupted reader must still release the HTTP pool request."""
    from datetime import UTC, datetime

    from litellm.litellm_core_utils.litellm_logging import Logging
    from litellm.litellm_core_utils.streaming_handler import CustomStreamWrapper
    from litellm.llms.custom_httpx.sse_lines import aiter_sse_lines
    from litellm.llms.openai.chat.gpt_transformation import (
        OpenAIChatCompletionStreamingHandler,
    )

    payload = (
        b'data: {"id":"1","object":"chat.completion.chunk","created":1,'
        b'"model":"gpt-4o","choices":[{"index":0,"delta":{"content":"Hello"},'
        b'"finish_reason":null}]}\n\n'
        b'data: {"id":"1","object":"chat.completion.chunk","created":1,'
        b'"model":"gpt-4o","choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\n'
        b"data: [DONE]\n\n"
    )

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.read(1024)
        body = payload if stop != "eof" else payload.split(b"\n\n")[0] + b"\n\n"
        writer.write(
            b"HTTP/1.1 200 OK\r\n"
            b"Content-Type: text/event-stream\r\n"
            b"Connection: close\r\n"
            + f"Content-Length: {len(body)}\r\n\r\n".encode()
            + body
        )
        await writer.drain()
        writer.close()
        with suppress(Exception):
            await writer.wait_closed()

    async def scenario() -> None:
        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            async with sdk.httpx.AsyncClient(trust_env=False, timeout=1) as http:
                for _ in range(3):
                    request = http.build_request("POST", f"http://127.0.0.1:{port}/")
                    response = await http.send(request, stream=True)
                    original = response.stream.aclose
                    started = asyncio.Event()
                    finished = asyncio.Event()

                    async def slow_close(
                        close: object = original,
                        started: asyncio.Event = started,
                        finished: asyncio.Event = finished,
                    ) -> None:
                        started.set()
                        await asyncio.sleep(0.2)
                        await close()
                        finished.set()

                    response.stream.aclose = slow_close
                    adapter = OpenAIChatCompletionStreamingHandler(
                        aiter_sse_lines(response.aiter_text()), sync_stream=False
                    )
                    adapter.http_response = response
                    wrapper = CustomStreamWrapper(
                        adapter,
                        "gpt-4o",
                        Logging(
                            model="gpt-4o",
                            messages=[{"role": "user", "content": "hi"}],
                            stream=True,
                            call_type="completion",
                            start_time=datetime.now(UTC),
                            litellm_call_id="lesson",
                            function_id="pool",
                        ),
                        custom_llm_provider="openai",
                    )
                    session = sdk.StreamSession(wrapper)
                    session.start()
                    first = await anext(wrapper)
                    assert first.choices[0].delta.content == "Hello"
                    session.received()
                    if stop == "session":
                        while True:
                            chunk = await anext(wrapper)
                            session.received()
                            if chunk.choices[0].finish_reason == "stop":
                                break
                        await started.wait()
                    else:
                        # Cancelling the pump unwinds delivery before the
                        # session can explicitly close the read-ahead iterator.
                        pull = asyncio.create_task(anext(wrapper))
                        await started.wait()
                        assert pull.cancel()
                        with pytest.raises(asyncio.CancelledError):
                            await pull
                    await session.close()
                    assert finished.is_set()
                    assert response.is_closed
                assert http._transport._pool._requests == []
        finally:
            server.close()
            await server.wait_closed()

    asyncio.run(asyncio.wait_for(scenario(), timeout=5))
