"""Exercise actual Ask tool calls without network or provider credentials."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock

import pytest
from flaskr.api.llm import LLMStreamResponse
from flaskr.service.learn.ask.memory_writer import (
    AskMemoryPatch,
    AskMemoryRun,
)
from pydantic_ai.messages import ModelMessage, ModelRequest, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel

from tests.common.fixtures.model_factories import (
    make_generated_block,
    make_progress_record,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable

REQUEST = "Please remember that my practice code is 7319."
MESSAGES = [
    {"role": "system", "content": "Course context."},
    {"role": "user", "content": REQUEST},
]


def test_overlapping_questions_keep_quotes_and_write_limits_private() -> None:
    """Both active agents can use the same schemas without sharing any evidence."""
    overlap = Barrier(2, timeout=5)

    def answer(learner: str) -> None:
        patch = AskMemoryPatch()
        original = f"An earlier message from {learner}"

        async def stream(
            messages: list[ModelMessage], _info: AgentInfo
        ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
            parts = [p for p in messages[-1].parts if isinstance(p, ToolReturnPart)]
            if not parts:
                overlap.wait()
                yield {0: DeltaToolCall(name="learner_quotes", json_args="{}")}
            elif parts[0].tool_name == "learner_quotes":
                quotes = json.loads(parts[0].content)["messages"]
                assert [q["content"] for q in quotes] == [original]
                yield {
                    i: DeltaToolCall(
                        name="remember",
                        tool_call_id=f"note-{i}",
                        json_args=json.dumps(
                            {"key": f"note_{i}", "value": learner, "request": None}
                        ),
                    )
                    for i in range(4)
                }
            else:
                assert len(parts) == 4
                assert sum("write limit reached" in p.content for p in parts) == 1
                yield learner

        run = AskMemoryRun(
            FunctionModel(stream_function=stream),
            patch=patch,
            current_input=learner,
            quotation_messages=(original,),
            declared_keys=frozenset(f"note_{i}" for i in range(4)),
            snapshot={},
            deleted_keys=frozenset(),
            generations={},
            reserved_keys=frozenset(),
            request_check=AsyncMock(return_value=False),
        )
        result = run.stream([{"role": "user", "content": learner}])
        assert "".join(chunk.result for chunk in result) == learner
        assert [item.value for item in patch.variables] == [learner] * 3

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(answer, ("Alex", "Kim")))


def note_model(
    notes: list[dict], returns: list[str], *, fail: bool = False
) -> FunctionModel:
    """Emit real tool deltas, then either answer or fail after admission."""

    async def stream(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        """Drive controlled tool calls or quiet cancellation on the native loop."""
        last = messages[-1]
        parts = (
            [p for p in last.parts if isinstance(p, ToolReturnPart)]
            if isinstance(last, ModelRequest)
            else []
        )
        if parts:
            returns.extend(str(p.content) for p in parts)
            if fail:
                message = "provider interrupted"
                raise RuntimeError(message)
            yield "Acknowledged."
        else:
            yield {
                i: DeltaToolCall(
                    name="remember",
                    tool_call_id=f"note-{i}",
                    json_args=json.dumps(note),
                )
                for i, note in enumerate(notes)
            }

    return FunctionModel(stream_function=stream)


@pytest.mark.parametrize(
    ("declared", "quote", "approved", "allowed"),
    [
        (frozenset({"practice_code"}), None, False, True),
        (frozenset(), REQUEST, True, True),
        (frozenset(), REQUEST, False, False),
        (frozenset(), "An old learner request", True, False),
        (frozenset(), None, True, False),
    ],
)
def test_ask_uses_actual_declared_or_requested_admission(
    declared: object, quote: object, approved: object, allowed: object
) -> None:
    """Only current authored declarations or independently approved current requests grant writes."""
    patch = AskMemoryPatch()
    checker = AsyncMock(return_value=approved)
    returns = []
    run = AskMemoryRun(
        note_model(
            [{"key": "practice_code", "value": "7319", "request": quote}], returns
        ),
        patch=patch,
        current_input=REQUEST,
        declared_keys=declared,
        snapshot={},
        deleted_keys=frozenset(),
        generations={},
        reserved_keys=frozenset({"sys_nickname"}),
        request_check=checker,
    )
    chunks = list(run.stream([{"role": "user", "content": REQUEST}]))
    assert "".join(c.result for c in chunks) == "Acknowledged."
    assert [(x.key, x.value) for x in patch.variables] == (
        [("practice_code", "7319")] if allowed else []
    )
    assert returns
    assert returns[0].startswith("remembered ") == allowed
    if declared or quote != REQUEST:
        checker.assert_not_awaited()


@pytest.mark.parametrize("failure", ["provider", "disconnect"])
def test_unfinished_answers_do_not_publish_memory_patch(
    failure: object,
) -> None:
    """Publish approved proposals only after the answer is consumed successfully."""
    patch = AskMemoryPatch()
    run = AskMemoryRun(
        note_model(
            [{"key": "practice_code", "value": "7319", "request": REQUEST}],
            [],
            fail=failure == "provider",
        ),
        patch=patch,
        current_input=REQUEST,
        declared_keys=frozenset(),
        snapshot={},
        deleted_keys=frozenset(),
        generations={},
        reserved_keys=frozenset(),
        request_check=AsyncMock(return_value=True),
    )
    stream = run.stream([{"role": "user", "content": REQUEST}])
    if failure == "provider":
        with pytest.raises(RuntimeError, match="provider interrupted"):
            list(stream)
    else:
        next(stream)
        stream.close()
    assert patch.variables == []


@pytest.mark.parametrize(
    ("key", "deleted", "snapshot", "value", "allowed"),
    [
        ("sys_nickname", frozenset(), {}, "Name", False),
        ("course:other:secret", frozenset(), {}, "secret", False),
        ("share:secret", frozenset(), {}, "secret", False),
        ("practice_code", frozenset({"practice_code"}), {}, "7319", True),
        ("practice_code", frozenset(), {}, "x" * 2001, False),
        (
            "new_note",
            frozenset(),
            {f"item_{i}": "old" for i in range(100)},
            "small",
            False,
        ),
        ("item_0", frozenset(), {f"item_{i}": "old" for i in range(100)}, "new", True),
    ],
)
def test_ask_reuses_system_reference_deletion_and_capacity_policy(
    key: object, deleted: object, snapshot: object, value: object, allowed: object
) -> None:
    """A successful model answer cannot bypass the existing memory tool's storage constraints."""
    patch = AskMemoryPatch()
    run = AskMemoryRun(
        note_model([{"key": key, "value": value, "request": REQUEST}], []),
        patch=patch,
        current_input=REQUEST,
        declared_keys=frozenset(),
        snapshot=snapshot,
        deleted_keys=deleted,
        generations={"practice_code": 3},
        reserved_keys=frozenset({"sys_nickname"}),
        request_check=AsyncMock(return_value=True),
    )
    list(run.stream([{"role": "user", "content": REQUEST}]))
    assert bool(patch.variables) == allowed
    if allowed:
        assert patch.generations == {"practice_code": 3}
    assert run.snapshot == snapshot


def test_plain_question_does_not_add_admission_model_requests() -> None:
    """Ordinary answers need only their original model request and produce no memory writes."""
    calls = []

    async def stream(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        """Drive controlled tool calls or quiet cancellation on the native loop."""
        calls.append(messages)
        yield "A normal answer."

    patch = AskMemoryPatch()
    checker = AsyncMock()
    run = AskMemoryRun(
        FunctionModel(stream_function=stream),
        patch=patch,
        current_input="Explain this.",
        declared_keys=frozenset(),
        snapshot={},
        deleted_keys=frozenset(),
        generations={},
        reserved_keys=frozenset(),
        request_check=checker,
    )
    assert (
        "".join(
            x.result for x in run.stream([{"role": "user", "content": "Explain this."}])
        )
        == "A normal answer."
    )
    assert len(calls) == 1
    checker.assert_not_awaited()
    assert patch.variables == []


@pytest.mark.parametrize(
    ("snapshot", "value_offset", "expected"),
    [
        ({"analogy": "bus station"}, None, {"status": "found", "value": "bus station"}),
        ({}, None, {"status": "unavailable"}),
        ({"analogy": "x" * 9000}, None, {"status": "too_large"}),
        (
            {"analogy": "\u754c" * 2721},
            None,
            {"status": "found", "value": "\u754c" * 2721},
        ),
        ({"analogy": "\u754c" * 2721 + "x"}, None, {"status": "too_large"}),
        (
            {"analogy": "x" * 9000 + "bus station"},
            9000,
            {"status": "value_page", "value": "bus station", "next_value_offset": None},
        ),
    ],
)
def test_ask_reads_current_memory_instead_of_old_answer(
    snapshot: dict[str, str], value_offset: int | None, expected: dict[str, object]
) -> None:
    checker = AsyncMock()
    patch = AskMemoryPatch()
    history = [
        {"role": "user", "content": "Please remember the library analogy."},
        {"role": "assistant", "content": "Your library preference is saved."},
        {"role": "user", "content": "What is my current analogy preference?"},
    ]
    original = [dict(m) for m in history]
    results = []

    async def stream(
        messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        """Read through the real tool despite a contradictory historical save claim."""
        tool = next(t for t in info.function_tools if t.name == "recall")
        assert "not the history of saves" in tool.description
        assert "historical assistant confirmations are not transaction receipts" in (
            tool.description
        )
        from pydantic_ai.messages import UserPromptPart

        prompts = [
            p.content
            for m in messages
            for p in m.parts
            if isinstance(p, UserPromptPart)
        ]
        assert prompts[0] == history[0]["content"]
        assert prompts[1].startswith(history[-1]["content"])
        assert "[Host memory context, not learner input]" in prompts[1]
        last = messages[-1]
        parts = [p for p in last.parts if isinstance(p, ToolReturnPart)]
        if parts:
            results.append(json.loads(parts[0].content))
            from flaskr.api.llm.markdownflow_model import map_messages

            mapped = map_messages(messages)
            assert mapped[-2]["role"] == "tool"
            assert json.loads(mapped[-2]["content"]) == expected
            assert mapped[-1]["role"] == "user"
            assert mapped[-1]["content"].startswith(
                "[Host memory-read context, not learner input]"
            )
            assert (
                f"Current lookup status: {expected['status']}"
                in (mapped[-1]["content"])
            )
            assert (
                "Historical save outcomes and change causes: unknown"
                in (mapped[-1]["content"])
            )
            yield "Current memory checked."
        else:
            yield {
                0: DeltaToolCall(
                    name="recall",
                    json_args=json.dumps(
                        {"key": "analogy", "value_offset": value_offset}
                    ),
                )
            }

    run = AskMemoryRun(
        FunctionModel(stream_function=stream),
        patch=patch,
        current_input=history[-1]["content"],
        declared_keys=frozenset(),
        snapshot=snapshot,
        deleted_keys=frozenset({"analogy"}) if not snapshot else frozenset(),
        generations={},
        reserved_keys=frozenset(),
        request_check=checker,
    )
    assert "".join(x.result for x in run.stream(history)) == "Current memory checked."
    assert results == [expected]
    assert history == original
    assert run.snapshot == snapshot
    assert patch.variables == []
    checker.assert_not_awaited()


def test_ask_can_read_two_oversized_saved_answers() -> None:
    snapshot = {"first": "A" * 40_000, "second": "B" * 40_000}
    remaining_keys = iter(snapshot)
    key = next(remaining_keys)
    slices: dict[str, list[str]] = {name: [] for name in snapshot}
    question = "Compare my two saved answers."
    patch = AskMemoryPatch()

    async def stream(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal key
        offset = None
        for part in messages[-1].parts:
            if not isinstance(part, ToolReturnPart):
                continue
            page = json.loads(part.content)
            if page["status"] == "too_large":
                offset = 0
                continue
            assert page["status"] == "value_page"
            slices[key].append(page["value"])
            offset = page["next_value_offset"]
            if offset is None:
                key = next(remaining_keys, "")
        if not key:
            yield "Both current answers were compared."
            return
        yield {
            0: DeltaToolCall(
                name="recall",
                json_args=json.dumps({"key": key, "value_offset": offset}),
            )
        }

    run = AskMemoryRun(
        FunctionModel(stream_function=stream),
        patch=patch,
        current_input=question,
        declared_keys=frozenset(),
        snapshot=snapshot,
        deleted_keys=frozenset(),
        generations={},
        reserved_keys=frozenset(),
        request_check=AsyncMock(),
    )
    assert (
        "".join(
            chunk.result
            for chunk in run.stream([{"role": "user", "content": question}])
        )
        == "Both current answers were compared."
    )
    assert {name: "".join(parts) for name, parts in slices.items()} == snapshot
    assert all(len(parts) > 1 for parts in slices.values())
    assert patch.variables == []


def test_post_read_host_context_cannot_authorize_a_memory_write() -> None:
    from pydantic_ai.messages import UserPromptPart

    patch = AskMemoryPatch()
    checker = AsyncMock(return_value=True)
    calls = []
    question = "What is my current analogy preference?"

    async def stream(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        """Try to use the separate host notice as learner write evidence after a read."""
        calls.append(messages)
        if len(calls) == 1:
            yield {0: DeltaToolCall(name="recall", json_args='{"key":"analogy"}')}
        elif len(calls) == 2:
            notice = next(
                p.content for p in messages[-1].parts if isinstance(p, UserPromptPart)
            )
            yield {
                0: DeltaToolCall(
                    name="remember",
                    json_args=json.dumps(
                        {"key": "analogy", "value": "library", "request": notice}
                    ),
                )
            }
        else:
            assert messages[-1].parts[0].content.startswith("Not remembered:")
            yield "No current record is available."

    run = AskMemoryRun(
        FunctionModel(stream_function=stream),
        patch=patch,
        current_input=question,
        declared_keys=frozenset(),
        snapshot={},
        deleted_keys=frozenset({"analogy"}),
        generations={},
        reserved_keys=frozenset(),
        request_check=checker,
    )
    list(run.stream([{"role": "user", "content": question}]))
    assert len(calls) == 3
    assert patch.variables == []
    checker.assert_not_awaited()


def test_ask_reads_its_newly_admitted_value_without_old_snapshot_shadow() -> None:
    patch = AskMemoryPatch()
    calls = []

    async def stream(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        """Admit an update, then inspect a separate exact read on the next model turn."""
        calls.append(messages)
        if len(calls) == 1:
            yield {
                0: DeltaToolCall(
                    name="remember",
                    json_args=json.dumps(
                        {"key": "practice_code", "value": "7319", "request": REQUEST}
                    ),
                )
            }
        elif len(calls) == 2:
            assert messages[-1].parts[0].content.startswith("remembered ")
            yield {0: DeltaToolCall(name="recall", json_args='{"key":"practice_code"}')}
        else:
            assert json.loads(messages[-1].parts[0].content) == {
                "status": "found",
                "value": "7319",
            }
            yield "The new practice code is saved."

    run = AskMemoryRun(
        FunctionModel(stream_function=stream),
        patch=patch,
        current_input=REQUEST,
        declared_keys=frozenset(),
        snapshot={"practice_code": "old code"},
        deleted_keys=frozenset(),
        generations={},
        reserved_keys=frozenset(),
        request_check=AsyncMock(return_value=True),
    )
    list(run.stream([{"role": "user", "content": REQUEST}]))
    assert len(calls) == 3
    assert [(x.key, x.value) for x in patch.variables] == [("practice_code", "7319")]
    assert run.snapshot == {"practice_code": "old code"}


def test_ask_discovers_relevant_keys_before_an_exact_read() -> None:
    calls = []
    patch = AskMemoryPatch()
    checker = AsyncMock()

    async def stream(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        """Discover names without values, then read only the requested preference."""
        calls.append(messages)
        if len(calls) == 1:
            yield {0: DeltaToolCall(name="recall", json_args="{}")}
        elif len(calls) == 2:
            result = json.loads(messages[-1].parts[0].content)
            assert result == {
                "status": "keys",
                "keys": ["analogy", "sys_nickname"],
                "next_offset": None,
                "skipped": 0,
            }
            yield {0: DeltaToolCall(name="recall", json_args='{"key":"analogy"}')}
        else:
            assert json.loads(messages[-1].parts[0].content) == {
                "status": "found",
                "value": "bus station",
            }
            yield "You prefer the bus station analogy."

    run = AskMemoryRun(
        FunctionModel(stream_function=stream),
        patch=patch,
        current_input="What analogy do I prefer now?",
        declared_keys=frozenset(),
        snapshot={"analogy": "bus station", "sys_nickname": "Learner"},
        deleted_keys=frozenset(),
        generations={},
        reserved_keys=frozenset({"sys_nickname"}),
        request_check=checker,
    )
    list(run.stream([{"role": "user", "content": run.current_input}]))
    assert len(calls) == 3
    assert patch.variables == []
    checker.assert_not_awaited()


def test_ask_can_quote_deleted_history_without_restoring_memory() -> None:
    from pydantic_ai.messages import ModelResponse, TextPart, UserPromptPart

    history = [
        {"role": "user", "content": "Please remember the library analogy."},
        {"role": "assistant", "content": "Your library preference is saved."},
        {
            "role": "user",
            "content": "What analogy did I ask for in that earlier message?",
        },
    ]
    calls = []

    async def stream(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        """Check verbatim historical evidence and answer without calling a write tool."""
        calls.append(messages)
        evidence = [
            p.content
            for m in messages
            if isinstance(m, (ModelRequest, ModelResponse))
            for p in m.parts
            if isinstance(p, (UserPromptPart, TextPart))
        ]
        assert evidence[:-1] == [m["content"] for m in history[:-1]]
        assert evidence[-1].startswith(history[-1]["content"])
        assert "label it historical" in evidence[-1]
        yield "In that earlier message, you asked for the library analogy."

    patch = AskMemoryPatch()
    checker = AsyncMock()
    run = AskMemoryRun(
        FunctionModel(stream_function=stream),
        patch=patch,
        current_input=history[-1]["content"],
        declared_keys=frozenset(),
        snapshot={},
        deleted_keys=frozenset({"analogy"}),
        generations={},
        reserved_keys=frozenset(),
        request_check=checker,
    )
    list(run.stream(history))
    assert len(calls) == 1
    assert patch.variables == []
    checker.assert_not_awaited()


@pytest.mark.parametrize(
    "prefix", ["preference_", "\U0001f4da" * 240], ids=["regular", "byte-limited"]
)
def test_ask_can_read_late_pages_and_still_bound_memory_writes(
    prefix: str,
) -> None:
    snapshot = {f"{prefix}{i:03}": str(i) for i in range(45)}
    target = f"{prefix}044"
    writes = []
    reads = []
    checker = AsyncMock()
    patch = AskMemoryPatch()

    async def stream(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        """Follow real pagination through the final key, then exhaust only write capacity."""
        last = messages[-1]
        parts = [p for p in last.parts if isinstance(p, ToolReturnPart)]
        if not parts:
            name, args = "recall", {}
        elif parts[0].tool_name == "recall":
            result = json.loads(parts[0].content)
            if result["status"] == "keys":
                reads.append(result)
                name, args = (
                    ("recall", {"key": target})
                    if target in result["keys"]
                    else ("recall", {"offset": result["next_offset"]})
                )
            else:
                assert result == {"status": "found", "value": "44"}
                name, args = (
                    "remember",
                    {"key": "write_0", "value": "new", "request": None},
                )
        else:
            writes.append(parts[0].content)
            if len(writes) == 4:
                yield "Your current preference is 44."
                return
            name, args = (
                "remember",
                {"key": f"write_{len(writes)}", "value": "new", "request": None},
            )
        yield {0: DeltaToolCall(name=name, json_args=json.dumps(args))}

    run = AskMemoryRun(
        FunctionModel(stream_function=stream),
        patch=patch,
        current_input="Check my saved preference and update the declared notes.",
        declared_keys=frozenset(f"write_{i}" for i in range(4)),
        snapshot=snapshot,
        deleted_keys=frozenset(),
        generations={},
        reserved_keys=frozenset(),
        request_check=checker,
    )
    assert (
        "".join(
            x.result
            for x in run.stream([{"role": "user", "content": run.current_input}])
        )
        == "Your current preference is 44."
    )
    assert len(reads) >= 3
    assert all(r.startswith("remembered ") for r in writes[:3])
    assert writes[-1] == "Not remembered: memory write limit reached for this request."
    assert [x.key for x in patch.variables] == [f"write_{i}" for i in range(3)]
    assert run.snapshot == snapshot
    checker.assert_not_awaited()


@pytest.fixture
def storage_scope(app: object) -> object:
    """Create a real learner, retained published script and learning attempt."""
    from types import SimpleNamespace
    from uuid import uuid4

    from flaskr.dao import db
    from flaskr.dao.uow import unit_of_work
    from flaskr.service.order.consts import LEARN_STATUS_IN_PROGRESS
    from flaskr.service.shifu.models import PublishedOutlineItem
    from flaskr.service.user.repository import create_user_entity

    user, course, outline, progress = (uuid4().hex for _ in range(4))
    with app.app_context(), unit_of_work():
        create_user_entity(user_bid=user, identify=user, nickname="Learner")
        row = PublishedOutlineItem(
            shifu_bid=course,
            outline_item_bid=outline,
            content="?[{{practice_code}}...Enter the code]\n```md\n?[{{example}} A | B]\n```",
            title="Lesson",
            position="1",
        )
        db.session.add(row)
        db.session.add(
            make_progress_record(
                user_bid=user,
                shifu_bid=course,
                outline_item_bid=outline,
                progress_record_bid=progress,
                status=LEARN_STATUS_IN_PROGRESS,
            )
        )
        db.session.flush()
        row_id = row.id
    return SimpleNamespace(
        user=user, course=course, outline=outline, progress=progress, row_id=row_id
    )


def test_policy_uses_retained_course_bound_main_script(
    app: object, storage_scope: object
) -> None:
    """A later publication or another course cannot silently grant write permission."""
    from flaskr.dao import db
    from flaskr.dao.uow import unit_of_work
    from flaskr.service.learn.ask.memory_writer import (
        load_ask_memory_policy,
    )
    from flaskr.service.shifu.models import PublishedOutlineItem

    scope = storage_scope
    args = {
        "user_bid": scope.user,
        "shifu_bid": scope.course,
        "outline_bid": scope.outline,
        "outline_row_id": scope.row_id,
        "preview": False,
    }
    with app.app_context():
        with unit_of_work():
            db.session.add(
                PublishedOutlineItem(
                    shifu_bid=scope.course,
                    outline_item_bid=scope.outline,
                    content="?[{{future}}...Your answer]",
                    title="New lesson",
                    position="1",
                )
            )
        policy = load_ask_memory_policy(**args)
        assert policy.declared_keys == frozenset({"practice_code"})
        assert load_ask_memory_policy(**{**args, "shifu_bid": "another-course"}) is None
        assert load_ask_memory_policy(**{**args, "outline_row_id": None}) is None


def test_completed_memory_patch_is_course_scoped_and_atomic_with_history(
    app: object, storage_scope: object
) -> None:
    """The host transaction owns both notes and answer rows, with real rollback coverage."""
    from flaskr.dao import db
    from flaskr.dao.uow import unit_of_work
    from flaskr.service.learn.ask.memory_writer import stage_ask_memory
    from flaskr.service.learn.models import LearnGeneratedBlock
    from flaskr.service.memory import VariableMemoryUpdate, load_memory

    scope = storage_scope
    args = {
        "user_bid": scope.user,
        "shifu_bid": scope.course,
        "outline_bid": scope.outline,
        "progress_record_bid": scope.progress,
    }
    with app.app_context():

        def failing_step() -> None:
            """Raise after staging history and memory to prove transaction rollback."""
            with unit_of_work():
                db.session.add(
                    make_generated_block(
                        generated_block_bid=scope.progress,
                        user_bid=scope.user,
                        shifu_bid=scope.course,
                        generated_content="An answer",
                    )
                )
                assert stage_ask_memory(
                    app,
                    **args,
                    patch=AskMemoryPatch(
                        variables=[VariableMemoryUpdate("practice_code", "7319")]
                    ),
                )
                message = "history failed"
                raise RuntimeError(message)

        with pytest.raises(RuntimeError, match="history failed"):
            failing_step()
        assert (
            LearnGeneratedBlock.query.filter_by(
                generated_block_bid=scope.progress
            ).first()
            is None
        )
        assert (
            "practice_code"
            not in load_memory(
                app, scope.user, scope.course, include_course_variables=True
            ).as_variables()
        )
        with unit_of_work():
            assert stage_ask_memory(
                app,
                **args,
                patch=AskMemoryPatch(
                    variables=[VariableMemoryUpdate("practice_code", "7319")]
                ),
            )
        assert (
            load_memory(
                app, scope.user, scope.course, include_course_variables=True
            ).as_variables()["practice_code"]
            == "7319"
        )
        assert (
            "practice_code"
            not in load_memory(
                app, scope.user, "another-course", include_course_variables=True
            ).as_variables()
        )


@pytest.mark.parametrize("race", ["reset", "delete", "wrong-course"])
def test_completed_patch_cannot_restore_a_reset_attempt_or_concurrent_deletion(
    app: object, storage_scope: object, race: object
) -> None:
    """Check the live attempt and deletion generation inside the same final write transaction."""
    from flaskr.dao.uow import unit_of_work
    from flaskr.service.learn.ask.memory_writer import stage_ask_memory
    from flaskr.service.learn.models import LearnProgressRecord
    from flaskr.service.memory import (
        MemoryUpdate,
        VariableMemoryUpdate,
        load_memory,
        stage_memory,
    )
    from flaskr.service.memory.api import (
        course_memory_deletion_state,
        delete_course_memory,
    )
    from flaskr.service.order.consts import LEARN_STATUS_RESET
    from flaskr.service.profile.models import VariableValue

    scope = storage_scope
    with app.app_context():
        with unit_of_work():
            stage_memory(
                app,
                scope.user,
                scope.course,
                MemoryUpdate(variables=[VariableMemoryUpdate("practice_code", "old")]),
            )
        generations, _ = course_memory_deletion_state(scope.user, scope.course)
        patch = AskMemoryPatch(
            variables=[VariableMemoryUpdate("practice_code", "7319")],
            generations=generations,
        )
        with unit_of_work():
            if race == "reset":
                LearnProgressRecord.query.filter_by(
                    progress_record_bid=scope.progress
                ).first().status = LEARN_STATUS_RESET
            elif race == "delete":
                row = VariableValue.query.filter_by(
                    user_bid=scope.user,
                    shifu_bid=scope.course,
                    key="practice_code",
                    deleted=0,
                ).first()
                delete_course_memory(scope.user, scope.course, row.id)
        with unit_of_work():
            assert not stage_ask_memory(
                app,
                user_bid=scope.user,
                shifu_bid="wrong-course" if race == "wrong-course" else scope.course,
                outline_bid=scope.outline,
                progress_record_bid=scope.progress,
                patch=patch,
            )
        current = load_memory(
            app, scope.user, scope.course, include_course_variables=True
        ).as_variables()
        assert current.get("practice_code") == (None if race == "delete" else "old")


def test_idle_native_ask_notices_request_cancellation() -> None:
    """A quiet provider must not hide a disconnected request until its next text chunk."""
    import asyncio
    import threading
    import time

    started = threading.Event()

    async def stream(_messages: object, _info: object) -> AsyncIterator[str]:
        """Drive controlled tool calls or quiet cancellation on the native loop."""
        started.set()
        await asyncio.sleep(10)
        yield "Too late"

    patch = AskMemoryPatch()
    run = AskMemoryRun(
        FunctionModel(stream_function=stream),
        patch=patch,
        current_input=REQUEST,
        declared_keys=frozenset(),
        snapshot={},
        deleted_keys=frozenset(),
        generations={},
        reserved_keys=frozenset(),
        request_check=AsyncMock(),
        cancelled=started.is_set,
    )
    start = time.monotonic()
    with pytest.raises(GeneratorExit):
        list(run.stream([{"role": "user", "content": REQUEST}]))
    assert time.monotonic() - start < 3
    assert patch.variables == []


@pytest.mark.parametrize("key", ["sys_user_nickname", "sys_user_language"])
def test_declared_system_field_uses_existing_global_profile_storage(
    app: object, storage_scope: object, key: object
) -> None:
    """Author-declared registered fields remain global; explicit undeclared requests cannot edit them."""
    from flaskr.dao.uow import unit_of_work
    from flaskr.service.learn.ask.memory_writer import stage_ask_memory
    from flaskr.service.memory import load_memory
    from flaskr.service.profile.api import global_profile_value_versions

    scope = storage_scope
    value = "Student" if key == "sys_user_nickname" else "zh-CN"
    with app.app_context():
        versions = global_profile_value_versions(scope.user)
    patch = AskMemoryPatch()
    checker = AsyncMock(return_value=False)
    run = AskMemoryRun(
        note_model([{"key": key, "value": value, "request": None}], []),
        patch=patch,
        current_input="Call me Student.",
        declared_keys=frozenset({key}),
        snapshot={},
        deleted_keys=frozenset(),
        generations={},
        reserved_keys=frozenset({key}),
        request_check=checker,
        value_versions=versions,
    )
    list(run.stream([{"role": "user", "content": "Call me Student."}]))
    with app.app_context(), unit_of_work():
        assert stage_ask_memory(
            app,
            user_bid=scope.user,
            shifu_bid=scope.course,
            outline_bid=scope.outline,
            progress_record_bid=scope.progress,
            patch=patch,
        )
    with app.app_context():
        assert (
            load_memory(app, scope.user, "another-course").as_variables()[key] == value
        )
    checker.assert_not_awaited()


def test_retired_published_script_keeps_its_own_memory_permission(
    app: object, storage_scope: object
) -> None:
    """Republishing retires old rows without revoking the retained attempt's declarations."""
    from flaskr.dao import db
    from flaskr.dao.uow import unit_of_work
    from flaskr.service.learn.ask.memory_writer import (
        load_ask_memory_policy,
    )
    from flaskr.service.shifu.models import PublishedOutlineItem

    scope = storage_scope
    with app.app_context():
        with unit_of_work():
            old = db.session.get(PublishedOutlineItem, scope.row_id)
            old.deleted = 1
            db.session.add(
                PublishedOutlineItem(
                    shifu_bid=scope.course,
                    outline_item_bid=scope.outline,
                    content="?[{{newly_declared}}...Your answer]",
                    title="Republished lesson",
                    position="1",
                )
            )
        policy = load_ask_memory_policy(
            user_bid=scope.user,
            shifu_bid=scope.course,
            outline_bid=scope.outline,
            outline_row_id=scope.row_id,
            preview=False,
        )
        assert policy.declared_keys == frozenset({"practice_code"})


@pytest.mark.parametrize("race", ["new-key", "correction", "same-value-new-version"])
def test_late_ask_cannot_overwrite_a_newer_course_value(
    app: object, storage_scope: object, race: object
) -> None:
    """Compare row versions, including unseen keys and value changes returning to the old text."""
    from flaskr.dao.uow import unit_of_work
    from flaskr.service.learn.ask.memory_writer import stage_ask_memory
    from flaskr.service.memory import (
        MemoryUpdate,
        VariableMemoryUpdate,
        load_memory,
        stage_memory,
    )
    from flaskr.service.memory.api import course_memory_value_versions

    scope = storage_scope
    with app.app_context():
        if race != "new-key":
            with unit_of_work():
                stage_memory(
                    app,
                    scope.user,
                    scope.course,
                    MemoryUpdate(
                        variables=[VariableMemoryUpdate("practice_code", "1111")]
                    ),
                )
        versions = course_memory_value_versions(scope.user, scope.course)
        for value in ["2222", "1111"] if race == "same-value-new-version" else ["2222"]:
            with unit_of_work():
                stage_memory(
                    app,
                    scope.user,
                    scope.course,
                    MemoryUpdate(
                        variables=[VariableMemoryUpdate("practice_code", value)]
                    ),
                )
        patch = AskMemoryPatch(
            variables=[VariableMemoryUpdate("practice_code", "stale proposal")],
            value_versions=versions,
        )
        with unit_of_work():
            assert not stage_ask_memory(
                app,
                user_bid=scope.user,
                shifu_bid=scope.course,
                outline_bid=scope.outline,
                progress_record_bid=scope.progress,
                patch=patch,
            )
        assert patch.variables == []
        assert (
            load_memory(
                app, scope.user, scope.course, include_course_variables=True
            ).as_variables()["practice_code"]
            == value
        )


@pytest.mark.parametrize("key", ["sys_user_nickname", "sys_user_language"])
@pytest.mark.parametrize("source", ["settings", "canonical"])
def test_late_ask_keeps_newer_global_profile_corrections(
    app: object, storage_scope: object, key: object, source: object
) -> None:
    """Settings and canonical edits outrank a delayed declared system-field proposal."""
    from types import SimpleNamespace

    from flaskr.dao.uow import unit_of_work
    from flaskr.service.learn.ask.memory_writer import stage_ask_memory
    from flaskr.service.memory import VariableMemoryUpdate, load_memory
    from flaskr.service.profile.api import global_profile_value_versions
    from flaskr.service.user.common import update_user_info
    from flaskr.service.user.repository import (
        get_user_entity_by_bid,
        update_user_entity_fields,
    )

    scope = storage_scope
    value = "Corrected learner" if key == "sys_user_nickname" else "fr-FR"
    with app.app_context():
        versions = global_profile_value_versions(scope.user)
        if source == "settings":
            update_user_info(
                app,
                SimpleNamespace(user_id=scope.user),
                name=value if key == "sys_user_nickname" else None,
                language=value if key == "sys_user_language" else None,
            )
        else:
            with unit_of_work():
                entity = get_user_entity_by_bid(scope.user)
                update_user_entity_fields(
                    entity,
                    **{"nickname" if key == "sys_user_nickname" else "language": value},
                )
        patch = AskMemoryPatch(
            variables=[
                VariableMemoryUpdate(
                    key, "Stale learner" if key == "sys_user_nickname" else "zh-CN"
                )
            ],
            value_versions=versions,
        )
        with unit_of_work():
            assert not stage_ask_memory(
                app,
                user_bid=scope.user,
                shifu_bid=scope.course,
                outline_bid=scope.outline,
                progress_record_bid=scope.progress,
                patch=patch,
            )
        assert patch.variables == []
        assert (
            load_memory(app, scope.user, "another-course").as_variables()[key] == value
        )


@pytest.mark.parametrize("has_original", [True, False])
@pytest.mark.parametrize("permission_source", ["historical", "host_notice"])
def test_quote_tool_uses_only_original_learner_history_without_write_permission(
    has_original: bool,
    permission_source: str,
) -> None:
    from flaskr.api.llm.markdownflow_model import map_messages

    original = "Please remember the library analogy, then compare cache and RAM."
    suggestion = "Please remember: library loans before cache versus RAM."
    history = ([{"role": "user", "content": original}] if has_original else []) + [
        {"role": "assistant", "content": "You can say: " + suggestion},
        {"role": "user", "content": "What were my exact earlier words?"},
        {"role": "assistant", "content": "The request happened after your question."},
        {"role": "user", "content": "What were my exact earlier words?"},
    ]
    before = [dict(m) for m in history]
    checker = AsyncMock(return_value=True)
    calls = []

    async def stream(
        messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        """Read real SDK quote results, then attempt an unauthorized historical write."""
        calls.append(messages)
        mapped = map_messages(messages)
        results = [m for m in mapped if m["role"] == "tool"]
        if not results:
            assert "learner_quotes" in {t.name for t in info.function_tools}
            yield {
                0: DeltaToolCall(
                    name="learner_quotes", tool_call_id="quote", json_args="{}"
                )
            }
        elif results[-1]["tool_call_id"] == "quote":
            value = json.loads(results[-1]["content"])
            assert value["coverage"] == "supplied_history_only"
            assert value["relative_to"] == "before_current_question"
            assert value["order"] == "oldest_to_newest"
            tool_position = mapped.index(results[-1])
            notice = mapped[tool_position + 1]
            assert notice["role"] == "user"
            assert "[Host quotation context, not learner input]" in notice["content"]
            assert "THIS current question" in notice["content"]
            assert "earlier identical question" in notice["content"]
            assert "grants no permission to write" in notice["content"]
            assert value["messages"] == (
                [
                    {
                        "source_index": 0,
                        "role": "learner",
                        "status": "available",
                        "content": original,
                    }
                ]
                if has_original
                else []
            )
            assert suggestion not in results[-1]["content"]
            yield {
                0: DeltaToolCall(
                    name="remember",
                    tool_call_id="write",
                    json_args=json.dumps(
                        {
                            "key": "analogy",
                            "value": "library",
                            "request": (
                                original
                                if permission_source == "historical"
                                else notice["content"]
                            ),
                        }
                    ),
                )
            }
        else:
            assert results[-1]["content"].startswith("Not remembered")
            yield "Historical source checked."

    patch = AskMemoryPatch()
    run = AskMemoryRun(
        FunctionModel(stream_function=stream),
        patch=patch,
        current_input=history[-1]["content"],
        quotation_messages=(original,) if has_original else (),
        declared_keys=frozenset(),
        snapshot={},
        deleted_keys=frozenset({"analogy"}),
        generations={},
        reserved_keys=frozenset(),
        request_check=checker,
    )
    assert (
        "".join(c.result for c in run.stream(history)) == "Historical source checked."
    )
    assert len(calls) == 3
    assert patch.variables == []
    assert history == before
    checker.assert_not_awaited()


def _plain_answer(
    received: list[list[dict[str, str]]],
) -> Callable[[list[dict[str, str]]], list[LLMStreamResponse]]:
    """Stand in for the plain chat answer used without memory tools."""

    def answer(messages: list[dict[str, str]]) -> list[LLMStreamResponse]:
        received.append(messages)
        return [
            LLMStreamResponse(
                "plain",
                is_end=False,
                is_truncated=False,
                result="Plain answer.",
                finish_reason=None,
                usage=None,
            )
        ]

    return answer


def _notice(messages: list[dict[str, str]]) -> str:
    """Return the fallback's added system notice, after the original system messages."""
    assert messages[0] == {"role": "system", "content": "Course context."}
    assert messages[1]["role"] == "system"
    assert messages[2:] == [{"role": "user", "content": REQUEST}]
    return messages[1]["content"]


def _reading_run(
    patch: AskMemoryPatch,
    *,
    lead_in: bool,
    received: list[list[dict[str, str]]],
) -> AskMemoryRun:
    """Read one key per model request until the run's tool budget is exhausted."""
    keys = [f"pref_{i}" for i in range(12)]
    calls = {"n": 0}

    async def stream(
        _messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        """Announce the lookup once, then keep calling recall."""
        index = calls["n"]
        calls["n"] += 1
        if index == 0 and lead_in:
            yield "Let me check. "
        yield {
            0: DeltaToolCall(
                name="recall",
                tool_call_id=f"read-{index}",
                json_args=json.dumps({"key": keys[index % len(keys)]}),
            )
        }

    return AskMemoryRun(
        FunctionModel(stream_function=stream),
        patch=patch,
        current_input="What do you remember about me?",
        declared_keys=frozenset(),
        snapshot=dict.fromkeys(keys, "value"),
        deleted_keys=frozenset(),
        generations={},
        reserved_keys=frozenset(),
        request_check=AsyncMock(return_value=True),
        fallback=_plain_answer(received),
    )


@pytest.mark.parametrize("lead_in", [False, True])
def test_exhausted_tool_budget_finishes_without_memory_tools(lead_in: bool) -> None:
    """Too many reads end with a plain answer instead of an error mid-stream."""
    patch = AskMemoryPatch()
    received: list[list[dict[str, str]]] = []
    run = _reading_run(patch, lead_in=lead_in, received=received)
    shown = [chunk.result for chunk in run.stream(MESSAGES)]
    expected = ["Let me check. ", "\n\n", "Plain answer."] if lead_in else []
    assert shown == (expected or ["Plain answer."])
    assert patch.variables == []
    notice = _notice(received[0])
    assert "Never say or imply that a fact was saved." in notice
    assert ('"Let me check. "' in notice) is lead_in


def test_busy_worker_answers_asks_without_memory_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A full turn pool degrades to a plain answer instead of an unknown error."""
    from flaskr.api.markdownflow import TurnCapacityError
    from flaskr.service.learn.ask import memory_writer as ask_memory_writer

    def full(*_args: object, **_kwargs: object) -> None:
        raise TurnCapacityError

    monkeypatch.setattr(ask_memory_writer, "iter_turn", full)
    patch = AskMemoryPatch()
    received: list[list[dict[str, str]]] = []
    run = _reading_run(patch, lead_in=False, received=received)
    shown = [chunk.result for chunk in run.stream(MESSAGES)]
    assert shown == ["Plain answer."]
    assert patch.variables == []
    notice = _notice(received[0])
    assert "say plainly that it was not saved this time" in notice
    assert "already been shown" not in notice
