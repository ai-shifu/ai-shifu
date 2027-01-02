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
@pytest.mark.parametrize("translate", [True, False])
async def test_sales_task_only_teaches_model_prose(
    streaming: bool, parsed: bool, translate: bool
) -> None:
    """A single input collects a distinct answer even after a session round trip."""
    question = (
        "From this request alone, can you identify the file, time range and deliverable?"
        if translate
        else QUESTION
    )
    prose = "Consider the recipient.\n\n" + question if translate else PROSE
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
            yield prose[:14]
            yield prose[14:]
            args = {
                "type": "text",
                "question": question,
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
            yield "That is clear now." if translate else "这样就明确了。"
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
    if translate:
        engine.output_language = "English"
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
    review = instructions.split("## If the submission does not pass")[1].split(
        "## If the submission passes"
    )[0]
    assert review.index("ask it in full") < review.index("leaves the choice to you")
    assert "Keep every detail the author asks about" in review
    direction, ordinary = instructions.split(
        "## Checking direction with an authored count"
    )[1].split("## Ordinary feedback")
    assert "Reusing the text box means copying the placeholder" in direction
    assert "`focuses`. Omit `phase`" in direction
    assert "repeat it in prose and keep its key" in ordinary
    if translate:
        assert "current output language is English" in instructions
        assert "Translate all required items together" in reference["notice"]
        assert "verbatim phrase" not in reference["notice"]
    else:
        assert (
            "Preserve any list in that question as one verbatim phrase"
            in reference["notice"]
        )
    tool = next(t for t in request_info.function_tools if t.name == "interact")
    assert "compound checks" not in tool.description
    assert "independent checks" in " ".join(tool.description.split())
    assert "".join(e.text for e in events if isinstance(e, ContentDelta)) == prose
    (request,) = [e for e in events if isinstance(e, InteractionRequest)]
    assert request.spec.question == question
    assert request.spec.source_question == ORIGINAL
    assert request.spec.placeholder == "说说你的想法"
    assert any(
        isinstance(e, ContentDelta) and e.prepared_content == prose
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
        == ORIGINAL + prose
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
        question: CORRECTION,
    }
