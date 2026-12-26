"""Check repeated lesson preparation for content and request isolation."""

from __future__ import annotations

import json
from unittest.mock import Mock

import pytest
from markdownflow.engine import script
from markdownflow.engine.tools import interact, static_tool


def test_repeated_preparation_scans_each_fence_policy_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Retain exact source identity even for revisions with the same length."""
    scan = Mock(wraps=script.analyze_marker_context)
    monkeypatch.setattr(script, "analyze_marker_context", scan)
    source = "Lesson revision A. ?[{{topic}}Yes|No]\nRead {{level}} in ```inline```."
    for _ in range(3):
        assert script.collected_names(source) == {"topic"}
        assert script.substitution_names(script.ScriptBundle(source)) == {"level"}
        assert script.detect_syntax(source)
    assert scan.call_count == 2
    assert {c.kwargs["fence_indent"] for c in scan.call_args_list} == {None, 0}
    revised = source.replace("topic", "place")
    assert script.collected_names(revised) == {"place"}
    assert script.collected_names(source) == {"topic"}


def test_fenceless_documents_need_only_one_marker_scan() -> None:
    source = "Remember %{{stage}}. Ask ?[{{goal}}yes|no]."
    markers = script.script_markers(source)
    assert markers is script.script_markers(source, fence_indent=0)
    fenced = f"```\n{source}\n```"
    assert script.script_markers(fenced).markers
    assert not script.script_markers(fenced, fence_indent=0).markers
    assert not script.collected_names(fenced)


def test_empty_memory_still_enforces_the_minimum_json_budget() -> None:
    bundle = script.ScriptBundle("Set %{{level}}.")
    assert script.render_memory_section(bundle, {}, limit=2) == (
        "<memory>\n{}\n</memory>",
        False,
    )
    with pytest.raises(ValueError, match="empty JSON object"):
        script.render_memory_section(bundle, {}, limit=1)


def test_cached_markers_never_supply_a_prior_learners_answer() -> None:
    lesson = "Learner {{name}}\n?[{{answer}}Yes|No]"
    for name in ("Alex", "Kim"):
        assert (
            script.substitute_variables(lesson, {"name": name, "answer": "old"})
            == f"Learner {name}\n?[{{{{answer}}}}Yes|No]"
        )


def test_preserved_lines_with_rendered_values_bypass_the_author_cache() -> None:
    before = script._cached_scan.cache_info()
    assert script.final_preserved_line("===Alex {{literal}}===") == "Alex {{literal}}"
    assert script._cached_scan.cache_info() == before


def test_repeated_fence_projection_is_bounded_by_source_size(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only small author documents can share a projected source."""
    project = Mock(wraps=script._project_variable_markers)
    monkeypatch.setattr(script, "_project_variable_markers", project)
    source = "Set %{{fence_question}}.\n~~~\n%{{sample}}\n~~~"
    for _ in range(2):
        assert script.collected_names(source) == {"fence_question"}
    assert project.call_count == 1
    for _ in range(2):
        assert script.collected_names(source + "\n" + "a" * 32768) == {"fence_question"}
    assert project.call_count == 3


def test_cached_tool_validation_keeps_mutable_definitions_private() -> None:
    first = static_tool(interact, description="first", max_retries=4)
    first.function_schema.json_schema["properties"].clear()
    first.function_schema.positional_fields.append("modified")
    first.function_schema.return_schema["private"] = True
    second = static_tool(interact, description="second", max_retries=1)
    assert first.function_schema.validator is second.function_schema.validator
    assert second.function_schema.json_schema["properties"]
    assert "modified" not in second.function_schema.positional_fields
    assert "private" not in second.function_schema.return_schema
    assert second.description == "second"
    assert second.max_retries == 1


def test_bounded_memory_matches_complete_json_at_every_cutoff() -> None:
    """Preserve indentation, Unicode, host priority and whole-value omission."""
    bundle = script.ScriptBundle("Read {{long}}. ?[{{quiz}}Yes|No]")
    values = {
        "long": "x" * 70,
        "topic": "Café\nnext",
        "quiz": "old",
        "nested": [1, {"key": 'quote " and slash \\'}],
        "end": 1,
    }
    for limit in range(2, 210):
        selected = {}
        for key in ("topic", "long", "nested", "end"):
            candidate = {**selected, key: values[key]}
            if len(json.dumps(candidate, ensure_ascii=False, indent=2)) <= limit:
                selected = candidate
        section, omitted = script.render_memory_section(
            bundle, values, limit=limit, priority=frozenset({"topic"})
        )
        expected = json.dumps(selected, ensure_ascii=False, indent=2)
        assert section.startswith(f"<memory>\n{expected}\n</memory>")
        assert omitted is (len(selected) < 4)


def test_memory_budget_counts_escapes_in_keys_and_values() -> None:
    bundle = script.ScriptBundle("Example")
    memory = {'quote"\n': "slash\\\t\x00\U0001f30d", "": "", "end": "x"}
    for limit in range(2, 80):
        fitting = {}
        for key, value in memory.items():
            more = {**fitting, key: value}
            if len(json.dumps(more, indent=2, ensure_ascii=False)) <= limit:
                fitting = more
        expected = json.dumps(fitting, indent=2, ensure_ascii=False)
        section, omitted = script.render_memory_section(bundle, memory, limit=limit)
        assert section.startswith(f"<memory>\n{expected}\n</memory>")
        assert omitted is (len(fitting) < len(memory))
