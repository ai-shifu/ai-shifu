"""Exercise generated questions with replayed lessons and a local feedback judge."""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING

import pytest
from markdownflow import Session
from pydantic_ai.messages import ModelResponse, ToolCallPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel

from scripts import evaluate_mdf_interactions as evaluator

if TYPE_CHECKING:
    from pydantic_ai.messages import ModelMessage
    from pydantic_ai.models.function import AgentInfo


def _case(case_id: str) -> evaluator.Case:
    return next(case for case in evaluator.load_cases() if case.id == case_id)


@pytest.mark.parametrize(
    ("case_id", "count", "select", "values", "text"),
    [
        ("dynamic-single", 4, [1], ["安排固定时段"], None),
        ("dynamic-multi", 4, [0, 2], ["拍树影", "拍跑道"], None),
        ("dynamic-memory-text", 0, [], [], "竹条"),
        ("dynamic-same-hint", 0, [], [], "确认交换桌有没有摆好"),
        ("dynamic-single-custom", 3, [], [], "岸边的蓝色长椅"),
        (
            "dynamic-multi-note",
            4,
            [0, 2],
            ["征集照片", "给照片写说明"],
            "帮忙给志愿者拍合影",
        ),
    ],
)
def test_generated_question_replays_after_reload(
    case_id: str, count: int, select: list[int], values: list[str], text: str | None
) -> None:
    case = _case(case_id)
    step = case.steps[-1]
    assert not case.replay_only
    assert not step.values
    assert step.dynamic_answer.option_count == count
    assert step.dynamic_answer.select == select

    result = asyncio.run(evaluator.evaluate_case(case))

    assert result["status"] == "first_attempt_pass", result["failures"]
    question, answer = result["steps"][-2:]
    assert answer["reloaded"]
    assert answer["outcome"] == "finished"
    assert answer["submission"] == {
        "values": values,
        "shown": values + ([text] if text else []),
        "text": text,
    }
    assert question["memory"] == answer["memory_before"]
    assert question["memory"].items() <= answer["memory"].items()


def _judge(evidence: list[str]) -> FunctionModel:
    def judge(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        prompt = next(p for p in messages[-1].parts if isinstance(p, UserPromptPart))
        payload = json.loads(prompt.content)
        key = "asked"
        if "required_meaning" in payload:
            key = "covered"
            payload.pop("prose")
            evidence.append(json.dumps(payload, ensure_ascii=False))
        return ModelResponse(
            parts=[ToolCallPart(info.output_tools[0].name, {key: True, "reason": "OK"})]
        )

    return FunctionModel(judge)


def test_live_repeats_use_fresh_values_and_show_the_judge_the_learner_choice() -> None:
    case = _case("dynamic-multi-note")
    original = case.model_dump()
    evidence = []
    for repeat in (1, 2):
        responses = case.model_copy(deep=True).replay
        responses[1].calls[0].args["options"] = [
            {"display": f"Task {repeat}-{i}", "value": f"id-{repeat}-{i}"}
            for i in range(4)
        ]
        result = asyncio.run(
            evaluator.evaluate_case(
                case,
                evaluator.Replay(responses).model,
                repeat=repeat,
                judge_model=_judge(evidence),
            )
        )

        assert result["status"] == "first_attempt_pass", result["failures"]
        answer = result["steps"][-1]
        values = [f"id-{repeat}-0", f"id-{repeat}-2"]
        note = case.steps[-1].text
        shown = [f"Task {repeat}-0", f"Task {repeat}-2", note]
        assert answer["submission"] == {
            "values": values,
            "shown": shown,
            "text": note,
        }
        assert f"{', '.join(values)}; {note}" in answer["memory"].values()
        assert len(evidence) == repeat
        assert all(label in evidence[-1] for label in shown)
        assert f"Task {repeat}-1" not in evidence[-1]
        assert not any(value in evidence[-1] for value in values)
        assert case.model_dump() == original


@pytest.mark.parametrize("live", [False, True])
@pytest.mark.parametrize("invalid", ["short", "duplicate-display", "duplicate-value"])
def test_unusable_options_stop_before_submitting_an_answer(
    invalid: str, live: bool
) -> None:
    case = _case("dynamic-single")
    options = case.replay[0].calls[0].args["options"]
    if invalid == "short":
        options.pop()
    elif invalid == "duplicate-display":
        options[-1] = {"display": options[1]["display"], "value": "different"}
    else:
        options[-1]["value"] = options[1]["display"]

    model = evaluator.Replay(case.replay).model if live else None
    result = asyncio.run(evaluator.evaluate_case(case, model, judge_model=_judge([])))

    assert result["status"] == "behavior_failure"
    assert result["model_requests"] == 1
    assert not any(step.get("submission") for step in result["steps"])


@pytest.mark.parametrize("corruption", ["reordered-buttons", "lost-answer"])
def test_reload_detects_changed_options_or_lost_answer(
    monkeypatch: pytest.MonkeyPatch, corruption: str
) -> None:
    load = Session.loads

    def corrupted(data: str) -> Session:
        session = load(data)
        if corruption == "reordered-buttons" and session.pending:
            session.pending[0].spec.options.reverse()
        elif corruption == "lost-answer" and session.finished:
            session.memory.clear()
        return session

    monkeypatch.setattr(Session, "loads", staticmethod(corrupted))
    result = asyncio.run(evaluator.evaluate_case(_case("dynamic-single")))

    assert result["status"] == "behavior_failure"
    assert result["model_requests"] == (1 if corruption == "reordered-buttons" else 2)


def test_dynamic_answer_cannot_replace_seeded_memory() -> None:
    case = _case("dynamic-memory-text")
    case.replay[0].calls[0].args["question"] = next(iter(case.memory))

    result = asyncio.run(evaluator.evaluate_case(case))

    assert result["status"] == "behavior_failure"


@pytest.mark.parametrize("live", [False, True])
def test_same_hint_cannot_reuse_the_previous_answer_binding(live: bool) -> None:
    case = _case("dynamic-same-hint")
    del case.replay[1].calls[0].args["generated_control"]
    # Valid feedback lets the engine finish even if the second answer replaced the first.
    case.replay[-1].calls[0].args["feedback"] = {
        "answer_id": "replay-2-0",
        "phase": "accepted",
        "submission_quote": case.steps[-1].text,
        "reason": "The learner named one thing to check.",
    }

    model = evaluator.Replay(case.replay).model if live else None
    result = asyncio.run(evaluator.evaluate_case(case, model, judge_model=_judge([])))

    assert result["status"] == "behavior_failure"
    assert result["model_requests"] <= len(case.replay)


@pytest.mark.parametrize("field", ["expected", "replay_expected"])
def test_dynamic_answers_reject_conflicting_memory_checks(field: str) -> None:
    action = _case("dynamic-single").steps[-1].model_dump()
    action[field] = {"outcome": "finished", "memory": {"fixed": "missing"}}
    with pytest.raises(ValueError, match="memory"):
        evaluator.Step.model_validate(action)


@pytest.mark.parametrize("select", [[-1], [4], [0, 0]])
def test_dynamic_answers_reject_invalid_positions(select: list[int]) -> None:
    with pytest.raises(ValueError, match="position"):
        evaluator.DynamicAnswer(option_count=4, select=select)


def test_dynamic_suite_runs_in_both_modes_without_changing_smoke() -> None:
    cases = evaluator.load_cases()
    dynamic = {case.id for case in cases if "dynamic" in case.tags}
    assert len(dynamic) == 6
    for live in (True, False):
        selected, skipped = evaluator.select_cases(cases, [], "dynamic", live=live)
        assert not skipped
        assert {c.id for c in selected} == dynamic
        smoke, _ = evaluator.select_cases(cases, [], "smoke", live=live)
        assert dynamic.isdisjoint(c.id for c in smoke)
        full, _ = evaluator.select_cases(cases, [], "all", live=live)
        assert dynamic.issubset(c.id for c in full)
