"""Keep authored text inputs usable under the question-only tool contract."""

import json
from collections.abc import AsyncIterator

import pytest
from markdownflow.engine import (
    ContentDelta,
    Engine,
    InteractionRequest,
    InteractionResponseTurn,
    MemoryUpdated,
    Session,
)
from pydantic_ai.messages import ModelMessage, RetryPromptPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel


@pytest.mark.anyio
@pytest.mark.parametrize("multi", [False, True])
@pytest.mark.parametrize(
    ("source", "restores_input"),
    [
        ("bound", True),
        ("unbound", True),
        ("bound-with-competing-choice", True),
        ("competing-choice", False),
        ("competing-hints", False),
    ],
)
async def test_matching_choices_restore_only_an_unambiguous_missing_input(
    multi: bool, source: str, restores_input: bool
) -> None:
    question = "Which route should we take?"
    kind = "multi" if multi else "single"
    separator = " || " if multi else " | "
    written_choices = f"North//north{separator}South//south"
    options = [
        {"display": "Nord", "value": "north"},
        {"display": "Sud", "value": "south"},
    ]
    binding = f"{{{{{question}}}}} " if source.startswith("bound") else ""
    script = f"?[{binding}{written_choices}{separator}...Describe another route]"
    if source.endswith("competing-choice"):
        script += f"\n?[{written_choices}]"
    if source == "competing-hints":
        script += f"\n?[{written_choices}{separator}...Write a custom route]"

    async def model(
        _messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        yield question
        yield _input("routes", question, "", type=kind, options=options)

    engine = Engine(FunctionModel(stream_function=model))
    session = await engine.new_session(script)
    events = [event async for event in engine.run_turn(session)]
    (interaction,) = [e for e in events if isinstance(e, InteractionRequest)]
    assert interaction.spec.type == (f"{kind}_or_text" if restores_input else kind)
    assert interaction.spec.placeholder == (
        "Describe another route" if restores_input else ""
    )
    assert [option.model_dump() for option in interaction.spec.options] == options


@pytest.mark.anyio
@pytest.mark.parametrize("mixed", [False, True], ids=["text-only", "mixed"])
@pytest.mark.parametrize("bound", [False, True], ids=["unbound", "bound"])
async def test_duplicate_hint_cannot_bypass_the_answer_question(
    mixed: bool, bound: bool
) -> None:
    generated_question = "Quel projet souhaitez-vous réaliser ?"
    question = "project_path" if bound else generated_question
    hint = "Describe your project"
    localized_hint = "Décrivez votre projet"
    choices = (
        [
            {"display": "Nouveau", "value": "new"},
            {"display": "Existant", "value": "old"},
        ]
        if mixed
        else []
    )
    attempts = 0

    async def model(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal attempts
        if any(isinstance(part, ToolReturnPart) for part in messages[-1].parts):
            yield "Continue teaching."
            return
        attempts += 1
        if attempts == 1:
            wording = generated_question if bound else ""
        else:
            assert attempts == 2
            retry_detail = question if bound else "complete question"
            assert any(
                isinstance(part, RetryPromptPart)
                and part.tool_name == "interact"
                and retry_detail in str(part.content)
                for part in messages[-1].parts
            )
            wording = question
        if wording:
            yield wording
        yield {
            0: DeltaToolCall(
                name="interact",
                tool_call_id=f"attempt-{attempts}",
                json_args=json.dumps(
                    {
                        "type": "single",
                        "question": wording,
                        "options": [
                            *choices,
                            {"display": localized_hint, "value": hint},
                        ],
                    }
                ),
            )
        }

    engine = Engine(
        FunctionModel(stream_function=model),
        output_language="fr-FR",
        buffer_model_responses=True,
    )
    authored_choices = "New//new | Existing//old | " if mixed else ""
    binding = f"{{{{{question}}}}} " if bound else ""
    session = await engine.new_session(f"?[{binding}{authored_choices}...{hint}]")
    events = [event async for event in engine.run_turn(session)]
    (interaction,) = [e for e in events if isinstance(e, InteractionRequest)]
    # The only matching authored binding is adopted; a blank unbound question is retried.
    assert interaction.id == ("attempt-1" if bound else "attempt-2")
    assert interaction.spec.question == question
    assert interaction.spec.type == ("single_or_text" if mixed else "text")
    assert interaction.spec.placeholder == localized_hint
    assert [option.model_dump() for option in interaction.spec.options] == choices

    answer = "Mon projet de lecture."
    events = [
        e async for e in engine.run_turn(session, InteractionResponseTurn(text=answer))
    ]
    assert [(e.key, e.value) for e in events if isinstance(e, MemoryUpdated)] == [
        (question, answer)
    ]
    assert session.all_memory() == {question: answer}


@pytest.mark.anyio
async def test_authored_question_keeps_exact_wording_when_hint_changes() -> None:
    question = "learning_goal"
    hint = "Answer"
    rewritten_question = "What would you like to learn?"
    attempt = 0

    async def model(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal attempt
        if any(isinstance(part, ToolReturnPart) for part in messages[-1].parts):
            yield "Continue teaching."
            return
        attempt += 1
        if attempt == 1:
            wording, placeholder = rewritten_question, "Share a topic"
        else:
            assert attempt == 2
            assert any(
                isinstance(part, RetryPromptPart)
                and part.tool_name == "interact"
                and question in str(part.content)
                for part in messages[-1].parts
            )
            wording, placeholder = question, hint
        yield wording
        yield _input(f"attempt-{attempt}", wording, placeholder)

    engine = Engine(FunctionModel(stream_function=model), buffer_model_responses=True)
    session = await engine.new_session(f"?[{{{{{question}}}}}...{hint}]")
    events = [event async for event in engine.run_turn(session)]
    (interaction,) = [e for e in events if isinstance(e, InteractionRequest)]
    assert interaction.id == "attempt-2"
    assert "".join(e.text for e in events if isinstance(e, ContentDelta)) == question
    await _answer(engine, session, "Algebra", question)
    assert session.all_memory() == {question: "Algebra"}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "unbound_wording",
    ["Which topic already makes sense?", "What do you already understand?"],
)
async def test_shared_hint_keeps_identifiable_bound_and_valid_unbound_questions(
    unbound_wording: str,
) -> None:
    binding = "learning_goal"
    bound_prose = "What would you like to learn?"
    unbound_prose = "Which topic already makes sense?"
    hint = "Answer"
    calls = 0

    async def model(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal calls
        calls += 1
        if calls == 3:
            yield "Continue teaching."
            return
        assert not any(isinstance(part, RetryPromptPart) for part in messages[-1].parts)
        # The bound control's own prose line identifies its binding without a retry.
        question = bound_prose if calls == 1 else unbound_wording
        yield question
        yield _input(f"question-{calls}", question, hint)

    script = (
        f"{bound_prose}\n?[{{{{{binding}}}}}...{hint}]\n{unbound_prose}\n?[...{hint}]"
    )
    engine = Engine(FunctionModel(stream_function=model), buffer_model_responses=True)
    session = await engine.new_session(script)
    first = [event async for event in engine.run_turn(session)]
    (authored,) = [event for event in first if isinstance(event, InteractionRequest)]
    assert authored.spec.question == binding
    second = await _answer(engine, session, "Algebra", binding)
    (unbound,) = [event for event in second if isinstance(event, InteractionRequest)]
    assert unbound.spec.question == unbound_wording
    await _answer(engine, session, "Number lines", unbound_wording)


@pytest.mark.anyio
async def test_generated_follow_up_can_reuse_authored_input_shape() -> None:
    question = "learning_goal"
    generated = "Which example should we start with?"
    hint = "Answer"
    attempt = 0

    async def model(
        messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal attempt
        attempt += 1
        if attempt == 4:
            yield "Continue teaching."
            return
        if attempt == 1:
            tool = next(tool for tool in info.function_tools if tool.name == "interact")
            schema = tool.parameters_json_schema
            assert schema["properties"]["generated_control"]["type"] == "boolean"
            assert "generated_control" not in schema["required"]
            # The opt-out cannot reuse an authored memory key, regardless of its hint.
            yield question
            yield _input("invalid", question, "Something else", generated_control=True)
        elif attempt == 2:
            assert any(
                isinstance(part, RetryPromptPart)
                and part.tool_name == "interact"
                and "generated_control" in str(part.content)
                for part in messages[-1].parts
            )
            yield question
            yield _input("authored", question, hint)
        else:
            yield generated
            yield _input("generated", generated, hint, generated_control=True)

    engine = Engine(FunctionModel(stream_function=model), buffer_model_responses=True)
    session = await engine.new_session(f"?[{{{{{question}}}}}...{hint}]")
    initial = [event async for event in engine.run_turn(session)]
    (authored,) = [e for e in initial if isinstance(e, InteractionRequest)]
    assert authored.id == "authored"
    events = await _answer(engine, session, "Algebra", question)
    (follow_up,) = [e for e in events if isinstance(e, InteractionRequest)]
    assert follow_up.id == "generated"
    assert follow_up.spec.question == generated
    assert follow_up.spec.placeholder == hint
    assert follow_up.spec.generated_control
    session = Session.loads(session.dumps())
    assert session.pending[0].spec.generated_control
    await _answer(engine, session, "A number line", generated)
    assert session.all_memory() == {question: "Algebra", generated: "A number line"}


@pytest.mark.anyio
async def test_generated_choice_keeps_its_literal_authored_lookalike() -> None:
    question = "Which string includes the backslash?"
    option = r"A\|B"

    async def model(
        _messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        yield question
        yield _input(
            "generated",
            question,
            "",
            type="single",
            options=[{"display": option}],
            generated_control=True,
        )

    engine = Engine(FunctionModel(stream_function=model))
    session = await engine.new_session(r"?[{{Choose a symbol}} A\|B]")
    events = [event async for event in engine.run_turn(session)]
    (follow_up,) = [e for e in events if isinstance(e, InteractionRequest)]
    assert follow_up.spec.options[0].stored == option
    assert follow_up.spec.options[0].display == option


def _input(
    call_id: str, question: str, hint: str, **fields: object
) -> dict[int, DeltaToolCall]:
    return {
        0: DeltaToolCall(
            name="interact",
            tool_call_id=call_id,
            json_args=json.dumps(
                {"type": "text", "question": question, "placeholder": hint, **fields}
            ),
        )
    }


async def _answer(
    engine: Engine, session: Session, answer: str, key: str
) -> list[object]:
    events = [
        e async for e in engine.run_turn(session, InteractionResponseTurn(text=answer))
    ]
    assert [(e.key, e.value) for e in events if isinstance(e, MemoryUpdated)] == [
        (key, answer)
    ]
    return events


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("text_input", "sent_hint"),
    [("...Another route", None), ("...", None), ("...Another route", "Otra ruta")],
    ids=["hint", "empty", "localized_hint"],
)
async def test_reworded_mixed_question_is_not_adopted_as_a_choice_only_binding(
    text_input: str, sent_hint: str | None
) -> None:
    """A mixed control that lost its text input competes with a choice-only twin."""
    options = [
        {"display": "North", "value": "north"},
        {"display": "South", "value": "south"},
    ]
    attempts = 0

    async def model(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal attempts
        if any(isinstance(part, ToolReturnPart) for part in messages[-1].parts):
            yield "Continue teaching."
            return
        attempts += 1
        if attempts == 2:
            assert any(
                isinstance(part, RetryPromptPart)
                and part.tool_name == "interact"
                and "preferred_route" in str(part.content)
                for part in messages[-1].parts
            )
        wording = "Which way do you prefer?" if attempts == 1 else "preferred_route"
        # Without an authored hint there is no text to restore, so the retry sends the
        # mixed control itself.
        kind = "single_or_text" if attempts == 2 and text_input == "..." else "single"
        args: dict[str, object] = {
            "type": kind,
            "question": wording,
            "options": options,
        }
        if attempts == 1 and sent_hint is not None:
            # A translated hint must not hide the mixed control from the ambiguity check.
            args["placeholder"] = sent_hint
        yield wording
        yield {
            0: DeltaToolCall(
                name="interact",
                tool_call_id=f"attempt-{attempts}",
                json_args=json.dumps(args),
            )
        }

    engine = Engine(FunctionModel(stream_function=model), buffer_model_responses=True)
    session = await engine.new_session(
        f"?[%{{{{preferred_route}}}} North//north | South//south | {text_input}]\n"
        "?[%{{backup_route}} North//north | South//south]"
    )
    events = [event async for event in engine.run_turn(session)]
    (interaction,) = [e for e in events if isinstance(e, InteractionRequest)]
    assert interaction.id == "attempt-2"
    assert interaction.spec.question == "preferred_route"
    assert interaction.spec.type == "single_or_text"
    events = [
        e
        async for e in engine.run_turn(
            session, InteractionResponseTurn(id="attempt-2", values=["north"])
        )
    ]
    assert session.all_memory() == {"preferred_route": "north"}
