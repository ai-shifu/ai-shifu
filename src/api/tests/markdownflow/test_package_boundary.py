"""Exercise the library without loading an application or its old package path."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from markdownflow import Engine, InteractionResponseTurn, Session, load_prompt
from pydantic_ai.messages import ModelRequest, ToolReturnPart
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from pydantic_ai.messages import ModelMessage
    from pydantic_ai.models.function import AgentInfo

_API_ROOT = Path(__file__).resolve().parents[2]
_LEGACY_SESSION = Path(__file__).parent / "fixtures" / "legacy_session.json"


def test_bundled_prompts_only_update_reviewed_runtime_guidance() -> None:
    fixture = Path(__file__).parent / "fixtures" / "legacy_prompt_hashes.json"
    hashes = json.loads(fixture.read_text())["sha256"]
    assert len(hashes) == 15
    # Record reviewed runtime guidance changes and keep the historical fixture intact.
    hashes["html_display"] = (
        "37ba843e8b0c4bba927324ae497b412a5f0918676c9f95df0f46f9205ea8173a"
    )
    hashes["html_display_generic"] = (
        "abc7f16577772cf645aa80650cca04a3b811d188d99ee927c59da041b1b3a100"
    )
    del hashes["listen_mode"]
    hashes["system"] = (
        "b9f9d0ff8f57d483e9e16741b8bbd8ef6dd77ea6bb8cec36038776e09c41b818"
    )
    hashes["exercise_statistics"] = (
        "a3a239ad85b130d3832a2f26caa9e129e370edc738a615c883cbe5a0e2f5ebce"
    )
    hashes["v1_syntax"] = (
        "cec1a2a7dadf50cc9424a7f11c91a5256b7856d993dc908991b87cdc53f64bc1"
    )
    hashes["memory_policy"] = (
        "927fac0152a5d2ffd6cd673ef89462d25f2f0fa9693cae36f44778c43bea7329"
    )
    hashes["memory_unrestricted"] = (
        "9047489395bed62898e5325dc69536acc4fe04a1010a88b691335eb594f008ed"
    )
    hashes["answer_review"] = (
        "452257d8753456324563690ab237ad596f5ab736fca83e5999efb21402bf6848"
    )
    hashes["feedback_contract"] = (
        "c659c5534a9ab9167b4460aae73e339301da95c7c55c946ffc22c9570eb4b87c"
    )
    # Teaching history compaction was removed: its prompts are gone, and recall
    # guidance no longer points at the read_teaching tool.
    del hashes["teaching_history_compaction"], hashes["teaching_summary"]
    hashes["memory_recall"] = (
        "a54d37a19b6018c25778cbbec1d47c6d28d965c6288654b365fff83dfea92e44"
    )
    hashes["recall_history_compaction"] = (
        "cd7e579720e5c03511ba93eb51ef6e37d29eac132abdf9f6a303080b7dbf6834"
    )
    for name, expected in hashes.items():
        # Keep the historical fixture intact while loading the renamed resource.
        current_name = "syntax" if name == "v1_syntax" else name
        assert (
            hashlib.sha256(load_prompt(current_name).encode("utf-8")).hexdigest()
            == expected
        )


def test_segmentation_has_no_bundled_prompt() -> None:
    with pytest.raises(FileNotFoundError, match="listen_mode"):
        load_prompt("listen_mode")


def test_prompt_lookup_rejects_paths_and_reports_a_missing_resource() -> None:
    for name in ("../system", "system.md", ""):
        with pytest.raises(ValueError, match="lowercase identifier"):
            load_prompt(name)
    with pytest.raises(FileNotFoundError, match="not_a_bundled_prompt"):
        load_prompt("not_a_bundled_prompt")


def test_copied_library_runs_without_an_application(tmp_path: Path) -> None:
    """Import and execute the copied artifact without the repository's Flask tree."""
    shutil.copytree(
        _API_ROOT / "markdownflow",
        tmp_path / "markdownflow",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    program = r"""
import importlib.abc
import sys

sys.path.insert(0, sys.argv[1])

class RejectApplication(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "flaskr" or fullname.startswith("flaskr."):
            raise AssertionError("library imported the application: " + fullname)

sys.meta_path.insert(0, RejectApplication())

from markdownflow import (
    ContentDelta, Engine, InteractionSpec, LessonPager, Prompts,
    QuestionLabels, QuestionRenderer, iter_turn,
)
from pydantic_ai.models.function import FunctionModel

renderer = QuestionRenderer(QuestionLabels(free_text_placeholder="Your response"))
assert "Your response" in renderer.render_interaction(
    InteractionSpec(type="text", prompt="Describe your goal."),
)
assert Prompts.default().base
assert Prompts.default().syntax
assert LessonPager().add("Content.") is not None

async def stream(messages, info):
    yield "Public content."

async def events():
    engine = Engine(FunctionModel(stream_function=stream))
    session = await engine.new_session("Explain the first step.")
    async for event in engine.run_turn(session):
        yield event

events = list(iter_turn(events))
assert "".join(e.text for e in events if isinstance(e, ContentDelta)) == "Public content."
assert not any(name == "flaskr" or name.startswith("flaskr.") for name in sys.modules)
assert "flask" not in sys.modules
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", program, str(tmp_path)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.anyio
async def test_legacy_package_session_resumes_its_remaining_pending_answer() -> None:
    """Read real old-package output, including an answer collected before relocation.

    The fixture was produced with FunctionModel through the old
    flaskr.service.learn.agent.engine at commit
    main commit 5991ac21a05ad992aa6ff4ae80c052970aa4e06b. It raised two questions, accepted
    only the first, then serialized the session. IDs and timestamps were fixed
    for an inspectable fixture; the serialized messages and pending schema are
    the old serializer's output.
    """
    payload = _LEGACY_SESSION.read_text()
    assert "flaskr." not in payload
    state = json.loads(payload)
    session = Session.loads(payload)
    assert session.memory_generations == {}
    # Pydantic AI 2.53 serializes these new defaults while reading the unchanged
    # legacy fixture. Keep every historical field in the exact comparison below.
    for message in state["messages"]:
        if message["kind"] == "response":
            message["workspace_ref"] = None
            message["usage"]["audio_seconds"] = 0.0
    # The removed teaching summary cache is dropped on load.
    assert state.pop("teaching_summaries") == {"legacy-summary": "Prior teaching."}
    for pending in state["pending"]:
        assert pending["spec"].pop("labelled_by_engine") is False
    assert session.to_dict() == {**state, "memory_generations": {}}
    assert session.answers == {"legacy-role": "Learner wrote: Data analyst"}
    assert [item.tool_call_id for item in session.pending] == ["legacy-goal"]
    assert session.answered_memory_keys() == {"role"}
    assert session.user_memory == {"pace": "slow"}
    assert session.usage == {"requests": 2, "input_tokens": 123, "output_tokens": 45}
    calls = 0

    async def stream(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal calls
        calls += 1
        if any(
            isinstance(part, ToolReturnPart) and part.tool_name == "finish"
            for part in messages[-1].parts
        ):
            yield " "
            return
        returns = {
            part.tool_call_id: part.content
            for message in messages
            if isinstance(message, ModelRequest)
            for part in message.parts
            if isinstance(part, ToolReturnPart) and part.tool_name == "interact"
        }
        assert returns == {
            "legacy-role": "Learner wrote: Data analyst",
            "legacy-goal": "Learner wrote: Learn statistics",
        }
        yield {
            0: DeltaToolCall(
                name="finish",
                json_args='{"summary":"Both answers collected."}',
                tool_call_id="relocated-finish",
            )
        }

    engine = Engine(FunctionModel(stream_function=stream))
    _ = [
        event
        async for event in engine.run_turn(
            session,
            InteractionResponseTurn(id="legacy-goal", text="Learn statistics"),
        )
    ]
    assert calls == 1
    assert session.finished
    assert not session.pending
    assert session.memory == {"role": "Data analyst", "goal": "Learn statistics"}
    restored = Session.loads(session.dumps())
    assert restored.finished
    assert restored.memory == session.memory
    assert restored.answered_memory_keys() == {"role", "goal"}
