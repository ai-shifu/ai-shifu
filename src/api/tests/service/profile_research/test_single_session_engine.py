"""Profile questionnaires use the native full-script session and answer lifecycle."""

from __future__ import annotations

import copy
import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from flask import Flask
from flaskr.api.markdownflow import Session
from flaskr.common.cache_provider import InMemoryCacheProvider
from flaskr.service.profile.api import SYS_USER_NICKNAME
from flaskr.service.profile_research.engine_runtime import (
    ProfileTurnResult,
    profile_answer_evidence,
    run_profile_turn,
)
from flaskr.service.profile_research.runtime import ProfileResearchRuntime
from flaskr.service.profile_research.session import (
    PROFILE_ONBOARDING_PURPOSE,
    ProfileResearchError,
    _ProfileResearchSession,
    _ProfileResearchSessionStore,
)
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel

Stream = AsyncIterator[str | dict[int, DeltaToolCall]]


def _session(document: str) -> _ProfileResearchSession:
    return _ProfileResearchSession(
        session_id="single-native-session",
        user_bid="profile-learner",
        purpose=PROFILE_ONBOARDING_PURPOSE,
        document=document,
        model="test-model",
        temperature=0.3,
        output_language="en-US",
        config_revision=10,
    )


def _question(
    call_id: str,
    variable: str | None,
    *,
    kind: str = "text",
    prompt: str = "Your answer?",
    placeholder: str | None = None,
    options: list[dict[str, str]] | None = None,
) -> DeltaToolCall:
    args: dict[str, Any] = {"type": kind, "prompt": prompt}
    if variable is not None:
        args["variable"] = variable
    if options:
        args["options"] = options
    if placeholder is not None:
        args["placeholder"] = placeholder
    return DeltaToolCall(
        name="interact", tool_call_id=call_id, json_args=json.dumps(args)
    )


def _finish() -> dict[int, DeltaToolCall]:
    return {
        0: DeltaToolCall(
            name="finish", tool_call_id="finish", json_args='{"summary":"Done"}'
        )
    }


def _returns(
    messages: list[ModelMessage], tool: str = "interact"
) -> list[ToolReturnPart]:
    return [
        part
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart) and part.tool_name == tool
    ]


def _content(result: ProfileTurnResult) -> str:
    return "".join(chunk.content for chunk in result.chunks)


@pytest.mark.parametrize(
    ("narration", "question"),
    [
        ("Your role?", "Your role?"),
        ("先问一个问题：你想学什么？", "你想学什么？"),
        ("", "Your role?"),
        ("Welcome to the questionnaire.", "Your role?"),
        ("Which value is largest?", "Which value is smallest?"),
    ],
)
def test_question_argument_never_adds_to_model_prose(
    narration: str, question: str
) -> None:
    session = _session("Ask about the learner, then wait for the answer.")
    calls = 0

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> Stream:
        nonlocal calls
        calls += 1
        if narration:
            yield narration
        yield {
            0: DeltaToolCall(
                name="interact",
                tool_call_id=f"attempt-{calls}",
                json_args=json.dumps(
                    {
                        "type": "text",
                        "question": question,
                        "placeholder": "Your answer",
                    }
                ),
            )
        }

    result = run_profile_turn(session, {}, FunctionModel(stream_function=script))
    interaction = result.chunks[-1]
    assert calls == 1
    assert interaction.interaction_id == f"attempt-{calls}"
    assert interaction.interaction.endswith("...Your answer]")
    assert _content(result).strip() == narration
    pending = Session.from_dict(session.engine_session).pending[0]
    assert pending.tool_call_id == interaction.interaction_id
    assert pending.spec.question == question


def test_pending_queue_and_reload_return_only_controls_with_answer_identity() -> None:
    session = _session("Ask two questions and retain both answers.")
    calls = 0

    async def script(messages: list[ModelMessage], _info: AgentInfo) -> Stream:
        nonlocal calls
        calls += 1
        if _returns(messages, "finish"):
            yield " "
        elif answers := _returns(messages):
            assert [(answer.tool_call_id, answer.content) for answer in answers] == [
                ("first", "Learner wrote: One"),
                ("second", "Learner wrote: Two"),
            ]
            yield _finish()
        else:
            yield "First question?"
            yield {
                0: _question("first", None, prompt="First question?"),
                1: _question("second", None, prompt="Second question?"),
            }

    model = FunctionModel(stream_function=script)
    first = run_profile_turn(session, {}, model)
    assert first.chunks[-1].interaction.startswith("?[")
    second = run_profile_turn(session, {"input": ["One"]}, model)
    assert second.input_accepted
    assert second.chunks[-1].interaction == first.chunks[-1].interaction
    assert "Second question?" not in _content(second)
    assert second.chunks[-1].interaction_id == "second"
    session = _ProfileResearchSession.from_cache_payload(session.to_cache_payload())
    reloaded = run_profile_turn(session, {}, model)
    assert reloaded.chunks[-1].interaction == second.chunks[-1].interaction
    assert reloaded.chunks[-1].interaction_id == "second"
    assert calls == 1
    final = run_profile_turn(session, {"input": ["Two"]}, model)
    assert final.input_accepted
    assert final.finished
    assert [item["answer"] for item in profile_answer_evidence(session)] == [
        "Learner wrote: One",
        "Learner wrote: Two",
    ]


def test_complete_source_and_history_survive_sequential_questions_and_finish() -> None:
    document = (
        "Introduce the questionnaire.\n---\n"
        "?[%{{role}}Teacher//teacher|Engineer//engineer]\n---\n"
        "If role is teacher, ask which learners they teach.\n"
        "?[%{{learners}}...Who do you teach?]"
    )
    session = _session(document)
    calls: list[list[ModelMessage]] = []

    async def script(messages: list[ModelMessage], _info: AgentInfo) -> Stream:
        calls.append(messages)
        if _returns(messages, "finish"):
            yield "Thank you."
        elif len(_returns(messages)) == 2:
            yield "All done."
            yield _finish()
        elif _returns(messages):
            assert _returns(messages)[0].content == "Learner chose: teacher"
            yield {0: _question("learners", "learners", prompt="Who do you teach?")}
        else:
            initial = "\n".join(
                str(part.content)
                for message in messages
                if isinstance(message, ModelRequest)
                for part in message.parts
                if isinstance(part, UserPromptPart)
            )
            assert "If role is teacher" in initial
            assert "Who do you teach?" in initial
            assert "profile_research_prior_evidence" not in initial
            yield "Welcome."
            yield {
                0: _question(
                    "role",
                    "role",
                    kind="single",
                    prompt="Your role?",
                    options=[
                        {"display": "Teacher", "value": "teacher"},
                        {"display": "Engineer", "value": "engineer"},
                    ],
                )
            }

    model = FunctionModel(stream_function=script)
    first = run_profile_turn(session, {}, model)
    assert first.reason == "interaction"
    assert first.chunks[-1].interaction_id == "role"
    assert not first.finished
    assert session.engine_session["script"]["script"] == document
    assert session.engine_session["id"] == session.session_id
    assert profile_answer_evidence(session) == []
    second = run_profile_turn(session, {"role": ["Teacher"]}, model)
    assert second.input_accepted
    assert second.chunks[-1].interaction_id == "learners"
    session = _ProfileResearchSession.from_cache_payload(session.to_cache_payload())
    last = run_profile_turn(session, {"learners": ["Adults"]}, model)
    assert last.finished
    assert last.input_accepted
    assert last.reason == "finished"
    assert session.variables == {"role": "teacher", "learners": "Adults"}
    assert profile_answer_evidence(session) == [
        {
            "prompt": "Your role?",
            "variable": "role",
            "answer": "Learner chose: teacher",
            "question_context": {
                "is_learner_fact": False,
                "options": [
                    {"display": "Teacher", "value": "teacher"},
                    {"display": "Engineer", "value": "engineer"},
                ],
            },
        },
        {
            "prompt": "Who do you teach?",
            "variable": "learners",
            "answer": "Learner wrote: Adults",
        },
    ]
    assert session.engine_session["id"] == "single-native-session"
    assert len(calls[-1]) > len(calls[0])


def test_multiple_pending_keep_native_answers_and_exclude_navigation_and_nickname() -> (
    None
):
    session = _session(
        "?[%{{goal}}...Goal?]\n?[%{{sys_user_nickname}}...Name?]\n"
        "?[Continue]\n?[%{{pace}}...Pace?]"
    )
    calls = 0

    async def script(messages: list[ModelMessage], _info: AgentInfo) -> Stream:
        nonlocal calls
        calls += 1
        if _returns(messages, "finish"):
            yield "Thank you."
        elif _returns(messages):
            assert len(_returns(messages)) == 4
            yield "Thanks."
            yield _finish()
        else:
            yield "Tell us about yourself."
            yield {
                0: _question("goal", "goal", prompt="Goal?"),
                1: _question("name", SYS_USER_NICKNAME, prompt="Name?"),
                2: _question(
                    "next",
                    None,
                    kind="single",
                    prompt="",
                    options=[{"display": "Next section", "value": "Continue"}],
                ),
                3: _question("pace", "pace", prompt="Pace?"),
            }

    model = FunctionModel(stream_function=script)
    first = run_profile_turn(session, {}, model)
    assert [chunk.interaction_id for chunk in first.chunks if chunk.interaction] == [
        "goal"
    ]
    assert len(session.engine_session["pending"]) == 4
    after_first = run_profile_turn(session, {"goal": ["Learn Python"]}, model)
    assert after_first.input_accepted
    assert after_first.chunks[-1].interaction_id == "name"
    assert calls == 1
    assert session.engine_session["answers"] == {"goal": "Learner wrote: Learn Python"}
    assert profile_answer_evidence(session) == [
        {"prompt": "Goal?", "variable": "goal", "answer": "Learner wrote: Learn Python"}
    ]
    session = _ProfileResearchSession.from_cache_payload(session.to_cache_payload())
    after_name = run_profile_turn(session, {SYS_USER_NICKNAME: ["Pat"]}, model)
    assert after_name.chunks[-1].interaction == "?[Next section//Continue]"
    after_continue = run_profile_turn(session, {"arbitrary": ["Continue"]}, model)
    assert after_continue.input_accepted
    assert after_continue.chunks[-1].interaction_id == "pace"
    assert calls == 1
    assert len(profile_answer_evidence(session)) == 1
    final = run_profile_turn(session, {"pace": ["Slow"]}, model)
    assert final.finished
    assert [item["variable"] for item in profile_answer_evidence(session)] == [
        "goal",
        "pace",
    ]
    assert session.engine_session["answers"] == {}


def test_named_binding_rejects_wrong_key_and_ignores_extraneous_values() -> None:
    session = _session("?[%{{role}}Teacher//teacher|Engineer//engineer]")
    calls = 0

    async def script(messages: list[ModelMessage], _info: AgentInfo) -> Stream:
        nonlocal calls
        calls += 1
        if _returns(messages, "finish"):
            yield "Thanks."
        elif _returns(messages):
            assert _returns(messages)[0].content == "Learner chose: teacher"
            yield "Done."
            yield _finish()
        else:
            yield "Your role?"
            yield {
                0: _question(
                    "role",
                    "role",
                    kind="single",
                    prompt="Your role?",
                    options=[
                        {"display": "Teacher", "value": "teacher"},
                        {"display": "Engineer", "value": "engineer"},
                    ],
                )
            }

    model = FunctionModel(stream_function=script)
    first = run_profile_turn(session, {}, model)
    assert first.chunks[-1].interaction.startswith("?[")
    original = copy.deepcopy(session.engine_session)
    rejected = run_profile_turn(session, {"unrelated": ["teacher"]}, model)
    assert not rejected.input_accepted
    assert rejected.chunks[-1].interaction_id == "role"
    assert rejected.chunks[-1].interaction == first.chunks[-1].interaction
    assert _content(rejected) == ""
    assert calls == 1
    assert session.engine_session == original
    assert session.variables == {}
    assert profile_answer_evidence(session) == []
    reloaded = run_profile_turn(session, {}, model)
    assert reloaded.chunks[-1].interaction == rejected.chunks[-1].interaction
    assert calls == 1
    accepted = run_profile_turn(
        session, {"role": ["Teacher"], "unrelated": ["Engineer"]}, model
    )
    assert accepted.input_accepted
    assert accepted.finished
    assert session.variables == {"role": "teacher"}
    assert "Engineer" not in profile_answer_evidence(session)[0]["answer"]


@pytest.mark.parametrize("kind", ["single_or_text", "multi_or_text"])
def test_mixed_answers_preserve_option_and_free_text(kind: str) -> None:
    separator = "|" if kind == "single_or_text" else "||"
    session = _session("?[%{{background}}Teacher//teacher" + separator + "...Other]")

    async def script(messages: list[ModelMessage], _info: AgentInfo) -> Stream:
        if _returns(messages, "finish"):
            yield "Thanks."
        elif _returns(messages):
            assert _returns(messages)[0].content == (
                "Learner chose: teacher; and wrote: I mentor adults"
            )
            yield "Done."
            yield _finish()
        else:
            yield {
                0: _question(
                    "background",
                    "background",
                    kind=kind,
                    options=[{"display": "Teacher", "value": "teacher"}],
                )
            }

    model = FunctionModel(stream_function=script)
    run_profile_turn(session, {}, model)
    result = run_profile_turn(
        session, {"background": ["Teacher", "I mentor adults"]}, model
    )
    assert result.input_accepted
    assert result.finished
    assert session.variables["background"] == "teacher; I mentor adults"
    assert "I mentor adults" in profile_answer_evidence(session)[0]["answer"]


def test_end_requires_native_continue_and_does_not_create_another_session() -> None:
    session = _session("Introduce this short questionnaire, then close it.")
    calls = 0

    async def script(messages: list[ModelMessage], _info: AgentInfo) -> Stream:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield "Introduction."
        elif _returns(messages, "finish"):
            yield "Thank you."
        else:
            yield "Completed."
            yield _finish()

    model = FunctionModel(stream_function=script)
    first = run_profile_turn(session, {}, model)
    assert first.reason == "end"
    assert not first.finished
    first_messages = copy.deepcopy(session.engine_session["messages"])
    second = run_profile_turn(session, {}, model)
    assert second.finished
    assert second.reason == "finished"
    assert session.engine_session["id"] == session.session_id
    assert session.engine_session["messages"][: len(first_messages)] == first_messages


def test_rejected_model_attempt_cannot_publish_text_or_pollute_native_history() -> None:
    session = _session("?[%{{goal}}...Goal?]")
    calls = 0

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> Stream:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield "REJECTED DRAFT."
            yield {
                0: _question(
                    "bad",
                    "goal",
                    kind="single",
                    options=[{"display": "Bad\nbutton"}],
                )
            }
        else:
            yield "Accepted preface."
            yield {0: _question("goal", "goal", prompt="Goal?")}

    result = run_profile_turn(session, {}, FunctionModel(stream_function=script))
    assert "REJECTED" not in _content(result)
    assert "Accepted preface." in _content(result)
    assert "REJECTED" not in json.dumps(session.engine_session["messages"])
    assert result.chunks[-1].interaction_id == "goal"


def test_unrenderable_cached_question_fails_without_running_or_mutating_state() -> None:
    session = _session("?[%{{role}}Teacher//teacher|Engineer//engineer]")
    calls = 0

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> Stream:
        nonlocal calls
        calls += 1
        yield {
            0: _question(
                "role",
                "role",
                kind="single",
                options=[
                    {"display": "Teacher", "value": "teacher"},
                    {"display": "Engineer", "value": "engineer"},
                ],
            )
        }

    model = FunctionModel(stream_function=script)
    run_profile_turn(session, {}, model)
    session.engine_session["pending"][0]["spec"]["options"][0]["display"] = (
        "Bad\nbutton"
    )
    original = copy.deepcopy(session.to_cache_payload())
    with pytest.raises(ProfileResearchError, match="cannot resume"):
        run_profile_turn(session, {"role": ["teacher"]}, model)
    assert calls == 1
    assert session.to_cache_payload() == original


def test_changed_static_option_is_retried_without_publishing_the_rejected_response() -> (
    None
):
    session = _session("?[%{{role}}Teacher//teacher|Engineer//engineer]")
    calls = 0

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> Stream:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield "REJECTED CHANGED OPTIONS."
            options = [
                {"display": "Teacher", "value": "parent"},
                {"display": "Engineer", "value": "engineer"},
            ]
        else:
            yield "Accepted question."
            options = [
                {"display": "Enseignant", "value": "teacher"},
                {"display": "Ingénieur", "value": "engineer"},
            ]
        yield {0: _question(f"role-{calls}", "role", kind="single", options=options)}

    result = run_profile_turn(session, {}, FunctionModel(stream_function=script))
    assert calls == 2
    assert "REJECTED" not in _content(result)
    assert "Accepted question." in _content(result)
    assert "parent" not in result.chunks[-1].interaction
    assert "Enseignant//teacher" in result.chunks[-1].interaction
    assert "REJECTED" not in json.dumps(session.engine_session["messages"])
    assert session.variables == {}


def test_natural_questionnaire_uses_native_controls_without_a_static_question_set() -> (
    None
):
    session = _session(
        "Ask whether the learner wants to practice writing or speaking, then finish."
    )
    question = "What would you like to practice?"

    async def script(messages: list[ModelMessage], _info: AgentInfo) -> Stream:
        if _returns(messages, "finish"):
            yield "Thanks."
        elif _returns(messages):
            yield "Done."
            yield _finish()
        else:
            yield question
            yield {
                0: DeltaToolCall(
                    name="interact",
                    tool_call_id="natural-goal",
                    json_args=json.dumps(
                        {
                            "type": "single",
                            "question": question,
                            "options": [
                                {"display": "Writing", "value": "writing"},
                                {"display": "Speaking", "value": "speaking"},
                            ],
                        }
                    ),
                )
            }

    model = FunctionModel(stream_function=script)
    first = run_profile_turn(session, {}, model)
    assert first.chunks[-1].interaction_id == "natural-goal"
    final = run_profile_turn(session, {question: ["writing"]}, model)
    assert final.finished
    assert session.variables == {question: "writing"}


@pytest.mark.parametrize("historical_prompt", [False, True])
def test_legacy_option_markup_keeps_native_values_and_saved_pending_protocol(
    historical_prompt: bool,
) -> None:
    document = "?[%{{role}}Primary//{{primary}}|Other//other]"
    session = _session(document)
    session.variables["primary"] = "teacher"
    initial_script = f"<script>\n{document}\n</script>"
    saved_script = initial_script

    async def script(messages: list[ModelMessage], _info: AgentInfo) -> Stream:
        initial = next(
            str(part.content)
            for message in messages
            if isinstance(message, ModelRequest)
            for part in message.parts
            if isinstance(part, UserPromptPart)
        )
        assert saved_script in initial
        assert '\n  "primary": "teacher"\n' in initial
        if _returns(messages, "finish"):
            yield "Thanks."
        elif _returns(messages):
            assert _returns(messages)[0].content == "Learner chose: teacher"
            yield "Done."
            yield _finish()
        else:
            yield {
                0: _question(
                    "role",
                    "role",
                    kind="single",
                    options=[
                        {"display": "Primary", "value": "teacher"},
                        {"display": "Other", "value": "other"},
                    ],
                )
            }

    model = FunctionModel(stream_function=script)
    first = run_profile_turn(session, {}, model)
    assert "Primary//teacher" in first.chunks[-1].interaction
    assert session.engine_session["pending"][0]["spec"]["variable"] == "role"
    if historical_prompt:
        # Model a pre-change session whose initial prompt was already expanded.
        saved_script = initial_script.replace("{{primary}}", "teacher")
        for message in session.engine_session["messages"]:
            for part in message["parts"]:
                if part["part_kind"] == "user-prompt":
                    part["content"] = part["content"].replace(
                        initial_script, saved_script
                    )
    session = _ProfileResearchSession.from_cache_payload(session.to_cache_payload())
    saved_messages = copy.deepcopy(session.engine_session["messages"])
    saved_pending = copy.deepcopy(session.engine_session["pending"])
    rerendered = run_profile_turn(session, {}, model)
    assert "Primary//teacher" in rerendered.chunks[-1].interaction
    assert session.engine_session["messages"] == saved_messages
    assert session.engine_session["pending"] == saved_pending
    session.variables["primary"] = "untrusted-host-value"
    result = run_profile_turn(session, {"role": ["teacher"]}, model)
    assert result.input_accepted
    assert result.finished
    assert session.variables["role"] == "teacher"
    assert session.variables["primary"] == "teacher"
    assert session.engine_session["messages"][: len(saved_messages)] == saved_messages


def test_rich_output_keeps_structured_elements_and_no_private_summary_is_requested() -> (
    None
):
    session = _session("Present an introduction and ask ?[%{{goal}}...Goal?]")

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> Stream:
        yield "Introduction.\n\n<div>Rich illustration</div>\n\nNext."
        yield {0: _question("goal", "goal", prompt="Goal?")}

    result = run_profile_turn(session, {}, FunctionModel(stream_function=script))
    assert "html" in {chunk.type for chunk in result.chunks}
    assert "Introduction." in _content(result)
    assert "Rich illustration" in _content(result)
    assert "Next." in _content(result)
    assert session.engine_session["script"]["script"] == session.document
    assert "profile_research_summary" not in json.dumps(
        session.engine_session["script"]
    )


def test_fatal_model_retries_leave_the_full_native_session_unmodified() -> None:
    session = _session("?[%{{role}}Teacher//teacher|Engineer//engineer]")
    original = copy.deepcopy(session.to_cache_payload())

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> Stream:
        yield "REJECTED CONTENT.\n\n```html\n<div>Rejected</div>\n```\n\nTail."
        yield {
            0: _question(
                "wrong",
                "role",
                kind="single",
                options=[{"display": "Extra", "value": "extra"}],
            )
        }

    with pytest.raises(ProfileResearchError, match="failed to execute"):
        run_profile_turn(session, {}, FunctionModel(stream_function=script))
    assert session.to_cache_payload() == original


def test_natural_questionnaire_waits_for_the_learner_to_continue() -> None:
    session = _session(
        "Welcome the learner and pause until they confirm readiness, then finish."
    )
    calls = 0

    async def script(messages: list[ModelMessage], _info: AgentInfo) -> Stream:
        nonlocal calls
        calls += 1
        if _returns(messages, "finish"):
            yield "Thanks."
        elif _returns(messages):
            assert _returns(messages)[0].content == "Learner chose: continue"
            yield "Ready."
            yield _finish()
        else:
            yield "Welcome. Confirm when you are ready."
            yield {
                0: _question(
                    "ready",
                    None,
                    kind="single",
                    prompt="",
                    options=[{"display": "Continue", "value": "continue"}],
                )
            }

    model = FunctionModel(stream_function=script)
    first = run_profile_turn(session, {}, model)
    assert first.reason == "interaction"
    assert not first.finished
    assert first.chunks[-1].interaction_id == "ready"
    assert first.chunks[-1].interaction == "?[Continue//continue]"
    assert calls == 1
    rerendered = run_profile_turn(session, {}, model)
    assert rerendered.chunks[-1].interaction_id == "ready"
    assert rerendered.chunks[-1].interaction == first.chunks[-1].interaction
    assert calls == 1
    last = run_profile_turn(session, {"arbitrary": ["continue"]}, model)
    assert last.input_accepted
    assert last.finished
    assert profile_answer_evidence(session) == []


def test_private_summary_receives_selected_machine_value_and_question_option_meanings() -> (
    None
):
    summary_messages: list[list[dict[str, str]]] = []

    class SummaryProvider:
        def complete(self, messages: list[dict[str, str]], **_kwargs: object) -> str:
            summary_messages.append(messages)
            return "从事工程工作。"

    async def script(messages: list[ModelMessage], _info: AgentInfo) -> Stream:
        if _returns(messages, "finish"):
            yield "谢谢。"
        elif _returns(messages):
            assert _returns(messages)[0].content == "Learner chose: role_1"
            yield "问卷完成。"
            yield _finish()
        else:
            yield {
                0: _question(
                    "role",
                    "role",
                    kind="single",
                    prompt="你的身份？",
                    options=[
                        {"display": "工程师", "value": "role_1"},
                        {"display": "教师", "value": "role_2"},
                    ],
                )
            }

    app = Flask("profile-option-meanings")
    app.config.update(LLM_MODEL_1_ID="gpt-test", DEFAULT_LLM_TEMPERATURE=0.3)
    model = FunctionModel(stream_function=script)
    runtime = ProfileResearchRuntime(
        app,
        store=_ProfileResearchSessionStore(app, cache=InMemoryCacheProvider()),
        model_factory=lambda *_args: model,
        provider_factory=lambda *_args: SummaryProvider(),
    )
    view = runtime.start_session(
        user_bid="learner",
        purpose=PROFILE_ONBOARDING_PURPOSE,
        document="?[%{{role}}工程师//role_1|教师//role_2]",
        config_revision=1,
        output_language="zh-CN",
    )
    first = list(
        runtime.stream_session(
            user_bid="learner",
            session_id=view["session_id"],
            user_input=None,
            expected_purpose=PROFILE_ONBOARDING_PURPOSE,
            expected_turn_index=0,
            request_id="render",
        )
    )
    assert any("工程师//role_1" in str(event["content"]) for event in first)
    final = list(
        runtime.stream_session(
            user_bid="learner",
            session_id=view["session_id"],
            user_input={"role": ["工程师"]},
            expected_purpose=PROFILE_ONBOARDING_PURPOSE,
            expected_turn_index=1,
            expected_interaction_id="role",
            request_id="answer",
        )
    )
    assert final[-1]["content"]["profile_draft"] == "从事工程工作。"
    evidence = json.loads(summary_messages[0][-1]["content"])["accepted_answers"]
    assert evidence == [
        {
            "prompt": "你的身份？",
            "variable": "role",
            "answer": "Learner chose: role_1",
            "question_context": {
                "is_learner_fact": False,
                "options": [
                    {"display": "工程师", "value": "role_1"},
                    {"display": "教师", "value": "role_2"},
                ],
            },
        }
    ]
