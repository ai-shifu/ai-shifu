"""Built-in tools: `interact` (deferred; pauses the run) and `remember` (writes memory)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import TYPE_CHECKING, Any, Literal, cast

from markdown_it import MarkdownIt
from pydantic import ValidationError
from pydantic_ai import CallDeferred, ModelRetry, RunContext, Tool
from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

from markdownflow.syntax.parser.interaction import InteractionParser
from markdownflow.syntax.variable_names import (
    normalize_variable_name,
    read_interaction_variable,
    read_variable_marker,
)

from .direction import (
    DirectionFeedback,
    FeedbackReview,
    feedback_arguments,
    has_direction,
    quoted_in,
)
from .interaction import InteractionSpec, InteractionType, Option
from .interaction_markup import (
    INTERACTION_MARKUP_RETRY,
    InteractionMarkupFilter,
    contains_interaction_markup,
)
from .script import script_markers
from .session import answer_fingerprint

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping, Sequence

    from pydantic_ai.messages import ModelMessage
    from pydantic_ai.tools import ToolDefinition


@lru_cache(maxsize=16)
def _tool_template(function: Callable[..., Any]) -> tuple[Tool, str]:
    """Compile the signature and serialize the static JSON schemas once."""
    tool = Tool(function)
    schema = tool.function_schema
    return tool, json.dumps((schema.json_schema, schema.return_schema))


def static_tool(function: Callable[..., Any], **options: object) -> Tool:
    """Reuse validation for module-level tools, keeping each agent's schemas private.

    Only pass static functions here. Request state belongs in RunContext.deps.
    Toolsets can mutate Tool settings, and providers can edit nested JSON schemas.
    """
    template, data = _tool_template(function)
    schema = template.function_schema
    parameters, returns = json.loads(data)
    return Tool(
        function,
        function_schema=replace(
            schema,
            json_schema=parameters,
            return_schema=returns,
            positional_fields=list(schema.positional_fields),
        ),
        **options,
    )


@dataclass
class Deps:
    """What the tools need from the turn they are running in."""

    memory: dict[str, Any]  # session scope (mutated in place)
    user_memory: dict[str, Any]  # user scope (mutated in place)
    uses_syntax: bool = False
    memory_updates: list[tuple[str, str, Any]] = field(
        default_factory=list
    )  # (scope, key, value)
    finished: str | None = None  # set by `finish`; the summary the model gave
    # len(message history) when this turn started; anything after it belongs to this turn.
    history_len: int = 0
    # The turn opens the lesson or answers a learner's message, so nothing it asks is on screen
    # yet. A turn the host carried on may open with the control of a question the previous one
    # wrote, and a turn answering a submission may carry its feedback in the call alone.
    turn_starts_unasked: bool = False
    # The lesson's controls were handed over as parsed arguments rather than notation.
    parsed_controls: bool = False
    # Transient request guidance; never persisted as learner evidence or a grade.
    resuming_interaction: bool = False
    navigation_click: bool = False
    legacy_interact_args: bool = False
    authored_text: str = ""
    authored_answer_reference: str | None = None
    direction_answers: dict[str, str] = field(default_factory=dict)
    direction_inputs: dict[str, InteractionSpec] = field(default_factory=dict)
    direction_sections: dict[str, str] = field(default_factory=dict)
    feedback_contract: bool = False
    feedback_review: FeedbackReview | None = None
    hidden_feedback_responses: set[int] = field(default_factory=set)
    _hidden_feedback_objects: dict[int, ModelResponse] = field(
        default_factory=dict, init=False, repr=False
    )
    feedback_text_pending: bool = False
    feedback_text_delivered: bool = False
    delivered_chunks: list[str] = field(default_factory=list)
    feedback_prose_missing: bool = False
    stream_answer_feedback: bool = False
    feedback_response_displayed: bool = False
    # None outside repair; an empty tuple allows either next terminal tool.
    feedback_repair_tools: tuple[str, ...] | None = None
    feedback_repair_prose: bool = False
    feedback_repair_memory_targets: dict[int, tuple[str, str]] = field(
        default_factory=dict
    )
    feedback_repairs_remaining: int | None = None
    feedback_remember_writes: dict[str, tuple[tuple[str, str], ...]] = field(
        default_factory=dict
    )
    interrupted_feedback_response: ModelResponse | None = None
    # The host's answer to "can the learner be shown this question?": None if it can, otherwise
    # why not. See `Engine(interaction_check=)`.
    interaction_check: Callable[[InteractionSpec], str | None] | None = None
    # Each option of the script's own `?[...]` questions, as written -> as the grammar reads it,
    # when the script is in MarkdownFlow notation; see `_as_the_script_writes_it`.
    script_options: dict[str, str] = field(default_factory=dict)
    # Authored text-input questions, used only to repair an extra placeholder button.
    script_text_inputs: tuple[_Question, ...] = ()
    script_questions: tuple[_Question, ...] = ()
    # Resolved specs of earlier questions by tool call ID; history keeps the raw arguments.
    interaction_specs: Mapping[str, InteractionSpec] = field(default_factory=dict)
    translated_controls: bool = False
    literal_interaction_markup: frozenset[str] = frozenset()
    interaction_markup_pending: bool = False
    answered_control_copies: list[ModelResponse] = field(default_factory=list)
    # Set when the host's scripts pause only where their notation puts a button and this lesson's
    # script has none: navigation is then answered without asking the learner. See
    # `script_pauses` and `Engine(pauses_from_notation=)`.
    no_pauses: bool = False
    # None preserves a portable host's existing unrestricted memory contract.
    memory_keys: frozenset[str] | None = None
    memory_reserved_keys: frozenset[str] = frozenset()
    allowed_authored_question_keys: frozenset[str] = frozenset()
    memory_readonly_prefixes: tuple[str, ...] = ()
    memory_deleted_keys: frozenset[str] = frozenset()
    request_inputs: tuple[str, ...] = ()
    memory_current_inputs: tuple[str, ...] = ()
    memory_request_check: Callable[[str, str, str], Awaitable[bool]] | None = None
    # Match the initial prompt's exclusion of answers this lesson collects again.
    memory_recall_excluded_keys: frozenset[str] = frozenset()
    answer_hashes: dict[str, str] = field(default_factory=dict)
    memory_recall_blocked_keys: frozenset[str] = frozenset()
    # Original messages before request projection.
    exercise_history: tuple[Any, ...] = ()
    exercise_evidence: list[dict[str, Any]] | None = None  # Frozen within this run.
    exercise_read_offset: int | None = 0  # Next contiguous original-evidence page.
    exercise_report_totals: dict[str, int | None] | None = None

    def hide_feedback_response(self, response: ModelResponse) -> None:
        """Track withheld prose until a successful replacement actually supplies it."""
        if self.stream_answer_feedback and self.feedback_response_displayed:
            return  # The teaching already reached the learner; retain it in history.
        # SDK history projection can release the original response. Keep its ID
        # unique until this turn's Deps is discarded, including final projection.
        self._hidden_feedback_objects[id(response)] = response
        self.hidden_feedback_responses.add(id(response))
        if any(isinstance(p, TextPart) and p.content.strip() for p in response.parts):
            self.feedback_text_pending = True

    def accept_feedback_response(
        self, response: ModelResponse, review: FeedbackReview | None
    ) -> None:
        """Commit delivery state only after every tool succeeds or truly defers."""
        if review is not None:
            self.feedback_review = review
        if any(isinstance(p, TextPart) and p.content.strip() for p in response.parts):
            self.feedback_text_pending = False
            self.feedback_text_delivered = True


# The characters a backslash escapes inside `?[...]`, as MarkdownFlow's grammar has it.
_ESCAPABLE = "|/.]"


def recall_exclusions(deps: Deps) -> frozenset[str]:
    """Exclude unanswered or replaced answer copies and deleted historical replays."""
    answered = {
        key
        for key, digest in deps.answer_hashes.items()
        if isinstance(digest, str)
        and key in deps.memory
        and answer_fingerprint(deps.memory[key]) == digest
    }
    return (
        deps.memory_recall_excluded_keys.difference(answered)
        | deps.memory_recall_blocked_keys
    )


def _is_escape(text: str, index: int) -> bool:
    return (
        index + 1 < len(text) and text[index] == "\\" and text[index + 1] in _ESCAPABLE
    )


def _find_unescaped(text: str, needle: str, start: int = 0) -> int:
    # Most authored options are plain words. Only escapes and opaque
    # variable names require the grammar-aware walk.
    if needle not in text:
        return -1
    if "\\" not in text and "{{" not in text:
        return text.find(needle, start)
    index = start
    while index < len(text):
        if text.startswith("{{", index):
            marker = read_variable_marker(text, index)
            if marker is None:
                return -1
            index = marker.end
            continue
        if _is_escape(text, index):
            index += 2
            continue
        if text.startswith(needle, index):
            return index
        index += 1
    return -1


def _split_unescaped(text: str, separator: str) -> list[str]:
    if separator not in text:
        return [text]
    if "\\" not in text and "{{" not in text:
        return text.split(separator)
    parts: list[str] = []
    start = 0
    while (found := _find_unescaped(text, separator, start)) >= 0:
        parts.append(text[start:found])
        start = found + len(separator)
    parts.append(text[start:])
    return parts


def _split_on_single_pipe(text: str) -> list[str]:
    """Split on each unescaped `|` that is not part of a `||`, as the grammar does."""
    if "|" not in text:
        return [text]
    if "||" not in text and "\\" not in text and "{{" not in text:
        return text.split("|")
    parts: list[str] = []
    start = 0
    index = 0
    while index < len(text):
        if text.startswith("{{", index):
            marker = read_variable_marker(text, index)
            index = marker.end if marker is not None else len(text)
            continue
        if _is_escape(text, index):
            index += 2
            continue
        if text[index] == "|":
            if text.startswith("||", index):
                index += 2
                continue
            if index and text[index - 1] == "|" and not _is_escape(text, index - 1):
                index += 1
                continue
            parts.append(text[start:index])
            start = index + 1
        index += 1
    parts.append(text[start:])
    return parts


def _unescape(text: str) -> str:
    """Resolve the grammar's escapes in `text`, leaving every other backslash alone."""
    if "\\" not in text:
        return text
    out: list[str] = []
    index = 0
    while index < len(text):
        if text.startswith("{{", index):
            marker = read_variable_marker(text, index)
            end = marker.end if marker is not None else len(text)
            out.append(text[index:end])
            index = end
            continue
        if _is_escape(text, index):
            out.append(text[index + 1])
            index += 2
            continue
        out.append(text[index])
        index += 1
    return "".join(out)


def script_options(script_text: str) -> dict[str, str]:
    """Map every option of the script's `?[...]` questions, as written, to what it means.

    Split the way MarkdownFlow splits them: a leading question binding and a trailing `...`
    placeholder are not options, `||` separates the choices of a multiple choice and `|` those of
    a single one, and `//` separates what is shown from what is stored. Questions shown inside a
    code fence are examples, not questions. Both halves of `display//value` are entries of their
    own, since the model passes them separately.
    """
    options: dict[str, str] = {}
    for question in _script_questions(script_text):
        for choice in question.choices:
            for half in _choice_halves(choice):
                written = half.strip()
                if written:
                    options[written] = _unescape(written)
    return options


def script_pauses(script_text: str) -> int:
    """Count the places the script pauses the lesson: a `?[...]` that is a single button.

    One choice, no bound question and no text box -- `?[继续]`, `?[准备好了//continue]` --
    is how MarkdownFlow writes "wait here until the learner goes on". A 1.0 lesson pauses there
    and nowhere else.
    """
    return sum(
        1
        for question in _script_questions(script_text)
        if not question.variable
        and not question.text
        and len([c for c in question.choices if c.strip()]) == 1
    )


@dataclass
class _Question:
    """One `?[...]` of a script, split the way MarkdownFlow splits it."""

    variable: str | None
    text: bool
    choices: list[str]
    placeholder: str | None
    written_placeholder: str | None
    multi: bool
    preceding_line: str = ""


def _script_questions(script_text: str) -> list[_Question]:
    """Return the script's `?[...]` questions, in order.

    A `?[...]` inside literal Markdown (code, HTML, link resources, reference
    titles, math or autolinks) is an example of the notation, not a question.
    """
    return [question for _, _, question in _script_question_spans(script_text)]


def _script_question_spans(script_text: str) -> list[tuple[int, int, _Question]]:
    """Return each question with its source span, from the shared marker scanner."""
    if "?[" not in script_text:
        return []
    text = script_text
    questions: list[tuple[int, int, _Question]] = []
    lines = iter(text.splitlines(keepends=True))
    line = next(lines, "")
    line_start = 0
    preceding_line = ""
    for start, end_exclusive in script_markers(text).controls:
        while line and line_start + len(line) <= start:
            preceding_line = line.strip() or preceding_line
            line_start += len(line)
            line = next(lines, "")
        inline_prefix = line[
            max(0, start - line_start - _MEMORY_KEY_LIMIT) : start - line_start
        ]
        end = end_exclusive - 1
        raw = text[start + 2 : end]
        variable = read_interaction_variable(raw)
        name = variable.name if variable is not None else None
        body = raw[variable.end :].lstrip() if variable is not None else raw
        newline = min(
            (
                at
                for ending in ("\r", "\n")
                if (at := _find_unescaped(body, ending)) >= 0
            ),
            default=-1,
        )
        first_line = body[:newline] if newline >= 0 else body
        ellipsis = _find_unescaped(first_line, "...")
        if ellipsis >= 0:
            body = body[:ellipsis]
        # A single bar anywhere makes it single choice, with any `||` left inside an option;
        # otherwise `||` separates the choices of a multiple choice.
        choices = _split_on_single_pipe(body)
        multi = False
        if len(choices) == 1:
            choices = _split_unescaped(body, "||")
            multi = len(choices) > 1
        questions.append(
            (
                start,
                end_exclusive,
                _Question(
                    variable=name,
                    # A binding by itself is a text input with no hint, e.g. ?[{{goal}}].
                    text=ellipsis >= 0 or (name is not None and not body),
                    choices=choices,
                    placeholder=_unescape(first_line[ellipsis + 3 :].strip())
                    if ellipsis >= 0
                    else None,
                    written_placeholder=first_line[ellipsis + 3 :].strip()
                    if ellipsis >= 0
                    else None,
                    multi=multi,
                    preceding_line=inline_prefix.strip() or preceding_line,
                ),
            )
        )
    return questions


def _choice_halves(choice: str) -> list[str]:
    """Split `display//value` at its first separator, as the syntax parser does.

    Whatever follows belongs to the value: `Docs//https://example.org` stores the whole URL.
    """
    at = _find_unescaped(choice, "//")
    return [choice] if at < 0 else [choice[:at], choice[at + 2 :]]


def _arguments(
    variable: str | None,
    options: list[dict[str, str]],
    *,
    multi: bool,
    text: bool,
    placeholder: str | None,
) -> dict[str, Any]:
    if not options:
        kind = "text"
    elif text:
        kind = "multi_or_text" if multi else "single_or_text"
    else:
        kind = "multi" if multi else "single"
    # Lead text inputs with their question key. Some models stop copying
    # after the widget type when it comes first.
    arguments: dict[str, Any] = {}
    if variable:
        arguments["question"] = variable
    if options:
        arguments["options"] = options
    if text and placeholder:
        arguments["placeholder"] = placeholder
    arguments["type"] = kind
    return arguments


def _grammar_arguments(notation: str) -> dict[str, Any] | None:
    """Return the arguments the syntax parser reads from one `?[...]`, or None if it cannot."""
    try:
        parsed = InteractionParser().parse(notation)
    except ValueError:
        return None
    if "error" in parsed or "type" not in parsed:
        return None
    options = [
        {"display": button["display"]}
        if button["value"] == button["display"]
        else {"display": button["display"], "value": button["value"]}
        for button in parsed.get("buttons", [])
    ]
    return _arguments(
        parsed.get("variable"),
        options,
        multi=bool(parsed.get("is_multi_select")),
        text="question" in parsed,
        placeholder=parsed.get("question"),
    )


def control_arguments(question: _Question) -> dict[str, Any]:
    """Return the `interact` arguments one authored control stands for."""
    options: list[dict[str, str]] = []
    for choice in question.choices:
        if not choice.strip():
            continue
        halves = [_unescape(half.strip()) for half in _choice_halves(choice)]
        option = {"display": halves[0]}
        if len(halves) == 2 and halves[1] != halves[0]:
            option["value"] = halves[1]
        options.append(option)
    return _arguments(
        question.variable,
        options,
        multi=question.multi,
        text=question.text,
        placeholder=question.placeholder,
    )


def render_controls_as_arguments(
    script_text: str, *, verbatim: Sequence[tuple[int, int]] = ()
) -> str | None:
    """Replace each live `?[...]` with the parsed `interact` arguments it stands for.

    The host reads the notation, so the model copies ready arguments instead of interpreting
    separators, escapes and bindings itself. Transcribing them was where a flash-tier model
    went wrong: wrong arguments in 5 of 180 live conversations, none once they were handed
    over (DeepSeek V4.1 Flash, 2026-12-04). Notation shown as literal Markdown is left alone.

    Returns None when the host cannot stand behind every control, and the lesson then keeps
    its notation throughout: a control inside a `verbatim` span the model must reproduce, one
    whose options or placeholder contain legacy double-brace markers, or one this
    module's scanner and the syntax parser read differently.
    """
    out: list[str] = []
    at = 0
    for start, end, question in _script_question_spans(script_text):
        notation = script_text[start:end]
        binding = read_interaction_variable(notation[2:-1])
        arguments = control_arguments(question)
        if (
            any(begin < end and start < finish for begin, finish in verbatim)
            or "{{" in notation[2 + (binding.end if binding else 0) :]
            or arguments != _grammar_arguments(notation)
        ):
            return None
        # For choice controls, sorting puts the required options first and
        # type last without disturbing the order of choices in the array.
        payload = json.dumps(
            arguments, ensure_ascii=False, sort_keys="options" in arguments
        )
        out.extend((script_text[at:start], f"<control>{payload}</control>"))
        at = end
    out.append(script_text[at:])
    return "".join(out)


def script_text_inputs(script_text: str) -> tuple[_Question, ...]:
    """Read authored input hints; examples in code or comments are not questions."""
    return tuple(q for q in _script_questions(script_text) if q.placeholder)


def authored_interaction_questions(script_text: str) -> tuple[_Question, ...]:
    """Read the lesson's authored controls for new question-only tool calls."""
    return tuple(_script_questions(script_text))


def _authored_choice_values(question: _Question) -> list[str]:
    return [
        _unescape(_choice_halves(choice)[-1].strip())
        for choice in question.choices
        if choice.strip()
    ]


def _authored_controls_match(
    authored: _Question,
    kind: InteractionType,
    options: list[Option],
    placeholder: str | None,
    *,
    ignore_placeholder: bool = False,
) -> bool:
    choices = _authored_choice_values(authored)
    if choices != [option.stored for option in options]:
        return False
    hint_matches = ignore_placeholder or placeholder in (
        authored.placeholder,
        authored.written_placeholder,
    )
    if kind == "text":
        return authored.text and not choices and hint_matches
    if authored.text:
        return (
            kind == ("multi_or_text" if authored.multi else "single_or_text")
            and hint_matches
        )
    return kind == ("multi" if authored.multi else "single")


def _authored_binding(
    deps: Deps,
    kind: InteractionType,
    question: str,
    options: list[Option],
    placeholder: str | None,
    *,
    allow_different_hint: bool = False,
) -> tuple[set[str | None], bool]:
    matches = [
        item
        for item in deps.script_questions
        if _authored_controls_match(item, kind, options, placeholder)
    ]
    if not matches and (
        allow_different_hint
        or not (placeholder or "").strip()
        or deps.translated_controls
    ):
        # The input hint may change while its authored control shape stays the same.
        matches = [
            item
            for item in deps.script_questions
            if _authored_controls_match(
                item, kind, options, placeholder, ignore_placeholder=True
            )
        ]
    if options and (not matches or question):
        repaired = _restorable_text_inputs(deps, kind, options, placeholder)
        if not matches or any(
            question in (item.variable, item.preceding_line) for item in repaired
        ):
            matches.extend(repaired)
    exact = [item for item in matches if question and question == item.variable]
    preceding = [
        item for item in matches if question and question == item.preceding_line
    ]
    matches = exact or preceding or matches
    return {item.variable for item in matches}, bool(matches) and all(
        item.text for item in matches
    )


def _restorable_text_inputs(
    deps: Deps,
    kind: InteractionType,
    options: list[Option],
    placeholder: str | None,
    *,
    competitors: bool = False,
) -> list[_Question]:
    """Return authored mixed controls this call matches once its text input is restored.

    `competitors` finds every mixed control that could own these choices: one with an
    empty authored hint, and one whose hint the call sent translated or reworded. Such a
    control cannot repair a hint but still competes for a binding.
    """
    controls = (
        tuple(item for item in deps.script_questions if item.text)
        if competitors
        else deps.script_text_inputs
    )
    hint = None if competitors else placeholder
    return [
        item
        for item in controls
        if (
            candidate := _script_text_input_candidate(
                item, kind, options, hint, restore_missing_input=True
            )
        )
        is not None
        and (candidate[0] != kind or len(candidate[1]) < len(options))
    ]


# Short fragments can occur independently in a longer question or explanation.
_WORDING_FLOOR_CHARS = 6


def _binding_wording(text: str) -> str:
    """Normalize the question with the script grammar and collapse layout whitespace."""
    unescaped = _unescape(text).replace(r"\[", "[").replace(r"\]", "]")
    return " ".join(unescaped.split())


def _correction_wording(text: str) -> str:
    """Compare visible words across emphasis, inline code and paragraph breaks."""
    words = "".join(
        child.content
        for token in MarkdownIt().parse(text)
        if token.type == "inline"
        for child in token.children or ()
        if child.type in ("text", "code_inline")
    )
    return "".join(words.split())


def _wording_in_prose(candidates: set[str | None], prose: str) -> str | None:
    """Find the last authored stem before a call that omitted its question."""
    wordings = {w: _binding_wording(w) for w in candidates if w}
    written = _binding_wording(prose)
    ends = sorted(
        (written.rfind(read) + len(read), w)
        for w, read in wordings.items()
        if len(read) >= _WORDING_FLOOR_CHARS and read in written
    )
    if not ends or (len(ends) > 1 and ends[-1][0] == ends[-2][0]):
        return None
    return ends[-1][1]


def _competing_authored_wordings(
    deps: Deps, kind: InteractionType, options: list[Option], placeholder: str | None
) -> set[str | None]:
    return (
        {
            item.variable
            for item in _restorable_text_inputs(
                deps, kind, options, placeholder, competitors=True
            )
        }
        if options
        else set()
    )


def _explicit_authored_wording(
    deps: Deps,
    kind: InteractionType,
    question: str,
    options: list[Option],
    placeholder: str | None,
    candidates: set[str | None],
    competing: set[str | None],
) -> str | None:
    # Read the wording across the script before relying on control hints. A
    # copied stem, including one with a redo prefix, can name another binding.
    question_wording = _binding_wording(question)
    wordings = {
        item.variable: _binding_wording(item.variable)
        for item in deps.script_questions
        if item.variable
    }
    named = {key for key, wording in wordings.items() if wording == question_wording}
    if not named:
        named = {
            key
            for key, wording in wordings.items()
            if len(wording) >= _WORDING_FLOOR_CHARS and wording in question_wording
        }
    if not named and len(candidates) == 1:
        strict, _ = _authored_binding(deps, kind, question, options, placeholder)
        if strict == candidates:
            named = {key for key in strict if key}
    if len(named) != 1 or not named <= candidates:
        return None
    intended = next(iter(named))
    return intended if competing <= {intended} else None


def _prose_before_call(response: ModelResponse | None, call_id: str | None) -> str:
    """Return the text `response` wrote before its call `call_id`."""
    if response is None:
        return ""
    return "".join(_text_up_to([response], call_id))


def _sibling_wordings(
    deps: Deps,
    response: ModelResponse | None,
    call_id: str | None,
) -> set[str | None] | None:
    """Return the candidates the other `interact` calls of `response` already ask.

    Resolve ordinary siblings by the same rules as their calls. Generated
    siblings claim no authored binding. Return None if a binding is unclear.
    """
    if response is None:
        return set()
    asked: set[str | None] = set()
    for part in response.parts:
        if (
            not isinstance(part, ToolCallPart)
            or part.tool_name != "interact"
            or part.tool_call_id == call_id
        ):
            continue
        try:
            arguments = part.args_as_dict()
        except ValueError:
            continue
        if arguments.get("generated_control") is True:
            continue
        question = arguments.get("question")
        if not isinstance(question, str) or not question.strip():
            return None
        question = question.strip()
        raw_kind = arguments.get("type")
        if raw_kind not in (
            "single",
            "multi",
            "text",
            "single_or_text",
            "multi_or_text",
        ):
            return None
        kind = cast("InteractionType", raw_kind)
        placeholder = arguments.get("placeholder")
        if placeholder is not None and not isinstance(placeholder, str):
            return None
        try:
            options = [
                _as_the_script_writes_it(
                    Option.model_validate(option), deps.script_options
                )
                for option in arguments.get("options") or ()
            ]
        except (TypeError, ValidationError):
            return None
        candidates, _ = _authored_binding(
            deps, kind, question, options, placeholder, allow_different_hint=True
        )
        if not candidates or None in candidates:
            continue
        wording = (
            question
            if question in candidates
            else _explicit_authored_wording(
                deps,
                kind,
                question,
                options,
                placeholder,
                candidates,
                _competing_authored_wordings(deps, kind, options, placeholder),
            )
        )
        if wording is None:
            return None
        asked.add(wording)
    return asked


def _script_text_input_candidate(
    question: _Question,
    kind: InteractionType,
    options: list[Option],
    placeholder: str | None,
    *,
    restore_missing_input: bool = False,
) -> tuple[InteractionType, list[Option], str | None] | None:
    kinds = (
        ("multi", "multi_or_text")
        if question.multi
        else ("single", "single_or_text", "text")
    )
    if kind not in kinds:
        return None
    authored = _authored_choice_values(question)
    hint = question.placeholder or ""
    forms = {hint, question.written_placeholder or hint}
    extras = {
        marker + value
        for marker in ("", "...")
        for value in forms
        if marker + value not in authored
    }
    display_hints = {
        hint
        if option.display in forms or option.display.removeprefix("...") in forms
        else option.display.removeprefix("...")
        for option in options
        if option.stored in extras
    }
    if placeholder not in (None, "", *forms, *display_hints):
        return None
    mixed: InteractionType = "multi_or_text" if question.multi else "single_or_text"
    if [option.stored for option in options] == authored:
        if restore_missing_input and authored:
            return mixed, options, placeholder or hint
        return kind, options, placeholder
    remaining = [option for option in options if option.stored not in extras]
    if [option.stored for option in remaining] != authored or len(display_hints) != 1:
        return None
    # The duplicate's stable value identifies its display, including localized hints.
    restored_hint = next(iter(display_hints))
    if not restored_hint.strip():
        return None
    return mixed if authored else "text", remaining, restored_hint


def normalize_script_text_input(
    spec: InteractionSpec,
    questions: tuple[_Question, ...],
    *,
    restore_missing_input: bool = False,
) -> InteractionSpec:
    """Restore a missing text hint or remove its duplicate generated choice.

    The remaining stored values must be the author's exact ordered choices; display text
    may be translated. A hint stored as a real choice or a model-created value is kept.
    Match authored hints using the question's binding or stored memory key.
    Restore an entirely missing input only after the caller rules out a matching
    plain choice. Ambiguous questions and unrelated explicit placeholders stay unchanged.
    """
    if spec.generated_control:
        return spec
    question_key = spec.source_question or spec.variable
    authored_inputs = [
        q for q in questions if q.placeholder and q.variable == question_key
    ]
    if not restore_missing_input and any(
        not q.text
        and (
            q.variable == question_key
            or (
                spec.question_owns_memory and q.variable is None and not authored_inputs
            )
        )
        and _authored_controls_match(q, spec.type, spec.options, spec.placeholder)
        for q in questions
    ):
        return spec
    if spec.question_owns_memory and not authored_inputs:
        authored_inputs = [q for q in questions if q.placeholder and q.variable is None]
    if spec.type == "text" and not spec.options and not spec.placeholder:
        hints = {
            q.placeholder
            for q in authored_inputs
            if not any(c.strip() for c in q.choices)
            and (
                spec.question.strip() in (q.placeholder, q.written_placeholder)
                or (spec.question_owns_memory and q.variable is not None)
            )
        }
        if len(hints) == 1 and (hint := next(iter(hints))):
            return spec.model_copy(update={"placeholder": hint})
    candidates: dict[str, InteractionSpec] = {}
    for question in authored_inputs:
        control = _script_text_input_candidate(
            question,
            spec.type,
            spec.options,
            spec.placeholder,
            restore_missing_input=restore_missing_input,
        )
        if control is None:
            continue
        kind, options, placeholder = control
        candidate = spec.model_copy(
            update={"type": kind, "options": options, "placeholder": placeholder}
        )
        candidates[candidate.model_dump_json()] = candidate
    return next(iter(candidates.values())) if len(candidates) == 1 else spec


def restore_script_text_input(spec: InteractionSpec, script: str) -> InteractionSpec:
    """Recover the displayed text input when history only has raw tool arguments."""
    return normalize_script_text_input(spec, authored_interaction_questions(script))


def _as_the_script_writes_it(option: Option, written: dict[str, str]) -> Option:
    r"""Return a script's option as the script means it, without the escapes of its notation.

    Copying a question from the script, the model copies it character for character, escapes
    included: `a\|b` reached the learner as a button reading `a\|b`, where the author had
    written the option `a|b`. A field the model passed exactly as one of the script's options is
    written is read the way the grammar reads it, so the learner sees what a 1.0 lesson shows.

    Each field is judged on its own, and only against the script's own options: text the model
    already read correctly, text that merely appears in the script's prose or code, and a value
    the model made up are all left as it wrote them.
    """
    return Option(
        display=written.get(option.display, option.display),
        value=(
            written.get(option.value, option.value)
            if option.value is not None
            else None
        ),
    )


def _has_prose_before_call(ctx: RunContext[Deps]) -> bool:
    """Count only learner-visible text before this call, including earlier retries.

    A buffered host has not released the current response at tool validation
    time. Apply the stream filter at the same part and response boundaries.
    """
    current = current_tool_response(ctx)
    markup = InteractionMarkupFilter(ctx.deps.literal_interaction_markup)
    for msg in ctx.messages[ctx.deps.history_len :]:
        if (
            not isinstance(msg, ModelResponse)
            or id(msg) in ctx.deps.hidden_feedback_responses
        ):
            continue
        for part in msg.parts:
            if (
                msg is current
                and isinstance(part, ToolCallPart)
                and part.tool_call_id == ctx.tool_call_id
            ):
                return False
            if (
                isinstance(part, TextPart)
                and (markup.feed(part.content) + markup.settle()).strip()
            ):
                return True
        markup.flush()
    return False


def text_in_turn(ctx: RunContext[Deps]) -> int:
    """Non-whitespace characters of content the model produced so far in this turn.

    Whitespace does not count as content delivered to the learner.
    """
    return sum(
        sum(1 for ch in part.content if not ch.isspace())
        for msg in ctx.messages[ctx.deps.history_len :]
        if isinstance(msg, ModelResponse)
        for part in msg.parts
        if isinstance(part, TextPart)
    )


LESSON_OVER = (
    "The lesson is over: you called `finish`, so the learner is not asked anything more. Write "
    "nothing further."
)


# Like the host's `continue`, this tells a model to go on, and one that has delivered the whole
# script has nothing to go on with: told only to carry on, it wrote the entire lesson over again,
# on 3 of 21 pauses answered this way in local sweeps of the general-education course.
NO_PAUSE = (
    "No pause here: the script does not ask the learner to stop at this point, so they were not "
    "asked. Go straight on with the next part of the script: the first step you have not "
    "delivered yet. Do not repeat, summarise or restate anything you already delivered. If "
    "nothing in the script remains to be delivered, write nothing at all and call `finish`."
)


# Below this many visible characters, the same words before the same question are not taken as a
# loop: a short lead-in such as "好的。" can legitimately come before a question asked again.
_LOOP_FLOOR_CHARS = 40


def _visible(text: str) -> str:
    return "".join(text.split())


def _question(
    kind: str,
    prompt: str,
    variable: str | None,
    options: list[Option] | None,
    placeholder: str | None,
    written: dict[str, str],
) -> tuple[object, ...]:
    r"""Return everything that makes up the question an `interact` call puts to the learner.

    Its choices as the learner sees them: `a\|b` copied from a 1.0 script and `a|b` are one
    button (see `_as_the_script_writes_it`).
    """
    if written:
        options = [_as_the_script_writes_it(o, written) for o in options or []]
    return (
        kind,
        prompt.strip(),
        variable or None,
        tuple((o.display, o.value or None) for o in options or []),
        (placeholder or "").strip() or None,
    )


def _asked(call: ToolCallPart, written: dict[str, str]) -> tuple[object, ...] | None:
    """Return the question an earlier `interact` call put, or None if its arguments do not read."""
    args = call.args_as_dict()
    try:
        options = [Option.model_validate(o) for o in args.get("options") or []]
    except ValidationError:
        return None
    return _question(
        args.get("type"),
        args.get("question") or args.get("prompt") or "",
        args.get("variable"),
        options,
        args.get("placeholder"),
        {} if args.get("generated_control") is True else written,
    )


def _asked_forms(
    call: ToolCallPart,
    written: dict[str, str],
    specs: Mapping[str, InteractionSpec],
) -> tuple[tuple[object, ...], ...]:
    """Return an earlier call's question as sent and under the binding the host resolved."""
    asked = _asked(call, written)
    if asked is None:
        return ()
    spec = specs.get(call.tool_call_id or "")
    if spec is None or not spec.question_owns_memory:
        return (asked,)
    # The saved spec holds the control as shown: its binding and any restored hint. The
    # variable stays as sent, which the question-only comparison leaves empty.
    resolved = _question(
        spec.type,
        spec.question,
        asked[2],
        spec.options,
        spec.placeholder,
        {} if spec.generated_control else written,
    )
    return tuple(dict.fromkeys((asked, resolved)))


# Not a flat refusal: a script can ask again after a wrong answer, with the same correction
# each time. Put that way, it is said to this answer and so reads differently.
_REPEATED_QUESTION_RETRY = (
    "The learner has just answered this question, and you have written the same text "
    "as before and asked it again, word for word -- to the learner that is the lesson "
    "stuck in a loop. If their answer completes this step, do not ask again: go on with "
    "the next step of the script, or call `finish` if nothing in it remains. If the "
    "script has you ask again, first say what about this particular answer falls short, "
    "then ask."
)


def asks_the_answered_question_again(
    ctx: RunContext[Deps],
    kind: str,
    prompt: str,
    variable: str | None,
    options: list[Option] | None = None,
    placeholder: str | None = None,
    *,
    generated_control: bool = False,
) -> bool:
    """Whether this call repeats, word for word, the turn that asked a question just answered.

    Seen on the general-education course (2026-09-24): the learner named a book, and the model
    wrote the same paragraph and asked "which book?" again, with the same variable -- every answer
    after that got the identical paragraph and question, 14 times. A question put again after a
    wrong answer is not this: the model says something about the answer first, so the words
    before it differ.

    The questions just answered are all those the last asking response put: a response can ask
    several, and every one is answered before the model goes on. On both sides only the text
    written before the call counts: a response can go on writing after a call, and text between
    two calls came before the second one only.
    """
    messages = ctx.messages
    start = ctx.deps.history_len
    now = _visible("".join(_text_up_to(messages[start:], ctx.tool_call_id)))
    if len(now) < _LOOP_FLOOR_CHARS:
        return False
    written = ctx.deps.script_options
    question = _question(
        kind,
        prompt,
        variable,
        options,
        placeholder,
        {} if generated_control else written,
    )
    for index in range(min(start, len(messages)) - 1, -1, -1):
        msg = messages[index]
        if not isinstance(msg, ModelResponse):
            continue
        calls = [
            p
            for p in msg.parts
            if isinstance(p, ToolCallPart) and p.tool_name == "interact"
        ]
        for call in calls:
            prior = ctx.deps.interaction_specs.get(call.tool_call_id)
            if (
                prior is not None
                and prior.generated_control
                and not prior.question_owns_memory
                and _question(
                    prior.type,
                    prior.question,
                    None,
                    prior.options,
                    prior.placeholder,
                    {},
                )
                == question
                and (response := current_tool_response(ctx)) is not None
            ):
                # Raw history can repeat an identical lead-in before each rejected call.
                # Distinct prose anywhere in the turn still counts, including feedback.
                lead_in = _visible("".join(_text_up_to([response], ctx.tool_call_id)))
                before = _turn_text_before(messages, index, call.tool_call_id)
                if before == now or (
                    len(lead_in) >= _LOOP_FLOOR_CHARS
                    and lead_in in before
                    and not before.replace(lead_in, "")
                    and not now.replace(lead_in, "")
                ):
                    return True
        if not calls:
            continue
        matching = [
            call
            for call in calls
            if question in _asked_forms(call, written, ctx.deps.interaction_specs)
        ]
        return any(
            _turn_text_before(messages, index, call.tool_call_id) == now
            for call in matching
        )
    return False


def _copies_only_this_control(
    response: ModelResponse, spec: InteractionSpec, questions: tuple[_Question, ...]
) -> bool:
    """Recognize an exact copy of an answered control beside its real tool call."""
    if (
        sum(
            isinstance(p, ToolCallPart) and p.tool_name in ("interact", "finish")
            for p in response.parts
        )
        != 1
    ):
        return False
    text = "".join(p.content for p in response.parts if isinstance(p, TextPart)).strip()
    if not (text.startswith("<control>") and text.endswith("</control>")):
        return False
    try:
        copied = json.loads(text[len("<control>") : -len("</control>")])
    except (ValueError, RecursionError):
        return False
    shown = spec.model_dump(
        include={"type", "question", "options", "placeholder"},
        exclude_none=True,
        exclude_defaults=True,
    )
    if copied == shown:
        return True
    # An unbound tag omits the question supplied by the model. Only a
    # unique authored match can identify it without that wording.
    shown.pop("question", None)
    return copied == shown and [
        control_arguments(q)
        for q in questions
        if _authored_controls_match(q, spec.type, spec.options, spec.placeholder)
    ] == [copied]


def _has_unanswered_markup(ctx: RunContext[Deps]) -> bool:
    """Keep unrelated printed controls pending across feedback retries."""
    return any(
        contains_interaction_markup(
            "".join(p.content for p in msg.parts if isinstance(p, TextPart)),
            ctx.deps.literal_interaction_markup,
        )
        for msg in ctx.messages[ctx.deps.history_len :]
        if isinstance(msg, ModelResponse)
        and not any(msg is copy for copy in ctx.deps.answered_control_copies)
    )


def asks_the_answered_question_in_silence(
    ctx: RunContext[Deps],
    spec: InteractionSpec,
) -> bool:
    """Whether this call puts the question just answered again, with nothing said first.

    Seen in live runs (DeepSeek V4.1 Flash, 2026-12-04): after the learner answered a text
    question, the model's whole response was the same `interact` call again, carrying its
    feedback on the answer as an argument -- 3 of 5 runs of one lesson with controls handed
    over pre-parsed, 2 of 10 without. `asks_the_answered_question_again` needs text to compare
    and so lets this through. To the learner the control simply reappears.
    """
    # A host continuation may supply the control for a question already
    # asked in the preceding turn, after the learner received feedback.
    if not ctx.deps.resuming_interaction:
        return False
    messages = ctx.messages
    start = ctx.deps.history_len
    if _has_prose_before_call(ctx):
        return False
    written = ctx.deps.script_options
    # The resolved spec already has its displayed options and any restored input hint.
    question = _question(
        spec.type, spec.question, None, spec.options, spec.placeholder, {}
    )
    for index in range(min(start, len(messages)) - 1, -1, -1):
        msg = messages[index]
        if not isinstance(msg, ModelResponse):
            continue
        asked = {
            p.tool_call_id
            for p in msg.parts
            if isinstance(p, ToolCallPart)
            and p.tool_name == "interact"
            and question in _asked_forms(p, written, ctx.deps.interaction_specs)
        }
        if not asked and not any(
            isinstance(p, ToolCallPart) and p.tool_name == "interact" for p in msg.parts
        ):
            continue
        return any(
            isinstance(p, ToolReturnPart) and p.tool_call_id in asked
            for later in messages[start:]
            if isinstance(later, ModelRequest)
            for p in later.parts
        )
    return False


def _text_up_to(messages: Sequence[ModelMessage], call_id: str | None) -> list[str]:
    """Return the model's text in `messages`, stopping at the call `call_id` if they hold it."""
    current = _response_for_call(messages, call_id)
    parts: list[str] = []
    for msg in messages:
        if not isinstance(msg, ModelResponse):
            continue
        for part in msg.parts:
            if (
                msg is current
                and isinstance(part, ToolCallPart)
                and part.tool_call_id == call_id
            ):
                return parts
            if isinstance(part, TextPart):
                parts.append(part.content)
    return parts


def _turn_text_before(messages: list, index: int, call_id: str) -> str:
    """Return the model's text in the turn that asked the call `call_id`, up to that call.

    `index` is the response holding the call. A turn begins with the learner's message or an
    answer to a question, so the text is collected back to the request that carried one.
    """
    begin = 0
    for i in range(index, -1, -1):
        msg = messages[i]
        if isinstance(msg, ModelRequest) and any(
            isinstance(p, UserPromptPart)
            or (isinstance(p, ToolReturnPart) and p.tool_name == "interact")
            for p in msg.parts
        ):
            begin = i + 1
            break
    return _visible("".join(_text_up_to(messages[begin : index + 1], call_id)))


def current_tool_response(ctx: RunContext[Deps]) -> ModelResponse | None:
    """Find the complete response containing this tool, including concurrent siblings."""
    return _response_for_call(ctx.messages, ctx.tool_call_id)


def _response_for_call(
    messages: Sequence[ModelMessage], call_id: str | None
) -> ModelResponse | None:
    """Use the latest matching response because a retry can reuse a rejected call's ID."""
    return next(
        (
            m
            for m in reversed(messages)
            if isinstance(m, ModelResponse)
            and any(
                isinstance(p, ToolCallPart) and p.tool_call_id == call_id
                for p in m.parts
            )
        ),
        None,
    )


def validate_direction_call(
    ctx: RunContext[Deps], *_args: object, **_kwargs: object
) -> None:
    """Reject mixed direction calls before any built-in tool can change state."""
    response = current_tool_response(ctx)
    if (
        response is not None
        and any(
            isinstance(p, ToolCallPart) and has_direction(p) for p in response.parts
        )
        and sum(isinstance(p, ToolCallPart) for p in response.parts) != 1
    ):
        message = "structured direction must be the sole tool call in its response"
        raise ModelRetry(message)
    if response is not None and ctx.deps.feedback_contract:
        problem, _ = feedback_response_problem(ctx.deps, response)
        if problem:
            ctx.deps.hide_feedback_response(response)
            if not ctx.deps.stream_answer_feedback:
                problem += "; correct the whole response before any display"
            raise ModelRetry(problem)


def feedback_response_problem(
    deps: Deps, response: ModelResponse
) -> tuple[str | None, FeedbackReview | None]:
    """Gate visible feedback and terminal tools, without making semantic judgments."""
    if not deps.feedback_contract or not deps.direction_sections:
        return None, None
    calls = [p for p in response.parts if isinstance(p, ToolCallPart)]
    reviews = []
    for call in calls:
        try:
            value = feedback_arguments(call).get("review")
            if value is not None:
                reviews.append(FeedbackReview.model_validate(value))
        except (TypeError, ValueError):
            return "invalid feedback branch declaration", None
    # Schema-required sibling declarations must represent one identical decision.
    if reviews and any(review != reviews[0] for review in reviews[1:]):
        return "declare one feedback branch for this response", None
    if any(has_direction(call) for call in calls):
        if reviews or deps.feedback_review is not None:
            return (
                "checking direction cannot be mixed with an ordinary feedback branch",
                None,
            )
        # interact validates the structured evidence and control.
        return None, None
    delivery_problem = None
    if (
        not deps.stream_answer_feedback
        and deps.feedback_text_pending
        and any(call.tool_name in ("interact", "finish") for call in calls)
        and not any(
            isinstance(p, TextPart) and p.content.strip() for p in response.parts
        )
    ):
        delivery_problem = (
            "Earlier feedback prose was not displayed. Regenerate complete authored "
            "feedback as content with its valid tool/branch before pausing or finishing; "
            "a replacement control or internal review reason alone cannot deliver it. "
            "Do not restore rejected prose verbatim or skip the author's stage"
        )
    review = None
    if reviews:
        review = reviews[0]
        if problem := review.problem(
            deps.direction_answers, deps.direction_sections, deps.authored_text
        ):
            if review.answer_id not in deps.direction_sections:
                problem += "; supported answer_id values: " + json.dumps(
                    sorted(deps.direction_sections)
                )
            return "; ".join(p for p in (problem, delivery_problem) if p), None
        if deps.feedback_review is not None and review != deps.feedback_review:
            return (
                "do not change an already displayed feedback branch in this turn",
                None,
            )
    if delivery_problem:
        return delivery_problem, None
    if (
        deps.feedback_review is None
        and (
            any(call.tool_name in ("interact", "finish") for call in calls)
            or (
                not deps.stream_answer_feedback
                and any(
                    isinstance(p, TextPart) and p.content.strip()
                    for p in response.parts
                )
            )
        )
        and review is None
    ):
        return (
            "Declare the feedback branch in interact/finish.feedback: a checking direction object "
            "for authored correction; otherwise an ordinary review object with "
            "the actual answer_id, phase accepted/clarification/authored_help, exact "
            "submission_quote and internal reason. authored_help also requires exact "
            "current rule_quote permitting that help now. Do not skip the author's stage. "
            "A read-only lookup without free content can precede the declaration",
            None,
        )
    selected = review or deps.feedback_review
    if (
        not deps.stream_answer_feedback
        and selected is not None
        and selected.phase == "accepted"
        and any(call.tool_name in ("interact", "finish") for call in calls)
        and not deps.feedback_text_delivered
        and not any(
            isinstance(p, TextPart) and p.content.strip() for p in response.parts
        )
        and not selected.rule_quote
    ):
        return (
            "Accepted feedback needs the author's confirmation and explanation as content "
            "before navigation or finish; an internal reason or control prompt is not "
            "teaching. For explicitly authored control-only acceptance, supply its exact "
            "rule_quote and explain that exception in reason. Otherwise deliver the "
            "authored feedback with the valid branch and tool in this response",
            None,
        )
    return None, review


async def interact(
    ctx: RunContext[Deps],
    type: InteractionType,  # noqa: A002 - the model sends this name; it is the tool's contract
    question: str | None = None,
    options: list[Option] | None = None,
    placeholder: str | None = None,
    generated_control: bool = False,
    direction: DirectionFeedback | None = None,
    review: FeedbackReview | None = None,
    feedback: DirectionFeedback | FeedbackReview | None = None,
    *,
    display_question: str | None = None,
    prompt: str | None = None,
    variable: str | None = None,
) -> str:
    """Show an interaction to the learner and wait for the answer.

    `single`: exactly one choice. `multi`: several choices. `text`: free text only.
    `single_or_text` / `multi_or_text`: choices plus a text box for the learner's own answer.
    For a pause the script asks for without a question, use `single` with exactly one option
    and omit `question`. Give the option a label. Pause only where the script asks you to wait,
    and present any preceding teaching before the button.
    For an ordinary answer interaction, ask the learner-facing question in visible prose first.
    With a nonempty leading `{{...}}` binding, ask that exact question and set
    `question` to the text inside the braces, trimming only outer whitespace.
    Without a binding, use the full question from prose for an answer control and omit
    `question` for other controls. Decide whether the control collects an answer from
    its purpose in the script. When localizing a bound question, use
    `display_question` for the translation you presented. An accepted submission to a control
    with a nonempty `question` is stored under that value.
    Set `generated_control=true` only for a new answer control you created as a follow-up. Leave
    it false for any control from the script, even when you formulate the question yourself.
    Give `options` for every type except `text`.
    The learner's answer is returned as the tool result; then continue the script.
    Before personal feedback and the next interaction, cite the original submission
    supporting each claimed misconception. A quoted denial of prior storage does not
    establish confusion about disk files; present an unsupported authored distinction
    generally, never as "your earlier mistake". Describe omissions without inventing
    beliefs, habits or causes. Apply this after corrections as well as wrong answers.
    Judge coverage by the authored acceptance rule and the full submitted meaning:
    do not ask again for a point already supplied through equivalent wording or
    concrete examples. A missing category label alone is not a missing concept.
    For corrections, apply the current hint stage and aspect limit from the author
    across content and every interaction field. A one-aspect hint must not expose
    other gaps in the question, options or placeholder. Ask for the authored correction,
    not every internally identified gap; do not supply a complete answer when the
    author calls for a graduated hint. Do not impose these limits when not authored.
    When complete-answer disclosure is forbidden, a worked answer or an ordered
    answer checklist followed by "try again" still violates that limit. Keep
    direction-only hints about what to examine rather than what answer to copy.
    At an authored checking-direction stage, leave the guiding question unanswered:
    briefly identify the issue and follow the authored aspect and question limits.
    Ask one bounded question only when the author limits the turn to one aspect or
    one question. Preserve authored multiplicity when several are permitted or
    required; do not invent a one-question limit when no count is authored. Then
    wait without worked reasoning or several explanatory paragraphs. Later steps or examples
    require the author's next help stage; reporting prior knowledge help as a
    hint does not itself authorize skipping a correction stage. Follow explicit
    author rules that permit immediate explanation or a different progression.
    Do not replace an unanswered navigation with the following question's input. If the
    author puts navigation after answer feedback/explanation, call this tool for that
    navigation alone and wait; only its returned selection permits the following step.
    Do not include the following question in the same response as that explanation.
    When no intervening navigation is authored, follow the author's next step normally.

    For an authored checking-direction correction of a uniquely anchored text input
    with an authored aspect/question count, write the complete feedback and ask
    the unanswered question in visible prose first. Send `direction` in this call. Copy
    `answer_id` from the returned interaction, `rule_quote` from the author's stage
    rule, and each criterion from the current authored section. Select only the
    genuinely unmatched focus or focuses allowed now. Copy the authored aspect
    positive limit; null is invalid. Never invent or relax it. Each focus
    has an internal observed issue. Keep all details of one explicitly prescribed
    judgment together. Do not add independent checks, worked reasoning or other gaps.
    Quote actual submitted evidence for a contradiction and use null for an omission.
    `accepted_quotes` contains unique exact correct answer excerpts or [].
    These fields are internal evidence only. Write any authored acknowledgement
    in the prose yourself. Use type `text`, the original authored placeholder and `generated_control=false`.
    Set `question` to the new question you asked, even for a bound source input.
    Do not send another tool in this response. This collects the correction without
    a planning request. For passing answers, later authored help, navigation,
    clarification, stages without an authored count, multiple questions within one
    aspect, or an input without an
    exact authored anchor, omit `direction`
    and follow the ordinary authored behavior.
    When the host requires an explicit feedback branch for supported returned
    text, ordinary feedback attaches `review` here or to its first existing read,
    memory or finish call. A direction uses `direction` alone. Follow the host's
    source/phase instructions without an additional planning request.
    """
    if ctx.deps.finished is not None:
        # Nothing is asked once the lesson is over; see the `finished` branch of `run_turn`.
        return LESSON_OVER
    if feedback is not None:
        if direction is not None or review is not None:
            message = "Use feedback without legacy direction/review fields"
            raise ModelRetry(message)
        if isinstance(feedback, DirectionFeedback):
            direction = feedback
        else:
            review = feedback
    validate_direction_call(ctx, review=review)
    response = current_tool_response(ctx)
    if (
        prompt is not None or variable is not None
    ) and not ctx.deps.legacy_interact_args:
        message = "Use question for the full learner-facing question. The former prompt and variable fields are no longer accepted."
        raise ModelRetry(message)
    legacy_call = prompt is not None
    sent_question: str | None = None
    if direction is not None and not legacy_call:
        # A correction owns its new question but reuses the original input hint.
        display_question = None
        corrected = ctx.deps.direction_inputs.get(direction.answer_id)
        if corrected is not None:
            placeholder = corrected.placeholder
    source_question = None
    owns_memory = False
    binding_error: str | None = None
    restore_missing_input = False
    authored_questions: set[str | None] = set()
    if legacy_call:
        question = prompt or ""
        if variable is not None and not variable.strip():
            variable = None
        if variable is not None:
            normalized_variable = normalize_variable_name(variable)
            if normalized_variable is None:
                message = "Use a nonblank memory key without control characters or a closing brace pair."
                raise ModelRetry(message)
            variable = normalized_variable
        if variable and variable.startswith(ctx.deps.memory_readonly_prefixes):
            message = "This key is a read-only reference. Ask a question local to this course."
            raise ModelRetry(message)
        if ctx.deps.memory_keys is not None and variable not in ctx.deps.memory_keys:
            variable = None
    else:
        question = (question or "").strip()
        if (
            ctx.deps.parsed_controls
            and ctx.deps.script_questions
            and not generated_control
            and direction is None
            and type != "text"
            and not options
        ):
            # A type-only call also lacks a question. Ask for the whole
            # object at once, before binding validation asks just for a key.
            message = (
                "This choice control is missing its options. Send the entire current "
                "control in one interact call, including every option in order, "
                "the question and input hint when supplied, and any required feedback."
            )
            raise ModelRetry(message)
        normalized_options = [
            _as_the_script_writes_it(option, ctx.deps.script_options)
            for option in options or []
        ]
        if generated_control:
            if direction is not None or any(
                question == control.variable for control in ctx.deps.script_questions
            ):
                message = "Use generated_control only for a new answer control without an authored binding."
                raise ModelRetry(message)
        else:
            authored_questions, restore_missing_input = _authored_binding(
                ctx.deps,
                type,
                question,
                normalized_options,
                placeholder,
                allow_different_hint=True,
            )
        competing: set[str | None] = set()
        if (
            direction is None
            and authored_questions
            and None not in authored_questions
            and question not in authored_questions
        ):
            # Account for a mixed input that could own a choice-only call before adopting it.
            competing = _competing_authored_wordings(
                ctx.deps, type, normalized_options, placeholder
            )
            if question:
                intended = _explicit_authored_wording(
                    ctx.deps,
                    type,
                    question,
                    normalized_options,
                    placeholder,
                    authored_questions,
                    competing,
                )
            else:
                taken = _sibling_wordings(ctx.deps, response, ctx.tool_call_id)
                intended = (
                    _wording_in_prose(
                        authored_questions - taken,
                        _prose_before_call(response, ctx.tool_call_id),
                    )
                    if taken is not None
                    else None
                )
            if intended is not None and competing <= {intended}:
                # Preserve the model's wording for the rendered translation and repeat guard.
                if (
                    question
                    and ctx.deps.translated_controls
                    and display_question is None
                    and len(question.splitlines()) == 1
                ):
                    display_question = question
                sent_question = question
                question = intended
                authored_questions, restore_missing_input = _authored_binding(
                    ctx.deps,
                    type,
                    question,
                    normalized_options,
                    placeholder,
                    allow_different_hint=True,
                )
        if (
            direction is None
            and authored_questions
            and None not in authored_questions
            and question not in authored_questions
        ):
            # Name the competing mixed controls too, so the choice is not steered to a twin.
            authored_wordings = sorted(
                wording
                for wording in authored_questions | competing
                if wording is not None
            )
            message = (
                "Set question to the exact text of the intended authored question from these matching controls: "
                + json.dumps(authored_wordings, ensure_ascii=False)
            )
            binding_error = message
        if (
            binding_error is None
            and not question
            and (
                type in ("text", "single_or_text", "multi_or_text")
                or restore_missing_input
                or generated_control
                or direction is not None
            )
        ):
            binding_error = "Provide the complete question for this answer control."
        recovered_question = (
            _retry_fallback_question(
                ctx, response, question, display_question, placeholder
            )
            if direction is None
            and response is not None
            and binding_error is not None
            and 0 < ctx.max_retries <= ctx.retry
            else None
        )
        if recovered_question is not None:
            question = recovered_question
            if authored_questions:
                options = normalized_options
            if restored := _authored_fallback_input(
                ctx.deps,
                authored_questions,
                type,
                normalized_options,
                placeholder,
                restore_missing_input=restore_missing_input,
            ):
                type, options, placeholder = restored  # noqa: A001
            display_question = None
            generated_control = True
            authored_questions, restore_missing_input = set(), False
        elif binding_error is not None:
            raise ModelRetry(binding_error)
        # The answer still goes back to the model. An unresolved binding must not store it.
        owns_memory = bool(question) and recovered_question is None
        variable = question if owns_memory else None
        if question:
            if (
                normalize_variable_name(question) is None
                or len(question) > _MEMORY_KEY_LIMIT
            ):
                message = "Provide the complete question on one line, using 1 to 255 characters without a closing brace pair."
                raise ModelRetry(message)
            trusted_question = (
                direction is None
                and not generated_control
                and question in ctx.deps.allowed_authored_question_keys
                and question
                in _authored_binding(
                    ctx.deps, type, question, normalized_options, placeholder
                )[0]
            )
            if question.startswith(ctx.deps.memory_readonly_prefixes) or (
                not trusted_question
                and (
                    question.startswith("sys_")
                    or question in ctx.deps.memory_reserved_keys
                )
            ):
                message = "Ask a learner-facing question without using a reserved or read-only memory key as its wording."
                raise ModelRetry(message)
            if (
                direction is not None or question not in authored_questions
            ) and contains_interaction_markup(
                question, ctx.deps.literal_interaction_markup
            ):
                message = "Provide only the question in question. Send answer controls through the tool's other fields."
                raise ModelRetry(message)
        if direction is not None and (
            previous := ctx.deps.direction_inputs.get(direction.answer_id)
        ):
            source_question = previous.source_question or previous.variable
            if question in (source_question, previous.variable, previous.question):
                if ctx.deps.parsed_controls and ctx.deps.feedback_contract:
                    message = (
                        "Check which feedback the author requested. For an ordinary "
                        "retry of the same answer, use authored_help with its exact "
                        "rule and keep the original question key. For a structured "
                        "direction, use the new guiding question from prose, distinct "
                        "from the original and previous questions."
                    )
                else:
                    message = "Use the new correction question from your prose as question, distinct from the original and previous questions."
                raise ModelRetry(message)
    if any(
        asks_the_answered_question_again(
            ctx,
            type,
            wording,
            variable if legacy_call else None,
            options,
            placeholder,
            generated_control=generated_control and not legacy_call,
        )
        # Earlier calls are compared as the model wrote them, so an adopted binding is
        # also checked under the wording the model actually sent.
        for wording in dict.fromkeys((question, sent_question or question))
    ):
        raise ModelRetry(_REPEATED_QUESTION_RETRY)
    if ctx.deps.script_options and (legacy_call or not generated_control):
        options = [
            _as_the_script_writes_it(o, ctx.deps.script_options) for o in options or []
        ]
    localized_binding = (
        ctx.deps.translated_controls
        and direction is None
        and question in authored_questions
    )
    if display_question is not None:
        display_question = display_question.strip()
        if not localized_binding or len(display_question.splitlines()) != 1:
            # The field only changes the label shown on the control; the answer key stays
            # `question`. Rejecting a misplaced one spent the single feedback repair and
            # interrupted the lesson, while dropping it at worst shows the authored wording.
            display_question = None
    spec = InteractionSpec(
        type=type,
        question=question,
        display_question=display_question,
        options=options or [],
        variable=variable,
        placeholder=placeholder,
        question_owns_memory=owns_memory,
        generated_control=generated_control and not legacy_call,
        structured_correction=direction is not None,
        source_question=source_question,
    )
    if legacy_call or owns_memory:
        spec = normalize_script_text_input(
            spec,
            ctx.deps.script_questions,
            restore_missing_input=restore_missing_input,
        )
        restored = (spec.type, spec.options, spec.placeholder) != (
            type,
            options or [],
            placeholder,
        )
        # The control as shown, with any authored hint restored, is compared too: a repeat
        # that omits a hint the earlier question showed is still the same question.
        if (
            restored
            and not legacy_call
            and asks_the_answered_question_again(
                ctx,
                spec.type,
                spec.question,
                None,
                spec.options,
                spec.placeholder,
                generated_control=spec.generated_control,
            )
        ):
            raise ModelRetry(_REPEATED_QUESTION_RETRY)
    # A streamed answer can run out of feedback repairs before the tool
    # exhausts its own retries, including after an earlier unrelated repair.
    last_attempt = (
        ctx.retry >= ctx.max_retries or ctx.deps.feedback_repairs_remaining == 0
    )
    can_retry_silent_control = (
        not legacy_call
        and direction is None
        and (spec.question or spec.can_store_answer)
        and not last_attempt
    )
    if can_retry_silent_control and asks_the_answered_question_in_silence(ctx, spec):
        # A copy of the control just answered leaves no new question pending.
        # Any different printed control still requires an actual interaction.
        if response is not None and _copies_only_this_control(
            response, spec, ctx.deps.script_questions
        ):
            ctx.deps.answered_control_copies.append(response)
        ctx.deps.interaction_markup_pending = _has_unanswered_markup(ctx)
        # The retry needs new feedback, even for an ordinary authored hint.
        # Tool-only repairs would suppress the very prose requested here.
        ctx.deps.feedback_prose_missing = True
        msg = (
            "The learner has just answered this question, and you called it again without "
            "writing anything -- to the learner the same control reappears with no response to "
            "their answer. A control is called once, where the lesson reaches it. If their "
            "answer completes this step, do not ask again: write the feedback the script calls "
            "for and go on with the next step, or call `finish` if nothing in the script "
            "remains. If the script has you ask again, first say what about this particular "
            "answer falls short, then ask."
        )
        raise ModelRetry(msg)
    if (
        can_retry_silent_control
        and ctx.deps.parsed_controls
        and (
            ctx.deps.navigation_click
            or (ctx.deps.turn_starts_unasked and not ctx.deps.resuming_interaction)
        )
        and ctx.deps.feedback_repair_tools is None
        and not _has_prose_before_call(ctx)
    ):
        # Nothing has been shown in this turn, so asking again repeats nothing on screen --
        # unlike a retry over a question missing from prose that was already streamed.
        # Seen live with controls handed over pre-parsed (DeepSeek V4.1 Flash, 2026-12-11):
        # 6 of 10 runs of one lesson opened with the call alone and skipped its teaching.
        msg = (
            "You called `interact` without writing anything in this turn. The learner sees "
            "only your content and the controls, never the tool's arguments, so this control "
            "would appear with no question and without the teaching the script puts before "
            "it. Deliver that part of the script as content, ask the question as its closing "
            "sentence, then call `interact` again with the same controls. If you omitted "
            "the question, supply it in `question`."
        )
        raise ModelRetry(msg)
    if (
        spec.type == "single"
        and len(spec.options) == 1
        and not spec.question.strip()
        and not spec.variable
        and not ctx.deps.interaction_markup_pending
    ):
        if text_in_turn(ctx) == 0:
            authored_pause = None in authored_questions
            if legacy_call:
                authored_pause = any(
                    control.variable is None
                    and _authored_controls_match(
                        control, spec.type, spec.options, spec.placeholder
                    )
                    for control in ctx.deps.script_questions
                )
            if not authored_pause:
                if ctx.deps.stream_answer_feedback:
                    message = "Use the next authored interaction or finish instead of adding a continue control."
                    raise ModelRetry(message)
                msg = (
                    "You asked the learner to continue without presenting anything in this turn. "
                    "Deliver the next part of the script as content first, then pause where the "
                    "script asks the learner to wait."
                )
                raise ModelRetry(msg)
        if ctx.deps.no_pauses:
            # Carry on in the same turn when the lesson has no authored pause. Leave a repaired
            # interaction deferred so only the learner can answer a control first written as text.
            return NO_PAUSE
    if direction is not None:
        problem = direction.problem(ctx.deps.authored_text, ctx.deps.direction_answers)
        if direction.answer_id not in ctx.deps.direction_sections:
            problem = (
                "direction.answer_id must name an interaction returned in this turn; "
                "supported answer_id values: "
                + json.dumps(sorted(ctx.deps.direction_sections))
            )
        section = ctx.deps.direction_sections.get(direction.answer_id)
        previous = ctx.deps.direction_inputs.get(direction.answer_id)
        if not problem and (
            section is None
            or not all(quoted_in(f.criterion_quote, section) for f in direction.focuses)
        ):
            problem = "direction criteria require the exact current authored section"
        if not problem and (
            previous is None
            or spec.type != "text"
            or spec.placeholder != previous.placeholder
        ):
            problem = "direction requires the original text input placeholder"
        if (
            not problem
            and previous is not None
            and legacy_call
            and (spec.question != "" or spec.variable != previous.variable)
        ):
            problem = (
                "direction requires an empty prompt and the original text input binding"
            )
        if not problem and (
            response is None
            or sum(isinstance(p, ToolCallPart) for p in response.parts) != 1
        ):
            problem = "direction must be the sole tool call in its response"
        if not problem:
            # A tool-only repair can bind a question already streamed. Buffered
            # retries must instead supply the whole correction again.
            prose = (
                "".join(ctx.deps.delivered_chunks)
                if ctx.deps.stream_answer_feedback
                else _prose_before_call(response, ctx.tool_call_id)
            )
            if not prose.strip() or contains_interaction_markup(
                prose, ctx.deps.literal_interaction_markup
            ):
                problem = "Write the complete correction and ask the question in visible prose before calling interact"
            elif not legacy_call:
                wording = _correction_wording(spec.question)
                if not wording or wording not in _correction_wording(prose):
                    ctx.deps.feedback_prose_missing = True
                    problem = "The correction question must match the question asked in visible prose."
                    if ctx.deps.stream_answer_feedback:
                        # Keep a bounded copy source near the retry, even after tool-only attempts.
                        tail = json.dumps(prose[-512:], ensure_ascii=False)
                        problem += (
                            f" End of your delivered prose (reference only): {tail}"
                        )
        if problem:
            if not ctx.deps.stream_answer_feedback:
                problem += "; correct the whole call before anything is displayed"
            raise ModelRetry(problem)
    problem = ctx.deps.interaction_check(spec) if ctx.deps.interaction_check else None
    if problem:
        # Deferred, the question would wait for an answer the learner has no controls to give.
        # Sent back instead, it is asked again in a form the host can show.
        msg = (
            f"The learner cannot be shown this question: {problem}. Call `interact` again "
            "with the same question. For a bound answer, preserve the exact authored question "
            "in `question`. Keep each option on one line with nonempty text and its original meaning."
        )
        raise ModelRetry(msg)
    ctx.deps.interaction_markup_pending = False
    raise CallDeferred(metadata=spec.model_dump(mode="json"))


def _authored_fallback_input(
    deps: Deps,
    authored_questions: set[str | None],
    kind: InteractionType,
    options: list[Option],
    placeholder: str | None,
    *,
    restore_missing_input: bool,
) -> tuple[InteractionType, list[Option], str | None] | None:
    """Return the authored input a last-attempt call left out, when its matches agree on one.

    A choice keeps the free-text input of a mixed control; a text input with no hint takes the
    authored one. An explicit hint of the call's own is kept.
    """
    matches = [q for q in deps.script_questions if q.variable in authored_questions]
    restored: list[tuple[InteractionType, list[Option], str | None]] = []
    for item in matches:
        control = (
            _script_text_input_candidate(
                item, kind, options, placeholder, restore_missing_input=True
            )
            if restore_missing_input
            else None
        )
        if (
            (control is None or not control[2])
            and kind == "text"
            and not options
            and not placeholder
            and item.placeholder
            and not any(c.strip() for c in item.choices)
        ):
            control = ("text", [], item.placeholder)
        if control is not None and control not in restored:
            restored.append(control)
    return restored[0] if len(restored) == 1 else None


def _retry_fallback_question(
    ctx: RunContext[Deps],
    response: ModelResponse,
    question: str,
    display_question: str | None,
    placeholder: str | None,
) -> str | None:
    """Recover a learner-facing question from one unambiguous tool call."""
    if (
        sum(
            isinstance(part, ToolCallPart) and part.tool_name == "interact"
            for part in response.parts
        )
        != 1
    ):
        return None
    translated = (
        (display_question or "").strip() if ctx.deps.translated_controls else ""
    )
    if len(translated.splitlines()) != 1:
        translated = ""
    prose = "".join(_text_up_to([response], ctx.tool_call_id))
    last_line = next(
        (line.strip() for line in reversed(prose.splitlines()) if line.strip()), ""
    )
    for wording in (translated, question, last_line, placeholder or ""):
        candidate = " ".join(wording.split())
        if (
            normalize_variable_name(candidate) is not None
            and len(candidate) <= _MEMORY_KEY_LIMIT
            and not candidate.startswith(("sys_", *ctx.deps.memory_readonly_prefixes))
            and candidate not in ctx.deps.memory_reserved_keys
            and not contains_interaction_markup(
                candidate, ctx.deps.literal_interaction_markup
            )
        ):
            return candidate
    return None


# Bound model-authored notes, not author-named interaction answers or loaded history.
# Key length matches the host's variable storage; lengths count Unicode characters.
_MEMORY_KEY_LIMIT = 255
_MEMORY_VALUE_LIMIT = 2000
_MEMORY_ENTRY_LIMIT = 100
# Match the JSON character count used by the initial memory prompt, including escaping.
_MEMORY_SCOPE_LIMIT = 32_768


def _memory_capacity_error(target: dict[str, Any], key: str, value: str) -> str | None:
    """Check the current scope immediately before and after asynchronous admission."""
    if key not in target and len(target) >= _MEMORY_ENTRY_LIMIT:
        return "Not remembered: this scope has 100 or more entries. Continue teaching."
    candidate_size = len(
        json.dumps({**target, key: value}, ensure_ascii=False, indent=2)
    )
    if candidate_size > _MEMORY_SCOPE_LIMIT and candidate_size > len(
        json.dumps(target, ensure_ascii=False, indent=2)
    ):
        return (
            "Not remembered: this would grow the scope beyond its 32768-character JSON budget. "
            "Continue teaching."
        )
    return None


async def memory_admission_error(
    deps: Deps, key: str, value: str, request: str | None
) -> str | None:
    """Require declared permission or a verified, real learner request before a write."""
    if key.startswith(deps.memory_readonly_prefixes):
        return "this key is a read-only reference"
    if deps.memory_keys is None or (
        key in deps.memory_keys and key not in deps.memory_deleted_keys
    ):
        return None
    if key.startswith("sys_") or key in deps.memory_reserved_keys:
        return "only the script can declare a system-profile key"
    if key in deps.memory_deleted_keys and request not in deps.memory_current_inputs:
        return "restoring deleted memory requires a new explicit request in this turn"
    if not request or request not in deps.request_inputs or len(request) > 4096:
        return "quote a complete current learner request of at most 4096 characters"
    if deps.memory_request_check is not None:
        try:
            if await deps.memory_request_check(request, key, value):
                return None
        except Exception:
            # A failed admission service must not fail teaching or authorize a write.
            return "the learner's explicit request could not be verified"
    return "the learner's explicit request could not be verified"


async def prepare_finish_tool(
    ctx: RunContext[Deps], definition: ToolDefinition
) -> ToolDefinition | None:
    """Withhold `finish` while a question written as text is still unasked.

    `finish` refuses such a turn anyway, but a refusal spends a retry, and a model that keeps
    asking to finish runs out of them: the turn fails, and every later "continue" fails the
    same way. Without the tool the model can only ask the question for real; the real
    `interact` call clears the flag and `finish` comes back.
    """
    if ctx.deps.interaction_markup_pending:
        return None
    return await prepare_feedback_tool(ctx, definition)


async def prepare_feedback_tool(
    ctx: RunContext[Deps], definition: ToolDefinition
) -> ToolDefinition:
    """Expose the current reply's required branch without changing native validation."""
    schema = definition.parameters_json_schema
    properties = dict(schema["properties"])
    if definition.name == "interact":
        # The validator can still read old calls; the provider receives only the new contract.
        properties.pop("prompt", None)
        properties.pop("variable", None)
        properties["question"] = {
            "type": "string",
            "description": (
                "For a checking correction, use the new follow-up question from prose. "
                "Otherwise, a leading {{...}} contains the authored question. "
                "Copy it exactly, trimming only outer whitespace. For an unbound answer control, use "
                "the full learner-facing question from prose. For other unbound controls, "
                "omit this field. A nonempty value is the storage key for the accepted answer."
            ),
        }
        if ctx.deps.parsed_controls and ctx.deps.script_questions:
            # The script supplies JSON values already. Keep the tool schema and
            # ordinary feedback branch aligned with the parsed script prompt.
            properties["question"]["description"] = (
                "Ask the complete question in prose before this call. "
                "Copy the authored question key, including on another attempt at the same answer. "
                "For a structured direction copy the new guiding question or questions verbatim from prose. "
                "For an unbound answer use the complete question from prose. Omit for navigation."
            )
            properties["options"] = {
                **properties["options"],
                "description": "Required for every choice type, including single_or_text and multi_or_text. "
                "Send the entire options array in order. "
                + (
                    "Translate display labels. For each value send the original value, "
                    "or the original display label if no value was supplied."
                    if ctx.deps.translated_controls
                    else "Keep the original display and value fields."
                ),
            }
            properties["placeholder"] = {
                **properties["placeholder"],
                "description": (
                    "Translate the supplied input hint. Omit when absent."
                    if ctx.deps.translated_controls
                    else "Copy the supplied input hint without its enclosing JSON delimiters. "
                    "Omit when absent."
                ),
            }
        if ctx.deps.translated_controls:
            properties["display_question"] = {
                **properties["display_question"],
                "description": (
                    "For a leading authored binding only, the translated learner-facing "
                    "question exactly as asked in prose, as plain text. Keep the binding's "
                    "original inner text in question."
                ),
            }
        else:
            properties.pop("display_question", None)
        properties["generated_control"] = {
            **properties["generated_control"],
            "description": (
                "True only for a newly created answer control. Leave false for any "
                "authored control, including an unbound one whose question you formulate."
            ),
        }
    if (
        not ctx.deps.feedback_contract
        or not ctx.deps.direction_sections
        or ctx.deps.feedback_review is not None
    ):
        properties.pop("feedback", None)
        return replace(
            definition,
            parameters_json_schema={**schema, "properties": properties},
        )
    for name in ("direction", "review"):
        properties.pop(name, None)
    original = properties["feedback"]
    # A required property survives provider conversion; a root anyOf may not.
    properties["feedback"] = {
        **{k: v for k, v in original.items() if k not in ("anyOf", "default")},
        "type": "object",
        "anyOf": [v for v in original["anyOf"] if v.get("type") != "null"],
    }
    description = (definition.description or "").partition(
        "When the host requires an explicit feedback branch"
    )[0]
    description = description.replace(
        "Send `direction` in this call.",
        "Send its direction object in `feedback`.",
    ).replace("omit `direction`", "choose ordinary review")
    kind = "direction or review" if definition.name == "interact" else "review"
    description += (
        f"For supported returned text, put the {kind} object in `feedback`. "
        "Read/memory calls retain `review`. Follow the offered schema and authored stage "
        "without a planning request."
    )
    return replace(
        definition,
        description=description,
        parameters_json_schema={
            **schema,
            "properties": properties,
            "required": list(dict.fromkeys([*schema.get("required", []), "feedback"])),
        },
    )


async def prepare_memory_tool(
    _ctx: RunContext[Deps], definition: ToolDefinition
) -> ToolDefinition:
    """Make evidence explicit in the enabled host's schema without changing portable calls."""
    schema = definition.parameters_json_schema
    properties = schema["properties"]
    request_schema = dict(properties["request"])
    request_schema.pop("default", None)
    request_schema["description"] = (
        "Required field. For an undeclared key, copy the learner's complete current free-text "
        "input EXACTLY, including the request to remember and punctuation. Do not omit it or "
        "supply a paraphrase. For a non-deleted main-script-declared key only, null is allowed."
    )
    return replace(
        definition,
        parameters_json_schema={
            **schema,
            "properties": {**properties, "request": request_schema},
            "required": list(dict.fromkeys([*schema.get("required", []), "request"])),
        },
    )


def remember_target(
    deps: Deps, key: str, scope: Literal["session", "user"]
) -> tuple[Literal["session", "user"], str] | None:
    """Resolve the normalized key and actual scope of a memory write."""
    normalized = normalize_variable_name(key)
    if normalized is None or len(normalized) > _MEMORY_KEY_LIMIT:
        return None
    if deps.memory_keys is not None and (
        normalized not in deps.memory_keys or normalized in deps.memory_deleted_keys
    ):
        scope = "user"
    return scope, normalized


async def remember(
    ctx: RunContext[Deps],
    key: str,
    value: str,
    scope: Literal["session", "user"] = "session",
    request: str | None = None,
    review: FeedbackReview | None = None,
) -> str:
    """Store something about the learner.

    Preserve the exact text of a declared `key`, trimming only surrounding whitespace.
    Spaces and punctuation are allowed, but internal control characters and `}}` are
    not. `value` is the learner's own words or the concrete fact.
    `scope="session"` (default) is for this script run (answers and notes);
    `scope="user"` is for things that should follow the learner into future sessions
    (preferences, stable facts, requests like "keep answers short"). Overwrites an existing key.

    A nonblank key can contain at most 255 characters and a value at most 2000. A scope with
    100 or more entries accepts updates to existing keys only. Each scope has a budget of 32768
    characters of pretty-printed JSON. A larger existing scope accepts only non-growing updates.
    A refused note changes nothing; continue teaching instead of repeatedly trying to store it.
    Existing history and answers recorded by `interact` are preserved without
    these model-note limits.
    Record required notes before `finish`; a finished lesson accepts no further model notes.

    """
    if review is not None:
        validate_direction_call(ctx, review=review)
    if ctx.deps.finished is not None:
        return LESSON_OVER
    destination = remember_target(ctx.deps, key, scope)
    if destination is None:
        return "Not remembered: use a nonblank key of at most 255 characters. Continue teaching."
    scope, key = destination
    if len(value) > _MEMORY_VALUE_LIMIT:
        return "Not remembered: the value exceeds 2000 characters. Continue teaching."
    target = ctx.deps.user_memory if scope == "user" else ctx.deps.memory
    if problem := _memory_capacity_error(target, key, value):
        return problem
    if problem := await memory_admission_error(ctx.deps, key, value, request):
        return f"Not remembered: {problem}. Continue teaching."
    # A semantic check yields control: another tool may have written or finished meanwhile.
    if ctx.deps.finished is not None:
        return LESSON_OVER
    if problem := _memory_capacity_error(target, key, value):
        return problem
    target[key] = value
    writes = [destination]
    if (
        scope == "user"
        and isinstance(ctx.deps.answer_hashes.get(key), str)
        and answer_fingerprint(ctx.deps.memory.get(key)) == ctx.deps.answer_hashes[key]
    ):
        # A named answer is mirrored in session scope; an accepted correction wins now.
        ctx.deps.memory[key] = value
        ctx.deps.answer_hashes[key] = answer_fingerprint(value)
        writes.append(("session", key))
    elif scope == "session":
        ctx.deps.answer_hashes.pop(key, None)
    if ctx.deps.stream_answer_feedback and ctx.tool_call_id is not None:
        ctx.deps.feedback_remember_writes[ctx.tool_call_id] = tuple(writes)
    ctx.deps.memory_updates.append((scope, key, value))
    return f"remembered {key} ({scope})"


async def finish(
    ctx: RunContext[Deps],
    summary: str = "",
    review: FeedbackReview | None = None,
    feedback: FeedbackReview | None = None,
) -> str:
    """Mark the script as delivered to its end.

    Call this once, only after the last step of the script has been completed and nothing in
    it remains to do. `summary` is one short line about what the learner did. Do not call it
    when the script merely pauses, asks a question, or waits for the learner.
    """
    if feedback is not None:
        if review is not None:
            message = "Use feedback without a legacy review field"
            raise ModelRetry(message)
        review = feedback
    if review is not None:
        validate_direction_call(ctx, review=review)
    if ctx.deps.interaction_markup_pending or _has_unanswered_markup(ctx):
        ctx.deps.interaction_markup_pending = True
        raise ModelRetry(INTERACTION_MARKUP_RETRY)
    ctx.deps.finished = summary.strip() or "done"
    return "finished. The lesson is over: write nothing more and call no other tool."
