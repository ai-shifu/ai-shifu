"""Exercise complete model input limits at the real gateway boundary."""

import json
from collections.abc import Iterator

import pytest
from flaskr.api.llm import markdownflow_model as gw
from flaskr.api.llm.markdownflow_budget import (
    INPUT_BUDGET_BYTES,
    input_budget_bytes_for,
)
from flaskr.service.learn.agent.memory_admission import make_request_check
from markdownflow.engine import (
    ContinueTurn,
    Engine,
    ErrorEvent,
    InteractionResponseTurn,
    Session,
    TurnDone,
)
from markdownflow.engine.events import InputBudgetExceededError
from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.tools import ToolDefinition

from tests.service.learn.agent.test_gateway_model import FakeChunk, FakeSpan

pytestmark = pytest.mark.anyio


async def test_bounded_recall_result_still_counts_against_the_complete_input_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []

    def chat(**kwargs: object) -> Iterator[FakeChunk]:
        calls.append(kwargs)
        if kwargs["messages"][-1]["role"] == "tool":
            yield FakeChunk(result="Apply the recalled goal.", finish_reason="stop")
        else:
            yield FakeChunk(
                tool_call_deltas=[
                    {
                        "index": 0,
                        "id": "recall-goal",
                        "name": "recall",
                        "arguments": json.dumps({"key": "goal"}),
                    }
                ],
                finish_reason="tool_calls",
            )

    monkeypatch.setattr(gw, "chat_llm", chat)
    value = "complete value " + "é" * 2000

    async def run(limit: int) -> tuple[Session, list]:
        engine = Engine(_model(limit), memory_recall=True, memory_context_limit=100)
        session = await engine.new_session("Teach a useful example.")
        session.user_memory["goal"] = value
        return session, [event async for event in engine.run_turn(session)]

    _, successful = await run(INPUT_BUDGET_BYTES)
    assert isinstance(successful[-1], TurnDone)
    assert len(calls) == 2
    initial_size = len(
        json.dumps(
            {"messages": calls[0]["messages"], "tools": calls[0]["tools"]},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    )
    assert json.loads(calls[1]["messages"][-1]["content"])["value"] == value
    calls.clear()
    session, refused = await run(initial_size)
    assert len(calls) == 1
    assert isinstance(refused[-1], ErrorEvent)
    assert refused[-1].code == "input_budget_exceeded"
    assert session.user_memory == {"goal": value}
    assert not session.finished


def _model(limit: int = INPUT_BUDGET_BYTES) -> gw.GatewayModel:
    return gw.GatewayModel(
        app=None,
        model="test-model",
        user_id="learner",
        span=FakeSpan(),
        input_budget_bytes=limit,
    )


def _size(messages: list, parameters: ModelRequestParameters) -> int:
    return len(
        json.dumps(
            {"messages": gw.map_messages(messages), "tools": gw.map_tools(parameters)},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    )


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("value", ["plain", '\n\t"\\' * 10, "é🙂" * 10])
async def test_exact_utf8_envelope_boundary_is_sent_unchanged(
    monkeypatch: pytest.MonkeyPatch,
    stream: bool,
    value: str,
) -> None:
    seen = []

    def chat(**kwargs: object) -> Iterator[FakeChunk]:
        seen.append(kwargs)
        yield FakeChunk(result="A useful example.", finish_reason="stop")

    monkeypatch.setattr(gw, "chat_llm", chat)
    messages = [ModelRequest(parts=[UserPromptPart(value)], instructions="Teach.")]
    parameters = ModelRequestParameters(
        function_tools=[
            ToolDefinition(
                name="lookup",
                description=value,
                parameters_json_schema={"type": "object"},
            )
        ]
    )
    size = _size(messages, parameters)

    async def request(model: gw.GatewayModel) -> None:
        if stream:
            async with model.request_stream(messages, None, parameters) as response:
                async for _ in response:
                    pass
        else:
            await model.request(messages, None, parameters)

    for limit in (size, size - 1):
        model = _model(limit)
        if limit < size:
            with pytest.raises(InputBudgetExceededError):
                await request(model)
        else:
            await request(model)
    assert len(seen) == 1
    assert seen[0]["messages"] == gw.map_messages(messages)
    assert seen[0]["tools"] == gw.map_tools(parameters)
    assert messages[0].parts[0].content == value


@pytest.mark.parametrize(
    "source",
    [
        "instructions",
        "script",
        "history",
        "tool_arguments",
        "tool_results",
        "tools",
    ],
)
async def test_every_input_source_counts_before_gateway_io(
    monkeypatch: pytest.MonkeyPatch,
    source: str,
) -> None:
    calls = []
    monkeypatch.setattr(gw, "chat_llm", lambda **kw: calls.append(kw))
    large = "x" * INPUT_BUDGET_BYTES
    messages = [ModelRequest(parts=[UserPromptPart("Teach.")])]
    parameters = ModelRequestParameters()
    if source == "instructions":
        messages[0].instructions = large
    elif source == "script":
        messages[0].parts[0].content = "<script>" + large + "</script>"
    elif source == "history":
        messages.extend(
            [
                ModelResponse(parts=[TextPart(large)]),
                ModelRequest(parts=[UserPromptPart("Continue.")]),
            ]
        )
    elif source in {"tool_arguments", "tool_results"}:
        messages.extend(
            [
                ModelResponse(
                    parts=[
                        ToolCallPart(
                            "lookup",
                            {"text": large if source == "tool_arguments" else "small"},
                            "lookup-1",
                        )
                    ]
                ),
                ModelRequest(
                    parts=[
                        ToolReturnPart(
                            "lookup",
                            large if source == "tool_results" else "small",
                            "lookup-1",
                        )
                    ]
                ),
            ]
        )
    else:
        parameters = ModelRequestParameters(
            function_tools=[
                ToolDefinition(
                    name="lookup",
                    description=large,
                    parameters_json_schema={"type": "object"},
                )
            ]
        )
    with pytest.raises(InputBudgetExceededError, match="application budget"):
        await _model().request(messages, None, parameters)
    assert not calls


async def test_legacy_body_markers_do_not_expand_and_original_memory_survives(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []

    def chat(**kwargs: object) -> Iterator[FakeChunk]:
        calls.append(kwargs)
        yield FakeChunk(
            result="Continue with the available context.", finish_reason="stop"
        )

    monkeypatch.setattr(gw, "chat_llm", chat)
    engine = Engine(_model(), memory_context_limit=32768)
    answer = "z" * 70000
    source = "{{answer}}\n" * 4
    session = await engine.new_session(source, memory={"answer": answer})
    events = [event async for event in engine.run_turn(session)]
    assert len(calls) == 1
    request = json.dumps(calls[0]["messages"], ensure_ascii=False)
    assert answer not in request
    assert f"<script>\n{source}\n</script>" in calls[0]["messages"][-1]["content"]
    assert isinstance(events[-1], TurnDone)
    assert session.memory["answer"] == answer
    assert not session.finished


async def test_oversized_pending_answer_survives_snapshot_and_successful_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = []
    question = "What would you like to learn?"

    def chat(**kwargs: object) -> Iterator[FakeChunk]:
        seen.append(kwargs["messages"])
        if len(seen) == 1:
            yield FakeChunk(result=f"{question}\n")
            yield FakeChunk(
                tool_call_deltas=[
                    {
                        "index": 0,
                        "id": "q",
                        "name": "interact",
                        "arguments": json.dumps({"type": "text", "question": question}),
                    }
                ],
                finish_reason="tool_calls",
            )
        else:
            yield FakeChunk(result="Apply your goal.", finish_reason="stop")

    monkeypatch.setattr(gw, "chat_llm", chat)
    engine = Engine(_model(), memory_context_limit=32768)
    session = await engine.new_session("Ask about the learner's goal and explain.")
    _ = [event async for event in engine.run_turn(session)]
    history = session.to_dict()["messages"]
    answer = "complete learner answer " + "z" * INPUT_BUDGET_BYTES
    events = [
        event
        async for event in engine.run_turn(
            session,
            InteractionResponseTurn(id="q", values=[answer]),
        )
    ]
    assert len(seen) == 1
    assert isinstance(events[-1], ErrorEvent)
    assert events[-1].code == "input_budget_exceeded"
    assert session.memory[question] == answer
    assert session.answers
    assert session.to_dict()["messages"] == history
    assert not session.finished
    session = Session.loads(session.dumps())
    retry = Engine(_model(INPUT_BUDGET_BYTES * 4), memory_context_limit=32768)
    events = [event async for event in retry.run_turn(session, ContinueTurn())]
    assert isinstance(events[-1], TurnDone)
    assert answer in seen[-1][-1]["content"]
    assert session.memory[question] == answer
    assert not session.answers
    assert session.to_dict()["messages"][: len(history)] == history


async def test_every_tool_loop_request_is_checked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []

    def chat(**kwargs: object) -> Iterator[FakeChunk]:
        calls.append(kwargs)
        yield FakeChunk(result="x" * INPUT_BUDGET_BYTES)
        yield FakeChunk(
            tool_call_deltas=[
                {
                    "index": 0,
                    "id": "m",
                    "name": "remember",
                    "arguments": json.dumps({"key": "note", "value": "useful"}),
                }
            ],
            finish_reason="tool_calls",
        )

    monkeypatch.setattr(gw, "chat_llm", chat)
    engine = Engine(_model())
    session = await engine.new_session("Teach and take a note.")
    events = [event async for event in engine.run_turn(session)]
    assert len(calls) == 1
    assert isinstance(events[-1], ErrorEvent)
    assert events[-1].code == "input_budget_exceeded"


async def test_oversized_admission_input_refuses_memory_without_gateway_io(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []
    monkeypatch.setattr(gw, "chat_llm", lambda **kw: calls.append(kw))
    check = make_request_check(_model())
    assert (
        await check("Please remember " + "x" * INPUT_BUDGET_BYTES, "note", "value")
        is False
    )
    assert not calls


@pytest.mark.parametrize("limit", [0, -1])
def test_invalid_gateway_budget_is_rejected(limit: int) -> None:
    with pytest.raises(ValueError, match="must be positive"):
        _model(limit)


async def test_budget_retries_do_not_consume_the_turn_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []
    monkeypatch.setattr(gw, "chat_llm", lambda **kw: calls.append(kw))
    engine = Engine(_model(), turn_limit=200)
    session = await engine.new_session("Teach.")
    session.turn = 199
    session.messages = [
        ModelRequest(parts=[UserPromptPart("x" * INPUT_BUDGET_BYTES)]),
        ModelResponse(parts=[TextPart("Earlier explanation.")]),
    ]
    for _ in range(3):
        events = [event async for event in engine.run_turn(session, ContinueTurn())]
        assert isinstance(events[-1], ErrorEvent)
        assert events[-1].code == "input_budget_exceeded"
        assert session.turn == 199
        assert not session.finished
        session = Session.loads(session.dumps())
    assert not calls


async def test_accepted_finish_stands_when_its_followup_request_is_oversized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []
    gateway = _model()

    def chat(**kwargs: object) -> Iterator[FakeChunk]:
        calls.append(kwargs)
        gateway._input_budget_bytes = 1
        yield FakeChunk(
            tool_call_deltas=[
                {
                    "index": 0,
                    "id": "done",
                    "name": "finish",
                    "arguments": json.dumps(
                        {"summary": "All required teaching completed."}
                    ),
                }
            ],
            finish_reason="tool_calls",
        )

    monkeypatch.setattr(gw, "chat_llm", chat)
    engine = Engine(gateway)
    session = await engine.new_session("Finish when all required teaching is complete.")
    events = [event async for event in engine.run_turn(session)]
    assert len(calls) == 1
    assert isinstance(events[-1], TurnDone)
    assert events[-1].reason == "finished"
    assert session.finished is True
    assert not any(isinstance(event, ErrorEvent) for event in events)


def test_budget_follows_the_model_input_token_ceiling() -> None:
    assert input_budget_bytes_for(None) == INPUT_BUDGET_BYTES
    assert input_budget_bytes_for(1_048_576) == 1_048_576
    # A known small ceiling never lowers the budget below the old default.
    assert input_budget_bytes_for(32_768) == INPUT_BUDGET_BYTES


async def test_lookup_only_when_the_model_can_raise_the_default_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lookups = []
    calls = []

    def resolve(model: str, metadata: dict | None) -> int | None:
        lookups.append((model, metadata))
        return 2 * INPUT_BUDGET_BYTES

    def chat(**kwargs: object) -> Iterator[FakeChunk]:
        calls.append(kwargs)
        yield FakeChunk(result="Answer", finish_reason="stop")

    monkeypatch.setattr(gw, "resolve_llm_max_input_tokens", resolve)
    monkeypatch.setattr(gw, "chat_llm", chat)
    course = {"model_selection_scope": "course"}
    model = gw.GatewayModel(
        app=None, model="1", user_id="learner", span=FakeSpan(), usage_metadata=course
    )

    async def ask(n: int) -> None:
        await model.request(
            [ModelRequest(parts=[UserPromptPart("x" * n)])],
            None,
            ModelRequestParameters(),
        )

    await ask(256)
    assert not lookups
    await ask(INPUT_BUDGET_BYTES)
    await ask(INPUT_BUDGET_BYTES + 4)
    with pytest.raises(InputBudgetExceededError):
        await ask(2 * INPUT_BUDGET_BYTES)
    assert lookups == [("1", course)]
    assert len(calls) == 3


def test_gateway_model_defaults_its_budget_from_the_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    limits = {"qwen/glm-5.3": 1_048_576}
    seen = []

    def resolve(model: str, metadata: dict | None) -> int | None:
        seen.append(metadata)
        return limits.get(model)

    monkeypatch.setattr(gw, "resolve_llm_max_input_tokens", resolve)

    def model(name: str, **kwargs: object) -> gw.GatewayModel:
        return gw.GatewayModel(
            app=None, model=name, user_id="learner", span=FakeSpan(), **kwargs
        )

    large = INPUT_BUDGET_BYTES + 1
    assert model("qwen/glm-5.3")._budget_for_size(large) == 1_048_576
    assert model("unknown")._budget_for_size(large) == INPUT_BUDGET_BYTES
    # A course selection is resolved with the metadata the gateway will use.
    course = {"model_selection_scope": "course"}
    course_model = model("qwen/glm-5.3", usage_metadata=course)
    assert course_model._budget_for_size(large) == 1_048_576
    assert seen[-1] == course
    # An explicit budget (a summary request, a private completion) still wins.
    assert (
        model("qwen/glm-5.3", input_budget_bytes=40_960)._budget_for_size(1) == 40_960
    )
