"""TeleAgent sales task. The surrounding script and follow-up answer are synthetic."""

import json
from collections.abc import AsyncIterator

import pytest
from markdownflow.engine import (
    ContentDelta,
    Engine,
    ErrorEvent,
    InteractionRequest,
    InteractionResponseTurn,
    ScriptBundle,
    Session,
)
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel

ORIGINAL = "哪条指令更具体？为什么？"
SUBMISSION = "A 更有结果，"
CORRECTION = "没有指定数据文件、统计时间范围和交付形式。"
QUESTION = (
    "如果只给你“分析一下销售数据”这句话，你会知道该打开哪个文件、"
    "看哪段时间的数据、最后交给你什么形式的东西吗？"
)
PROSE = "先想想接到任务的人会怎么做。\n\n" + QUESTION
RULE = "首次回答不完整时，只提示一个方面。"
CRITERION = "说明任务需要明确的信息。"
SCRIPT = (
    f"{RULE}\n\n## 练习\n{ORIGINAL}\n?[{{{{{ORIGINAL}}}}}...说说你的想法]\n\n{CRITERION}"
    "\n请从接任务者的角度追问一次，能否确定文件、时间范围和交付形式。"
)


@pytest.mark.anyio
@pytest.mark.parametrize("parsed", [True, False])
@pytest.mark.parametrize("streaming", [True, False])
async def test_sales_task_only_teaches_model_prose(
    streaming: bool, parsed: bool
) -> None:
    """A single input collects a distinct answer even after a session round trip."""
    calls = 0
    requests: list[AgentInfo] = []

    async def model(
        _messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield ORIGINAL
            args = {"type": "text", "question": ORIGINAL, "placeholder": "说说你的想法"}
        elif calls == 2:
            requests.append(info)
            tool = next(t for t in info.function_tools if t.name == "interact")
            assert "guiding_question" not in json.dumps(tool.parameters_json_schema)
            yield PROSE[:14]
            yield PROSE[14:]
            args = {
                "type": "text",
                "question": QUESTION,
                "feedback": {
                    "answer_id": "q1",
                    "rule_quote": RULE,
                    "aspect_limit": 1,
                    "accepted_quotes": [SUBMISSION],
                    "focuses": [
                        {
                            "criterion_quote": CRITERION,
                            "submission_quote": None,
                            "observed_issue": "还没有说明原因。",
                        }
                    ],
                },
            }
        else:
            yield "这样就明确了。"
            yield {
                0: DeltaToolCall(
                    name="finish",
                    tool_call_id="end",
                    json_args=json.dumps(
                        {
                            "summary": "Discussed the task.",
                            "feedback": {
                                "answer_id": "q2",
                                "phase": "accepted",
                                "submission_quote": CORRECTION,
                                "reason": "The answer identifies all three missing details.",
                            },
                        }
                    ),
                )
            }
            return
        yield {
            0: DeltaToolCall(
                name="interact", tool_call_id=f"q{calls}", json_args=json.dumps(args)
            )
        }

    engine = Engine(
        FunctionModel(stream_function=model),
        memory_admission=True,
        feedback_contract=True,
        stream_answer_feedback=streaming,
    )
    session = await engine.new_session(
        ScriptBundle(script=SCRIPT, parsed_controls=parsed)
    )
    first = [event async for event in engine.run_turn(session)]
    assert any(isinstance(e, InteractionRequest) and e.id == "q1" for e in first)
    events = [
        event
        async for event in engine.run_turn(
            session, InteractionResponseTurn(id="q1", text=SUBMISSION)
        )
    ]
    assert not [e for e in events if isinstance(e, ErrorEvent)]
    assert calls == 2
    (request_info,) = requests
    instructions = request_info.instructions or ""
    reference = json.loads(
        instructions[instructions.index('{"status":"authored_section"') :]
    )
    assert "文件、时间范围和交付形式" in reference["text"]
    assert "one judgment about several named items is one focus" in reference["notice"]
    assert "turn that instruction into direct speech" in reference["notice"]
    assert "each detail the author explicitly asks" in instructions
    assert "one focus and one guiding question" in " ".join(instructions.split())
    tool = next(t for t in request_info.function_tools if t.name == "interact")
    assert "compound checks" not in tool.description
    assert "independent checks" in " ".join(tool.description.split())
    assert "".join(e.text for e in events if isinstance(e, ContentDelta)) == PROSE
    (request,) = [e for e in events if isinstance(e, InteractionRequest)]
    assert request.spec.question == QUESTION
    assert request.spec.source_question == ORIGINAL
    assert request.spec.placeholder == "说说你的想法"
    assert any(
        isinstance(e, ContentDelta) and e.prepared_content == PROSE
        for e in events[: events.index(request)]
    )
    restored = Session.loads(session.dumps())
    assert restored.memory == {ORIGINAL: SUBMISSION}
    assert (
        "".join(
            p.content
            for m in restored.messages
            if isinstance(m, ModelResponse)
            for p in m.parts
            if isinstance(p, TextPart)
        )
        == ORIGINAL + PROSE
    )
    final = [
        event
        async for event in engine.run_turn(
            restored, InteractionResponseTurn(id="q2", text=CORRECTION)
        )
    ]
    assert not [e for e in final if isinstance(e, ErrorEvent)]
    assert restored.finished
    assert restored.memory == {
        ORIGINAL: SUBMISSION,
        QUESTION: CORRECTION,
    }
