"""Verify bounded model context through the actual SQLite learning host."""

import json
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from flask import Flask
from flaskr.dao import db
from flaskr.dao.uow import unit_of_work
from flaskr.service.learn.agent import run_agent, session_store
from flaskr.service.memory import (
    MemoryUpdate,
    VariableMemoryUpdate,
    load_memory,
    stage_memory,
)
from flaskr.service.profile.models import Variable, VariableValue
from flaskr.service.user.repository import create_user_entity
from markdownflow.engine import Engine
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel

from tests.service.learn.agent.test_memory_integration import (
    _drive,
    _memory,
    _observer,
    _run,
)


def _seed_goal_and_pace(app: Flask, user: str, course: str, goal: str) -> None:
    with unit_of_work():
        create_user_entity(user_bid=user, identify=user, nickname="Learner")
        db.session.add_all(
            Variable(variable_bid=uuid4().hex, shifu_bid=course, key=key)
            for key in ("goal", "pace")
        )
        stage_memory(
            app,
            user,
            course,
            MemoryUpdate(
                variables=[
                    VariableMemoryUpdate("goal", goal),
                    VariableMemoryUpdate("pace", "slow"),
                ]
            ),
        )


def test_oversized_defined_answer_stays_stored_without_expanding_script(
    app: Flask,
) -> None:
    """A projection omission must never turn into a profile deletion or truncated answer."""
    with app.app_context():
        user, course = uuid4().hex, uuid4().hex
        answer = "My full original answer.\n" + "z" * 40000
        _seed_goal_and_pace(app, user, course, answer)
        seen = []

        async def model(
            messages: list[ModelMessage], _info: AgentInfo
        ) -> AsyncIterator[str]:
            prompt = next(
                p.content
                for m in messages
                if isinstance(m, ModelRequest)
                for p in m.parts
                if isinstance(p, UserPromptPart)
            )
            seen.append(prompt)
            yield "A useful example."

        engine = Engine(
            FunctionModel(stream_function=model), memory_context_limit=32768
        )
        lessons = [uuid4().hex, uuid4().hex]
        for lesson in lessons:
            list(
                run_agent.run_agent_lesson(
                    app,
                    engine=engine,
                    script="Adapt the lesson to the learner's goal and pace.",
                    user_bid=user,
                    shifu_bid=course,
                    outline_bid=lesson,
                    iter_turn=_drive,
                )
            )
            db.session.remove()
            stored = session_store.load_agent_session(app, user, lesson)
            assert stored.user_memory["goal"] == answer
            assert load_memory(app, user, course).variables["goal"] == answer
            assert (
                VariableValue.query.filter_by(
                    user_bid=user, shifu_bid=course, key="goal"
                )
                .one()
                .value
                == answer
            )
        assert len(seen) == 2
        for prompt in seen:
            values = _memory(prompt)
            assert len(json.dumps(values, ensure_ascii=False, indent=2)) <= 32768
            assert "goal" not in values
            assert values["pace"] == "slow"
            assert "Adapt the lesson to the learner's goal and pace." in prompt
            assert answer not in prompt
            assert "An absent key is unknown here" in prompt
        assert VariableValue.query.filter_by(user_bid=user).count() == 2


@pytest.mark.parametrize(
    "control",
    ["?[%{{goal}}...Your topic]", "?[{{goal}}...Your topic]"],
    ids=["legacy-percent", "legacy-identifier"],
)
def test_old_prompt_resumes_under_its_original_key_without_expanding_prose(
    app: Flask, control: str
) -> None:
    """A stored answer can change without modifying the script or the Course Prompt."""
    user, course, lesson = (uuid4().hex for _ in range(3))
    stem = "What would you like to study?"
    script = stem + "\n\n" + control + "\n\nExplain {{goal}} at a {{pace}} pace."
    brief = "Adapt examples to {{goal}} and {{pace}}."
    previous, answer = "Botany", "Geometry"
    requests = []

    async def model(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        requests.append(messages)
        if len(requests) == 1:
            yield stem
            # The model copied the visible question preceding the old control.
            yield {
                0: DeltaToolCall(
                    name="interact",
                    tool_call_id="topic",
                    json_args=json.dumps(
                        {"type": "text", "question": stem, "placeholder": "Your topic"}
                    ),
                )
            }
        else:
            yield "We can practice that in the next lesson."

    with app.app_context():
        _seed_goal_and_pace(app, user, course, previous)
        for submission in (None, {"input": [answer]}):
            list(
                run_agent.run_agent_lesson(
                    app,
                    engine=Engine(
                        FunctionModel(stream_function=model), memory_admission=True
                    ),
                    script=script,
                    teaching_brief=brief,
                    user_bid=user,
                    shifu_bid=course,
                    outline_bid=lesson,
                    user_input=submission,
                    iter_turn=_drive,
                )
            )
            db.session.remove()
            stored = session_store.load_agent_session(app, user, lesson)
            if submission is None:
                (pending,) = stored.pending
                assert pending.spec.question == "goal"
                assert pending.spec.placeholder == "Your topic"
                assert load_memory(app, user, course).variables["goal"] == previous
        assert not stored.pending
        assert stored.all_memory()["goal"] == answer
        assert len(requests) == 2
        prompt = next(
            part.content
            for message in requests[0]
            for part in message.parts
            if isinstance(part, UserPromptPart)
        )
        assert stored.script.script == script
        parsed_control = (
            '<control>{"question": "goal", "placeholder": "Your topic", '
            '"type": "text"}</control>'
        )
        expected_script = script.replace(control, parsed_control)
        assert f"<script>\n{expected_script}\n</script>" in prompt
        assert f"<constraints>\n{brief}\n</constraints>" in prompt
        assert previous not in prompt
        assert _memory(prompt)["pace"] == "slow"
        (returned_answer,) = [
            part.content
            for part in requests[1][-1].parts
            if isinstance(part, ToolReturnPart) and part.tool_name == "interact"
        ]
        assert answer in returned_answer
        assert previous not in returned_answer
        seen = []
        _run(app, _observer(seen), user, course, uuid4().hex)
        values = _memory(seen[0])
        assert values["goal"] == answer
        assert values["pace"] == "slow"
        assert stem not in values


@pytest.mark.parametrize("long_answer", [False, True], ids=["whole", "paged"])
def test_later_lesson_uses_the_saved_answer_without_a_body_marker(
    app: Flask,
    long_answer: bool,
) -> None:
    user, course, first_lesson = (uuid4().hex for _ in range(3))
    question = "What would you like to learn?"
    interaction = f"?[{{{{ {question} }}}}...Share your goal]"
    answer = ('é☕\n"\\abc' * 3500) if long_answer else "Geometry"

    async def model(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        if any(
            isinstance(part, ToolReturnPart)
            for message in messages
            if isinstance(message, ModelRequest)
            for part in message.parts
        ):
            yield "We will use this in the next lesson."
            return
        yield question
        yield {
            0: DeltaToolCall(
                name="interact",
                tool_call_id="goal",
                json_args=json.dumps(
                    {
                        "type": "text",
                        "question": question,
                        "placeholder": "Share your goal",
                    }
                ),
            )
        }

    with app.app_context():
        with unit_of_work():
            create_user_entity(user_bid=user, identify=user, nickname="Learner")
        for submitted in (None, answer):
            list(
                run_agent.run_agent_lesson(
                    app,
                    engine=Engine(FunctionModel(stream_function=model)),
                    script=interaction,
                    user_bid=user,
                    shifu_bid=course,
                    outline_bid=first_lesson,
                    user_input=submitted,
                    iter_turn=_drive,
                )
            )
        db.session.remove()
        assert [
            (row.key, row.value)
            for row in VariableValue.query.filter_by(
                user_bid=user, shifu_bid=course
            ).all()
        ] == [(question, answer)]
        with unit_of_work():
            db.session.add_all(
                VariableValue(
                    variable_value_bid=uuid4().hex,
                    user_bid=user,
                    shifu_bid=course,
                    key=f"Other question {index}?",
                    value="Another answer",
                )
                for index in range(101)
            )
        ordinary_memory = load_memory(
            app, user, course, include_course_variables=True
        ).variables
        assert question not in ordinary_memory
        # Old markers in prose cannot opt an answer into the model's context.
        assert (
            load_memory(
                app,
                user,
                course,
                include_course_variables=True,
                reference_text=f"{{{{ {question} }}}}",
            ).variables
            == ordinary_memory
        )
        # Keep the exact-match reader covered for undeclared, older rows.
        assert (
            load_memory(
                app,
                user,
                course,
                include_course_variables=True,
                reference_text=interaction,
            ).variables[question]
            == answer
        )
        # Saving an authored interaction normally creates its definition.
        # The next lesson only needs to describe which earlier answer to use.
        with unit_of_work():
            db.session.add(
                Variable(variable_bid=uuid4().hex, shifu_bid=course, key=question)
            )

        seen: list[str] = []
        pieces: list[str] = []

        async def read_answer(
            messages: list[ModelMessage], _info: AgentInfo
        ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
            returns = [
                part.content
                for part in messages[-1].parts
                if isinstance(part, ToolReturnPart)
            ]
            if not returns:
                seen.append(messages[-1].parts[0].content)
                args = {"key": question}
            else:
                wire = returns[0]
                assert len(wire.encode("utf-8")) <= 8192
                result = json.loads(wire)
                if result["status"] == "too_large":
                    args = {"key": question, "value_offset": 0}
                else:
                    assert result["status"] == "value_page"
                    pieces.append(result["value"])
                    offset = result["next_value_offset"]
                    if offset is None:
                        yield "Now we can use your earlier answer."
                        return
                    args = {"key": question, "value_offset": offset}
            yield {
                0: DeltaToolCall(
                    name="recall",
                    tool_call_id=f"read-{len(messages)}",
                    json_args=json.dumps(args),
                )
            }

        engine = (
            Engine(
                FunctionModel(stream_function=read_answer),
                memory_recall=True,
                memory_context_limit=32768,
            )
            if long_answer
            else _observer(seen)
        )
        list(
            run_agent.run_agent_lesson(
                app,
                engine=engine,
                script="Choose a practice problem for the topic the learner wanted to study.",
                user_bid=user,
                shifu_bid=course,
                outline_bid=uuid4().hex,
                iter_turn=_drive,
            )
        )
        assert (
            "Choose a practice problem for the topic the learner wanted to study."
            in seen[0]
        )
        if long_answer:
            assert question not in _memory(seen[0])
            assert len(pieces) > 1
            assert "".join(pieces) == answer
        else:
            assert _memory(seen[0])[question] == answer
