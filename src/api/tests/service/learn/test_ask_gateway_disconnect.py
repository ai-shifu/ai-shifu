"""Verify cleanup and accounting when a learner leaves a streaming answer."""

import pytest


@pytest.mark.no_mock_llm
def test_plain_ask_disconnect_closes_silent_stream_and_accounts_once(
    app: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep the real gateway between the plain follow-up and a quiet SDK stream."""
    import asyncio
    import types
    from threading import Event

    from flaskr.api import llm
    from flaskr.service.learn.ask import handler as module

    from tests.service.learn.test_handle_input_ask_provider import (
        _collect_content_chunks,
        _Context,
        _DummyTrace,
        _setup_handle_input_ask_patches,
    )

    config = {"provider": "llm", "mode": "provider_then_llm", "config": {}}
    _setup_handle_input_ask_patches(monkeypatch, module, config)
    context = _Context()
    context._stop_event = Event()
    closed = Event()
    records = []
    requests = []

    async def completion(**kwargs: object) -> object:
        requests.append(kwargs)

        async def reply() -> object:
            try:
                yield types.SimpleNamespace(
                    id="lesson",
                    choices=[
                        types.SimpleNamespace(
                            delta=types.SimpleNamespace(content="Partial"),
                            finish_reason=None,
                        )
                    ],
                    usage=types.SimpleNamespace(
                        prompt_tokens=9, completion_tokens=3, total_tokens=12
                    ),
                )
                context._stop_event.set()
                await asyncio.wait_for(asyncio.Event().wait(), timeout=3)
            finally:
                closed.set()

        return reply()

    monkeypatch.setattr(llm.litellm, "acompletion", completion, raising=False)
    monkeypatch.setattr(
        llm,
        "get_litellm_params_and_model",
        lambda _model: ({"api_key": "offline"}, "test", "test"),
    )
    monkeypatch.setattr(
        llm,
        "_prepare_litellm_request_kwargs",
        lambda _provider, _model, _params, kwargs, **_options: kwargs,
    )
    monkeypatch.setattr(llm, "_get_llm_max_output_tokens", lambda *_args: 512)
    monkeypatch.setattr(
        llm, "record_llm_usage", lambda *_args, **kwargs: records.append(kwargs)
    )
    events = module.handle_input_ask(
        app=app,
        context=context,
        user_info=types.SimpleNamespace(user_id="user-1"),
        attend_id="attend-1",
        user_input="question",
        outline_item_info=types.SimpleNamespace(
            shifu_bid="shifu-1", bid="outline-1", title="Lesson", position=1
        ),
        trace_args={},
        trace=_DummyTrace(),
    )
    seen = []
    with pytest.raises(GeneratorExit):
        seen.extend(events)
    assert _collect_content_chunks(seen) == ["Partial"]
    assert closed.is_set()
    assert len(requests) == 1
    assert len(records) == 1
    assert records[0]["status"] == 1
    assert (records[0]["input"], records[0]["output"]) == (9, 3)
