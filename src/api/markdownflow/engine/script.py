"""Script assembly, notation detection and legacy template helpers."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache, partial
from html import escape
from typing import TYPE_CHECKING, Any

from markdownflow.syntax.constants import COMPILED_PRESERVE_FENCE_REGEX
from markdownflow.syntax.parser.marker_context import (
    ContextMarker,
    analyze_marker_context,
)
from markdownflow.syntax.variable_names import (
    read_interaction_variable,
)

# Anything that only makes sense with the MarkdownFlow syntax note.
# Questions are not matched here: the shared marker scanner decides which
# `?[...]` is a live control and which is an example inside literal Markdown.
SYNTAX_RE = re.compile(
    r"(^---[ \t]*$)"  # block separator
    r"|^!?===.*$",  # ===preserved=== / !=== fences
    re.MULTILINE,
)
_FENCE_RE = re.compile(r"(?m)^(`{3,}|~{3,}).*$")


def _closes_fence(line: str, opening: str) -> bool:
    """Report whether this line closes a fence opened with `opening`.

    A fence closes on a line of the same marker, at least as long as the opener, and nothing else.
    Keeping the opening length matters: a ``` line inside a ```` block is content, and closing on
    it would expose the rest of the block to variable substitution and script syntax detection.
    """
    # rstrip, not strip: the opening fences recognized here must start at column 0, so an indented
    # marker is content -- a lesson showing a fenced block inside one would otherwise close early.
    stripped = line.rstrip()
    return len(stripped) >= len(opening) and stripped == opening[0] * len(stripped)


_LITERAL_SPAN_RE = re.compile(r"(!===.*?!===|(?<!!)===(?!=).*?===)")
_PRESERVED_LINE_RE = re.compile(r"^[ \t]*===(.+?)===[ \t]*$")


if TYPE_CHECKING:
    from collections.abc import Mapping


@dataclass(frozen=True)
class ScriptBundle:
    """What the author wrote.

    `script` is the main document, `constraints` an optional global-rules document, and `extras`
    additional named documents such as reference material. A single file is a bundle with only
    `script` set.
    """

    script: str
    constraints: str | None = None
    extras: Mapping[str, str] = field(default_factory=dict)
    # The host asks for the script's controls to reach the model as parsed `interact`
    # arguments. It stays with the session, so one started on the notation keeps it.
    parsed_controls: bool = False

    def all_text(self) -> str:
        """Join every document in the bundle, for syntax detection."""
        parts = [self.script, self.constraints or "", *self.extras.values()]
        return "\n".join(parts)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-ready form of the bundle."""
        saved: dict[str, Any] = {
            "script": self.script,
            "constraints": self.constraints,
            "extras": dict(self.extras),
        }
        if self.parsed_controls:
            saved["parsed_controls"] = True
        return saved

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> ScriptBundle:
        """Rebuild a bundle from its JSON form."""
        return cls(
            script=d["script"],
            constraints=d.get("constraints"),
            extras=dict(d.get("extras") or {}),
            parsed_controls=bool(d.get("parsed_controls")),
        )


@dataclass(frozen=True)
class _ScriptMarkers:
    """The immutable part of a completed author document scan used by the engine."""

    markers: tuple[ContextMarker, ...]
    controls: tuple[tuple[int, int], ...]


def _scan_script(text: str, fence_indent: int | None) -> _ScriptMarkers:
    context = analyze_marker_context(text, fence_indent=fence_indent)
    return _ScriptMarkers(tuple(context.markers), tuple(context.controls))


_cached_scan = lru_cache(maxsize=64)(_scan_script)


def _cacheable_document(text: str) -> bool:
    return len(text) <= 32768 and text.count("{{") + text.count("?[") <= 256


def script_markers(text: str, *, fence_indent: int | None = None) -> _ScriptMarkers:
    """Reuse authored syntax across prompt, memory and tool preparation.

    Key by exact source and fence policy, so edits and retained revisions cannot
    share stale declarations. Bound both the input size and the number of spans.
    Never cache rendered prompts, learner answers or incremental output scans.
    """
    if fence_indent is not None and "```" not in text and "~~~" not in text:
        # Both policies recognize exactly the same markers without fences.
        fence_indent = None
    if not _cacheable_document(text):
        return _scan_script(text, fence_indent)
    return _cached_scan(text, fence_indent)


def detect_syntax(text: str) -> bool:
    """Report whether the text uses any MarkdownFlow notation outside fenced code blocks."""
    if "?[" in text and script_markers(text).controls:
        return True
    if "---" not in text and "===" not in text:
        return False
    return bool(SYNTAX_RE.search(_strip_fences(text)))


def _project_variable_markers(
    text: str, values: Mapping[str, Any] | None = None, *, authored: bool = True
) -> tuple[str, dict[str, tuple[str, str | None, bool]], re.Pattern[str]]:
    """Hide opaque marker names while the surrounding Markdown is inspected."""
    marker_prefix = "\x00mdf-variable:"
    while marker_prefix in text or any(
        marker_prefix in str(value) for value in (values or {}).values()
    ):
        marker_prefix += ":"
    markers = {}
    masked: list[str] = []
    at = 0
    tokens = re.compile(re.escape(marker_prefix) + r"\d+\x00")
    if "{{" not in text:
        return text, markers, tokens
    context = (
        script_markers(text, fence_indent=0) if authored else _scan_script(text, 0)
    )
    # Only substitution needs to distinguish assignments from reads.
    bindings = (
        _interaction_bindings(text, script_markers(text))
        if values is not None and "?[" in text
        else set()
    )
    for marker in context.markers:
        token = f"{marker_prefix}{len(markers)}\x00"
        markers[token] = (
            text[marker.start : marker.end],
            marker.name,
            marker.start in bindings
            or bool(marker.start and text[marker.start - 1] == "%"),
        )
        masked.extend((text[at : marker.start], token))
        at = marker.end
    masked.append(text[at:])
    return "".join(masked), markers, tokens


def _strip_document(text: str) -> str:
    projected, markers, tokens = _project_variable_markers(text)
    out: list[str] = []
    in_fence: str | None = None
    for line in projected.splitlines():
        m = _FENCE_RE.match(line)
        if m:
            if in_fence is None:
                in_fence = m.group(1)
            elif _closes_fence(line, in_fence):
                in_fence = None
            continue
        if in_fence is None:
            out.append(line)
    return tokens.sub(lambda match: markers[match.group(0)][0], "\n".join(out))


_cached_strip = lru_cache(maxsize=64)(_strip_document)


def _strip_fences(text: str) -> str:
    """Reuse only authored text before learner values are substituted."""
    return _cached_strip(text) if _cacheable_document(text) else _strip_document(text)


def _interaction_bindings(text: str, context: _ScriptMarkers) -> set[int]:
    """Locate the leading binding of every live control the scanner found."""
    bindings: set[int] = set()
    for start, end in context.controls:
        marker = read_interaction_variable(text[start + 2 : end - 1])
        if marker is not None and marker.name is not None:
            bindings.add(start + 2 + marker.start)
    return bindings


def collected_names(text: str) -> frozenset[str]:
    """Return explicit percent declarations and leading interaction bindings.

    Fenced blocks are content the lesson shows, not instructions it follows, so a `%{{name}}`
    inside one is an example of the notation rather than a question. Counted as collected, it
    would drop a real memory value that nothing in the lesson is going to ask for again --
    exactly what a lesson teaching MarkdownFlow would do to itself.
    """
    if "{{" not in text or ("%{{" not in text and "?[" not in text):
        return frozenset()
    # Removing fenced examples must not join surrounding text into a new binding.
    context = script_markers(text)
    bindings = _interaction_bindings(text, context)
    collected = {
        marker.name
        for marker in context.markers
        if marker.name is not None and marker.start in bindings
    }
    if "%{{" not in text:
        return frozenset(collected)
    source = _strip_fences(text)
    return frozenset(collected) | frozenset(
        marker.name
        for marker in script_markers(source).markers
        if marker.name is not None and marker.start and source[marker.start - 1] == "%"
    )


def substitution_names(bundle: ScriptBundle) -> frozenset[str]:
    """Identify legacy snapshot keys for session compatibility, excluding new answers."""
    return frozenset(
        marker.name
        for text in (bundle.script, bundle.constraints or "")
        if "{{" in text
        for source in (_strip_fences(text),)
        for marker in script_markers(source).markers
        if marker.name is not None
        and not (marker.start and source[marker.start - 1] == "%")
    ) - collected_names(bundle.script)


def final_preserved_line(text: str) -> str | None:
    """Return a unique inline verbatim line at the script's physical end, if present.

    Fenced examples and repeated author blocks are not a single terminal line. This is a
    narrow display anchor, never evidence that every preceding instruction was completed.
    """
    if "===" not in text:
        return None
    projected, markers, tokens = _project_variable_markers(text, authored=False)

    def restore(match: re.Match[str]) -> str:
        return markers[match.group(0)][0]

    lines = projected.rstrip().splitlines()
    if not lines or not (match := _PRESERVED_LINE_RE.fullmatch(lines[-1])):
        return None
    in_fence: str | None = None
    preserved: list[str] = []
    for line in lines:
        if fence := _FENCE_RE.match(line):
            if in_fence is None:
                in_fence = fence.group(1)
            elif _closes_fence(line, in_fence):
                in_fence = None
        elif in_fence is None and (part := _PRESERVED_LINE_RE.fullmatch(line)):
            preserved.append("".join(tokens.sub(restore, part.group(1)).split()))
    content = tokens.sub(restore, match.group(1))
    if in_fence is not None or preserved.count("".join(content.split())) != 1:
        return None
    return content


def substitute_variables(
    text: str,
    values: Mapping[str, Any],
    *,
    collected: frozenset[str] = frozenset(),
    unavailable: bool = False,
) -> str:
    """Render legacy templates for compatibility callers.

    The native lesson prompt passes author text through unchanged. This helper
    is used separately for historical formats and Profile option values. Keep
    collected questions, percent-prefixed markers and fenced code intact.
    """
    if "{{" not in text:
        return text
    # Hide whole markers before Markdown line/literal handling. Their names are opaque;
    # neither a nested opener nor padding that splitlines treats as a line break is syntax.
    projected, markers, tokens = _project_variable_markers(text, values)

    def restore(m: re.Match[str]) -> str:
        return markers[m.group(0)][0]

    def repl(m: re.Match[str], *, literal: bool = False) -> str:
        """Resolve a read without turning missing literal notation into metadata."""
        raw, name, assignment = markers[m.group(0)]
        if name is None or assignment or name in collected:
            return raw
        if name not in values or values[name] in (None, ""):
            return (
                f'<unavailable_learner_value name="{escape(name, quote=True)}" />'
                if unavailable and not literal
                else raw
            )
        v = values[name]
        return ", ".join(map(str, v)) if isinstance(v, (list, tuple)) else str(v)

    out: list[str] = []
    in_fence: str | None = None
    in_verbatim = False
    for line in projected.splitlines(keepends=True):
        m = _FENCE_RE.match(line)
        if m:
            if in_fence is None:
                in_fence = m.group(1)
            elif _closes_fence(line, in_fence):
                in_fence = None
            out.append(tokens.sub(restore, line))
            continue
        if in_fence:
            out.append(tokens.sub(restore, line))
        elif unavailable and line.strip() == "!===":
            in_verbatim = not in_verbatim
            out.append(line)
        elif unavailable and in_verbatim:
            out.append(tokens.sub(partial(repl, literal=True), line))
        elif unavailable:
            # Preserve missing notation inside authored literal spans, while known
            # personalization still follows the pre-existing substitution contract.
            out.append(
                "".join(
                    tokens.sub(partial(repl, literal=bool(index % 2)), part)
                    for index, part in enumerate(_LITERAL_SPAN_RE.split(line))
                )
            )
        else:
            out.append(tokens.sub(repl, line))
    return "".join(out)


def render_memory_section(
    bundle: ScriptBundle,
    memory: Mapping[str, Any],
    *,
    limit: int | None = None,
    priority: frozenset[str] = frozenset(),
) -> tuple[str, bool]:
    """Project whole values into one bounded JSON payload without editing stored memory.

    Host-priority keys come first. Other keys retain input order. A value that
    does not fit is omitted, never shortened.
    """
    if limit is not None and limit < 2:
        message = "memory context limit must fit an empty JSON object"
        raise ValueError(message)
    if not memory:
        return "<memory>\n{}\n</memory>", False
    collected = collected_names(bundle.script)
    remembered = {k: v for k, v in memory.items() if k not in collected}
    selected = remembered
    if limit is not None and remembered:
        selected = {}
        encoder = json.JSONEncoder(ensure_ascii=False, indent=2)
        remaining = limit - 2
        for key in sorted(remembered, key=lambda k: k not in priority):
            value = remembered[key]
            if isinstance(value, str) and isinstance(key, str):
                # Two indentation spaces, ": " and a comma and newline.
                # The encoder counts quotes, escapes and Unicode exactly.
                cost = len(encoder.encode(key)) + len(encoder.encode(value)) + 6
            else:
                # Nested values need the same indentation as the final JSON.
                cost = len(encoder.encode({key: value})) - 2
            if cost <= remaining:
                selected[key] = value
                remaining -= cost
    mem = json.dumps(selected, ensure_ascii=False, indent=2)
    section = f"<memory>\n{mem}\n</memory>"
    if len(selected) < len(remembered):
        section += (
            "\n\n<memory_context>Some stored values were omitted to fit the context budget. "
            "An absent key is unknown here, not forgotten or deleted. Do not infer its value. "
            "Use recall for a needed omitted answer when available.</memory_context>"
        )
    return section, len(selected) < len(remembered)


def render_first_prompt(
    bundle: ScriptBundle,
    memory: Mapping[str, Any],
    *,
    memory_limit: int | None = None,
    memory_priority: frozenset[str] = frozenset(),
) -> str:
    """Compose the first user message.

    Learner memory first, followed by the original script, constraints and extras.
    """
    # What this lesson is about to ask for is not something the learner has already said. Shown
    # in memory, an earlier answer is read as the current one -- and a model that has both a
    # stale fact and a fresh tool result tends to trust the fact.
    memory_section = render_memory_section(
        bundle, memory, limit=memory_limit, priority=memory_priority
    )[0]
    return memory_section + "\n\n" + render_script_documents(bundle)


def _verbatim_spans(script: str) -> list[tuple[int, int]]:
    """Return the `===...===` spans and `!===` blocks the model reproduces character by character.

    A code fence can itself be part of a verbatim example. Keep a span found with
    either reading so a lesson never rewrites a possible example as a live control.
    """
    if "===" not in script:
        return []
    if "{{" in script:
        # Names can contain delimiters and line breaks. Hide both while preserving
        # offsets for comparison with the live controls in the original script.
        masked = list(script)
        for marker in analyze_marker_context(script).markers:
            masked[marker.start : marker.end] = "\x00" * (marker.end - marker.start)
        script = "".join(masked)
    return _verbatim_spans_read(script, fences=True) + _verbatim_spans_read(
        script, fences=False
    )


def _verbatim_spans_read(script: str, *, fences: bool) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    at = 0
    block: int | None = None
    fence: str | None = None
    for line in script.splitlines(keepends=True):
        opened = _FENCE_RE.match(line) if fences else None
        if opened and fence is None:
            fence = opened.group(1)
        elif opened and fence is not None and _closes_fence(line, fence):
            fence = None
        elif fence is None and COMPILED_PRESERVE_FENCE_REGEX.fullmatch(line.strip()):
            if block is None:
                block = at
            else:
                spans.append((block, at + len(line)))
                block = None
        elif fence is None and block is None:
            spans.extend(
                (at + found.start(), at + found.end())
                for found in _LITERAL_SPAN_RE.finditer(line)
            )
        at += len(line)
    if block is not None:
        spans.append((block, at))
    return spans


def parsed_script(bundle: ScriptBundle) -> str | None:
    """Return the script with its controls as parsed arguments, or None if it keeps its notation.

    None when the host did not ask for it, or when the host cannot stand behind every control
    (see `render_controls_as_arguments`). The whole lesson then stays on the notation, so the
    model never reads two forms of a control in one script.
    """
    if not bundle.parsed_controls:
        return None
    # Imported here: `tools` reaches this module through `session`.
    from .tools import render_controls_as_arguments

    return render_controls_as_arguments(
        bundle.script, verbatim=_verbatim_spans(bundle.script)
    )


def render_script_documents(bundle: ScriptBundle) -> str:
    """Render the script, constraints and extras part of the first user message.

    With `parsed_controls`, the script's live controls are handed over as the `interact`
    arguments each stands for: the model copies them instead of reading `?[...]` itself.
    """
    script = parsed_script(bundle)
    if script is None:
        script = bundle.script
    parts = [f"<script>\n{script}\n</script>"]
    if bundle.constraints:
        parts.append(f"<constraints>\n{bundle.constraints}\n</constraints>")
    for name, body in bundle.extras.items():
        parts.append(f'<extra name="{name}">\n{body}\n</extra>')
    return "\n\n".join(parts)
