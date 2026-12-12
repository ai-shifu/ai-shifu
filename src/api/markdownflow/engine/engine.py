"""The engine: builds the agent, runs one turn, yields events."""

from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass, replace
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel
from pydantic_ai import (
    Agent,
    AgentRunResultEvent,
    DeferredToolRequests,
    DeferredToolResults,
    ModelRetry,
    RunContext,
    Tool,
    UsageLimits,
)
from pydantic_ai.capabilities import ProcessHistory
from pydantic_ai.messages import (
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    PartDeltaEvent,
    PartStartEvent,
    RetryPromptPart,
    TextPart,
    TextPartDelta,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Sequence

    from pydantic_ai.models import Model
    from pydantic_ai.settings import ModelSettings
    from pydantic_ai.toolsets import AbstractToolset

    from .memory import MemoryStore
    from .session import SessionStore

from markdownflow.preserve_markers import EnvelopeClassifier, PreserveMarkerFilter
from markdownflow.resources import load_prompt
from markdownflow.syntax.formatter.types import is_text_family
from markdownflow.syntax.parser.marker_context import (
    analyze_marker_context,
    scan_marker_document,
)

from .answer_context import (
    answer_reference_instructions,
    authored_answer_reference,
    authored_answer_section,
    without_answer_reference,
)
from .direction import direction_history, feedback_retry_history, has_direction
from .events import (
    ContentDelta,
    ErrorEvent,
    Event,
    InputBudgetExceededError,
    InteractionRequest,
    MemoryUpdated,
    NarrationDelta,
    SegmentEnd,
    SegmentStart,
    ToolCall,
    ToolResult,
    TurnDone,
)
from .exercise_statistics import (
    calculate_exercise_statistics,
    exercise_report_notice,
    read_exercise_history,
)
from .feedback_repair import (
    MAX_FEEDBACK_REPAIRS,
    CompleteFeedback,
    FeedbackRepairError,
)
from .finish_run import FinishAfterTools
from .history_context import compact_recall_history, current_recall_notice
from .interaction import (
    InteractionAnswer,
    InteractionSpec,
    answer_is_usable,
    format_answer_for_model,
    normalize_answer,
    stored_value,
)
from .interaction_markup import (
    INTERACTION_MARKUP_RETRY,
    InteractionMarkupFilter,
    authored_interaction_markup,
    contains_interaction_markup,
)
from .memory_context import project_memory_history
from .output_language import language_request_history, output_language_instructions
from .recall import recall
from .script import (
    ScriptBundle,
    collected_names,
    detect_syntax,
    final_preserved_line,
    parsed_script,
    render_first_prompt,
    substitute_variables,
    substitution_names,
)
from .segmenter import Narration, Segmenter, SegmentPiece
from .session import PendingInteraction, Session
from .stream_html_context import pending_html_prefix
from .tools import (
    NO_PAUSE,
    Deps,
    authored_interaction_questions,
    feedback_response_problem,
    finish,
    interact,
    normalize_script_text_input,
    prepare_feedback_tool,
    prepare_finish_tool,
    prepare_memory_tool,
    recall_exclusions,
    remember,
    script_options,
    script_pauses,
    validate_direction_call,
)
from .usage import accumulate_usage

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
PROMPTS_DIR = Path(__file__).parent / "prompts"
RenderProfile = Literal["sandbox", "generic", "none"]


def _free_text_inputs(spec: InteractionSpec, submitted: InteractionAnswer) -> list[str]:
    """Keep genuine text, excluding model-authored option displays and stored values."""
    texts = (
        [submitted.text]
        if submitted.text and spec.type in ("text", "single_or_text", "multi_or_text")
        else []
    )
    if spec.type == "text":
        texts.extend(submitted.values)
    elif spec.type in ("single_or_text", "multi_or_text"):
        choices = {
            text for option in spec.options for text in (option.display, option.stored)
        }
        texts.extend(value for value in submitted.values if value not in choices)
    return texts


# -- turn inputs ---------------------------------------------------------------------------

# Tools validated as answer-feedback carriers: the first rejection plus every repair. Fewer, and
# the SDK's own retry limit ends the turn before `CompleteFeedback` reports `repair_exhausted`.
FEEDBACK_TOOL_RETRIES = MAX_FEEDBACK_REPAIRS + 1


class StartTurn(BaseModel):
    """Begin the lesson."""

    type: Literal["start"] = "start"


# What the host sends when a turn ended without a question and the lesson is being carried on.
# The first line is the word the system prompt tells the model to expect. The rest is there
# because a model that has delivered the whole script and is told only "continue" has nothing
# left to deliver, and rather than say so it writes the last part over again -- a learner on the
# simulation environment read a lesson's entire text twice and then watched it stop.
CONTINUE_PROMPT = (
    "continue\n\n"
    "Deliver the next part of the script: the rest of the step you were on if any of it is still "
    "to be delivered, otherwise the first step you have not delivered yet. Do not summarise, "
    "recap, restate or elaborate on anything you already delivered unless that step of the "
    "script asks for it, and do not add a closing wrap-up of your own. If nothing in the script "
    "remains to be delivered, write nothing at all -- no note, no summary -- and call `finish`."
)

# Carrying on a lesson whose last question was written as text rather than asked. The usual
# prompt would point the model at `finish` once the script looks delivered, and the question it
# never asked would be skipped; this one says what is still owed before anything else.
MARKUP_CONTINUE_PROMPT = "continue\n\n" + INTERACTION_MARKUP_RETRY


class ContinueTurn(BaseModel):
    """Carry on without the learner saying anything."""

    type: Literal["continue"] = "continue"


class MessageTurn(BaseModel):
    """Free text from the learner: a side question, a request, an unsolicited answer."""

    type: Literal["message"] = "message"
    text: str


class InteractionResponseTurn(BaseModel):
    """The learner's answer to a pending interaction."""

    type: Literal["interaction.response"] = "interaction.response"
    id: str | None = (
        None  # tool_call_id of the pending interaction; None = the only pending one
    )
    values: list[str] = []
    text: str | None = None

    def answer(self) -> InteractionAnswer:
        """Build the learner's submission as an InteractionAnswer."""
        return InteractionAnswer(values=list(self.values), text=self.text)


TurnInput = StartTurn | ContinueTurn | MessageTurn | InteractionResponseTurn


@dataclass
class Prompts:
    """The instruction fragments the engine composes into one system message."""

    base: str
    listen_mode: str
    syntax: str
    # Replaces `syntax` in a lesson whose controls reach the model as parsed arguments.
    syntax_controls: str = ""
    html_display: str = ""
    html_display_generic: str = ""
    answer_review: str = ""

    @classmethod
    def default(cls) -> Prompts:
        """Load the instruction fragments that ship with the engine."""
        return cls(
            base=load_prompt("system"),
            listen_mode=load_prompt("listen_mode"),
            syntax=load_prompt("syntax"),
            syntax_controls=load_prompt("syntax_controls"),
            html_display=load_prompt("html_display"),
            html_display_generic=load_prompt("html_display_generic"),
            answer_review=load_prompt("answer_review").strip(),
        )


def _visible_length(text: str) -> int:
    """Count the characters of `text` a learner would actually see."""
    return sum(1 for ch in text if not ch.isspace())


def _text_of(messages: Iterable[object], *, keep_whitespace: bool = False) -> str:
    """Return the model's text in order, optionally retaining its line boundaries."""
    return "".join(
        part.content if keep_whitespace else "".join(part.content.split())
        for message in messages
        if isinstance(message, ModelResponse)
        for part in message.parts
        if isinstance(part, TextPart)
    )


# A repeat shorter than this is not taken as the end. A script can legitimately say the same
# short thing twice in a row -- a drill line, a heading -- and a model delivering it faithfully
# would repeat it. Across 5,884 published lessons, adjacent blocks with identical text number 15,
# every one of them 1 to 3 characters; the lesson that repeated itself and stopped was 330. The
# floor sits well clear of the first and well under the second.
_REPEAT_FLOOR_CHARS = 40
# How much of a host-initiated continue is held back before any of it is shown, in visible
# characters. A model with nothing left often says so before it calls `finish` -- "The script has
# been delivered in full -- ... Nothing remains." -- and that is addressed to the host, not the
# learner. Seen on 3 of 40 lesson runs of the general-education course (2026-09-24), each 150 to
# 180 visible characters. A continue with the next part to deliver goes past this in two or
# three seconds, while the learner is still reading the turn before it.
_CONTINUE_HOLD_CHARS = 280


# Where a repeat is cut from what follows it: the end of a line or of a sentence.
_BREAKS = "\n\u3002\uff01\uff1f.!?"


def _response_separator(previous: Sequence[str], following: str) -> str:
    """Separate responses unless a line break would split unfinished syntax."""
    line_ends = ("\n", "\r")
    if previous[-1].endswith(line_ends) or following.startswith(line_ends):
        return ""

    source = "".join(previous)
    context, blocks = scan_marker_document(source, final=False)
    if context.pending_html_block and context.pending_block_start is not None:
        if pending_html_prefix(source, context.pending_block_start) is not None:
            return ""
        # CommonMark may keep a closed visual and following prose in one
        # HTML block. Check that prose using the display formatter's boundary.
        classifier = EnvelopeClassifier()
        offset = prose_start = 0
        for line in source.splitlines(keepends=True):
            offset += len(line)
            if not is_text_family(classifier.classify_line(line.rstrip("\r\n")).type):
                prose_start = offset
        if 0 < prose_start < len(source):
            source = source[prose_start:]
            context, blocks = scan_marker_document(source, final=False)
    if context.literals and (last := context.literals[-1])[1] == len(source):
        fence = blocks.fence(last[0], final=False)
        if fence is not None and not fence.closed:
            return ""
    if (
        context.pending_resource_start is not None
        or context.pending_autolink_start is not None
        or context.pending_label_starts
        or (context.pending_resource_opener and following.startswith(("(", "[")))
        or context.unmatched_backticks
        or context.pending_indented_block
        or (
            context.pending_html_start is not None
            and pending_html_prefix(source, context.pending_html_start) is not None
        )
        or (
            context.pending_raw_html_tag is not None
            and not context.pending_raw_html_closed
        )
    ):
        return ""
    return "\n"


def _after_the_repeat(held: Sequence[str], said: str) -> str:
    """Return what of the held text to show once it stops reading as what was `said`.

    A repeat long enough to be one (`_REPEAT_FLOOR_CHARS`) at its start is left out, up to the
    last line or sentence end inside it, so what is shown begins where a sentence does. A model
    told to go on often starts by writing the last part again and only then gets to the new
    one; everything else was new, and is shown whole. Prefix trimming stops before the first
    non-prose element: shared layout is not repeated teaching, and cutting it breaks the visual.
    """
    text = "".join(held)
    visible = "".join(text.split())
    if visible in said:
        return "" if len(visible) >= _REPEAT_FLOOR_CHARS else text
    prose_end, protected = _leading_prose(text)
    cut, seen = 0, ""
    for i, ch in enumerate(text[:prose_end]):
        if not ch.isspace():
            seen += ch
        if ch in _BREAKS and not protected[i]:
            # A prefix that was not said cannot become said by growing, so the first one
            # that was not ends the search.
            if seen not in said:
                break
            cut = i + 1
    if _visible_length(text[:cut]) < _REPEAT_FLOOR_CHARS:
        return text
    return text[cut:]


def _leading_prose(text: str) -> tuple[int, bytearray]:
    """Return where the prose `text` starts with ends, and which of its characters are code.

    Repeat trimming stops before the first non-prose element: shared layout is not repeated
    teaching, and cutting it breaks the visual. Punctuation inside a URL, tag or inline code
    is not a sentence break, so those characters are marked protected.
    """
    classifier = EnvelopeClassifier()
    prose_end = 0
    for line in text.splitlines(keepends=True):
        source = line.rstrip("\r\n")
        # An unfinished table row is still text to the classifier, whose row pattern
        # needs the closing bar; it is the start of a visual all the same.
        if source == line and source.lstrip().startswith("|"):
            break
        if not is_text_family(classifier.classify_line(source).type):
            break
        prose_end += len(line)
    prose = text[:prose_end]
    protected = bytearray(prose_end)
    if any(marker in prose for marker in ("[", "<", "`", "$")):
        context = analyze_marker_context(prose, final=False)
        pending = min(
            (
                start
                for start in (
                    context.pending_resource_start,
                    context.pending_autolink_start,
                    context.pending_html_start,
                    *(at for at, _ in context.unmatched_backticks),
                )
                if start is not None
            ),
            default=prose_end,
        )
        # Punctuation inside a URL, tag or inline code is not a sentence break.
        for start, end in (*context.literals, (pending, prose_end)):
            protected[start:end] = b"\1" * (end - start)
    return prose_end, protected


# A Markdown backslash escape of ASCII punctuation: `\[` reads as `[`.
_MARKDOWN_ESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")

# The opening of a fenced code block: up to three spaces of indent, then its fence.
_FENCE_OPEN = re.compile(r"[ \t]{0,3}(`{3,}|~{3,})")
_INDENTED_CODE = re.compile(r"(?: {0,3}\t| {4})[ \t]*\S")


def _indented_code_lines(text: str) -> list[tuple[int, int]]:
    """Return where each line of an indented code block in `text` starts and ends.

    A line indented by four spaces or a tab is code after a blank line, at the start of the
    text, or after another such line; elsewhere it continues a paragraph. A line with nothing
    written after its indent yet is left out until its code arrives. A line ends after its
    line break: where code breaks a line changes what it says.
    """
    spans: list[tuple[int, int]] = []
    start, after_blank, in_code = 0, True, False
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        if not body.strip():
            after_blank = True
        elif (after_blank or in_code) and _INDENTED_CODE.match(body):
            spans.append((start, start + len(line)))
            after_blank, in_code = False, True
        else:
            after_blank, in_code = False, False
        start += len(line)
    return spans


def _read_retry_prose(text: str) -> str:
    r"""Return `text` as a reader compares it: no layout whitespace and no Markdown escapes.

    A model copying `SAR 10H\[DI\]` from a script often writes `SAR 10H[DI]`; both read the same.
    Whitespace is layout, read as nothing, except between two ASCII letters or digits, where
    it separates words (`"a b"` is not `"ab"`) and reads as one space; spacing around CJK text
    varies from copy to copy. Code is compared as written: inside a code span, fenced block or
    indented code block, spacing, line breaks and backslashes change what the code says. A code
    span or fence still being streamed reads as code to the end, so the reading of a prefix is
    a prefix of the reading of the whole. A trailing lone backslash, the start of an escape
    still being streamed, is left out.
    """
    out: list[str] = []
    indented = dict(_indented_code_lines(text))
    index, line_start, word_gap = 0, True, False
    while index < len(text):
        if (
            word_gap
            and not text[index].isspace()
            and text[index].isascii()
            and text[index].isalnum()
        ):
            out.append(" ")
        if not text[index].isspace():
            word_gap = False
        if line_start and index in indented:
            end = indented[index]
            out.append(text[index:end])
            index, line_start = end, text[end - 1] == "\n"
            continue
        fence = _FENCE_OPEN.match(text, index) if line_start else None
        if fence is not None:
            marks = fence.group(1)
            closing = re.compile(
                r"\n[ \t]{0,3}"
                + re.escape(marks[0])
                + "{"
                + str(len(marks))
                + r",}[ \t]*(?=\n|$)"
            ).search(text, fence.end())
            end = closing.end() if closing else len(text)
            out.append(text[index:end])
            index, line_start = end, False
            continue
        ch = text[index]
        line_start = ch == "\n"
        if ch == "`":
            run = len(text) - index - len(text[index:].lstrip("`"))
            closing = re.compile(r"(?<!`)" + "`" * run + r"(?!`)").search(
                text, index + run
            )
            end = closing.end() if closing else len(text)
            out.append(text[index:end])
            index = end
        elif (escape := _MARKDOWN_ESCAPE.match(text, index)) is not None:
            out.append(escape.group(1))
            index = escape.end()
        elif ch == "\\" and index + 1 == len(text):
            index += 1
        else:
            if not ch.isspace():
                out.append(ch)
            elif out and out[-1] and out[-1][-1].isascii() and out[-1][-1].isalnum():
                word_gap = True
            index += 1
    return "".join(out)


def _retry_cuts(text: str) -> list[int]:
    """Return where a repeated start of `text` may be cut: after a whole line or sentence.

    Only its leading prose counts, as in `_after_the_repeat`, so a code block, table or other
    visual, indented code included, is never cut. Punctuation inside a code span, link or tag
    ends no sentence, and neither does an ASCII stop followed directly by more text, as in
    `3.14` or `obj.attr`. Nor is a sentence inside emphasis cut from its opening delimiter.
    """
    prose_end, protected = _leading_prose(text)
    for start, _end in _indented_code_lines(text)[:1]:
        prose_end = min(prose_end, start)
    cuts: list[int] = []
    open_runs = {"*": False, "_": False, "~": False}
    i = 0
    while i < prose_end:
        ch = text[i]
        if ch in open_runs and not protected[i] and (i == 0 or text[i - 1] != "\\"):
            end = i
            while end < len(text) and text[end] == ch:
                end += 1
            before = text[i - 1] if i else " "
            after = text[end] if end < len(text) else " "
            # A run with space on both sides (a list bullet, `a * b`) delimits nothing; nor
            # does an underscore or tilde inside a word (`snake_case`, `3~5`), or a fill-in
            # blank of three or more underscores (`(______)`).
            if not (
                (before.isspace() and after.isspace())
                or (ch in "_~" and before.isalnum() and after.isalnum())
                or (ch == "_" and end - i >= 3)
            ):
                open_runs[ch] = not open_runs[ch]
            i = end
            continue
        if (
            ch in _BREAKS
            and not protected[i]
            and not (ch in ".!?" and i + 1 < len(text) and not text[i + 1].isspace())
            # Keep closing punctuation with the passage it closes.
            and not (
                i + 1 < prose_end and unicodedata.category(text[i + 1]) in ("Pe", "Pf")
            )
            and not any(open_runs.values())
        ):
            cuts.append(i + 1)
        i += 1
    return cuts


def _whole_reads(said: Sequence[str]) -> set[str]:
    """Return each rejected response, as read, up to the end of each of its lines or sentences."""
    return {
        _read_retry_prose(rejected[:at])
        for rejected in said
        for at in (*_retry_cuts(rejected), len(rejected))
    }


def _after_retried_repeat(text: str, said: Sequence[str]) -> str:
    """Return `text` from the end of its last whole line or sentence that repeats `said`.

    `said` holds what the learner saw of each rejected response; `text` is the start of the
    response retried after them. Unlike `_after_the_repeat` there is no length floor: a retry
    is the same response asked again, so even a short stem written again is the same stem
    twice. Only lines or sentences that end where one of `said` does are left out, so the new
    part never starts mid-sentence or inside code, and a sentence cut short is shown.
    """
    reads = [_read_retry_prose(rejected) for rejected in said]
    whole = _whole_reads(said)
    cut = 0
    for at in _retry_cuts(text):
        read = _read_retry_prose(text[:at])
        if not read:
            # Whitespace before anything repeated is the response's own layout.
            continue
        if not any(rejected.startswith(read) for rejected in reads):
            break
        if read in whole:
            cut = at
    return text[cut:]


def _repeats_whole(text: str, said: Sequence[str]) -> bool:
    """Whether `text` reads as a rejected response up to the end of a line or sentence.

    A retry that stops short of that, such as an instruction cut down to fewer choices, is
    a correction and is shown.
    """
    return _read_retry_prose(text) in _whole_reads(said)


def _previous_turn_text(
    messages: Sequence[object], history_len: int, *, keep_whitespace: bool = False
) -> str:
    """Return the prior turn's text, removing whitespace unless requested otherwise.

    A turn begins with the user's prompt, so the previous turn is everything from the last user
    prompt before `history_len` up to `history_len`.
    """
    start = 0
    for index in range(history_len - 1, -1, -1):
        message = messages[index]
        if isinstance(message, ModelRequest) and any(
            isinstance(part, UserPromptPart) for part in message.parts
        ):
            start = index
            break
    return _text_of(messages[start:history_len], keep_whitespace=keep_whitespace)


def _display_text(text: str, *, complete: bool = True) -> str:
    """Project comparison text through the host policy, independently of line buffering."""
    if not complete:
        # A comparison needs the current candidate even before its physical line ends.
        # A trailing marker fragment is still undecided, rather than visible divergence.
        text = re.sub(r"!?=*\Z", "", text)
    markers = PreserveMarkerFilter()
    return markers.feed(text) + markers.flush()


def _unanswered_interaction_markup(
    messages: Sequence[object], literals: frozenset[str]
) -> bool:
    """Find an unexecuted tag after the most recent actual interaction answer."""
    for message in reversed(messages):
        if isinstance(message, ModelRequest) and any(
            isinstance(part, ToolReturnPart)
            and part.tool_name == "interact"
            and part.content != NO_PAUSE
            for part in message.parts
        ):
            return False
        if isinstance(message, ModelResponse) and contains_interaction_markup(
            _text_of([message], keep_whitespace=True), literals
        ):
            return True
    return False


def _last_display_line(text: str) -> str:
    """Return the last nonempty displayed line, normalized for comparison."""
    lines = _display_text(text).rstrip().splitlines()
    return "".join(lines[-1].split()) if lines else ""


def _repeats_previous_turn(
    messages: Sequence[object], history_len: int, *, interrupted: bool = False
) -> bool:
    """Whether the text written after `history_len` is the previous turn's text, again.

    The whole of it, or its beginning: a model that starts the previous turn over and stops part
    way has still delivered nothing new. Empty is not a repeat: a turn that wrote nothing has not
    repeated anything. Nor is a short one, see `_REPEAT_FLOOR_CHARS`.
    An interrupted retry can repeat text after an earlier question or tool hop;
    that substring adds no teaching either, but cannot establish completion.
    """
    now = _text_of(messages[history_len:])
    previous = _previous_turn_text(messages, history_len)
    if len(now) >= _REPEAT_FLOOR_CHARS:
        return now in previous if interrupted else previous.startswith(now)
    return False


def _finished_in(messages: Sequence[object]) -> str | None:
    """Return the summary of a `finish` the model already called in this lesson, if it did.

    Read from the history rather than kept on the session, so it goes wherever the history goes:
    a question asked in the same response as `finish` is still shown, and the turn that takes its
    answer then ends the lesson.
    """
    finished = {
        part.tool_call_id
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart) and part.tool_name == "finish"
    }
    for message in messages:
        if not isinstance(message, ModelResponse):
            continue
        for part in message.parts:
            if isinstance(part, ToolCallPart) and part.tool_call_id in finished:
                summary = str(part.args_as_dict().get("summary") or "").strip()
                return summary or "done"
    return None


class Engine:
    """One engine per model/config; sessions are passed in per turn."""

    def __init__(
        self,
        model: Model | str,
        *,
        prompts: Prompts | None = None,
        extra_instructions: str | None = None,
        output_language: str | None = None,
        toolsets: Sequence[AbstractToolset[Deps]] | None = None,
        memory_store: MemoryStore | None = None,
        render: RenderProfile = "sandbox",
        request_limit: int = 12,
        tool_calls_limit: int | None = 30,
        turn_limit: int = 200,
        model_settings: ModelSettings | None = None,
        interaction_check: Callable[[InteractionSpec], str | None] | None = None,
        pauses_from_notation: bool = False,
        memory_admission: bool = False,
        memory_reserved_keys: frozenset[str] = frozenset(),
        allowed_authored_question_keys: frozenset[str] = frozenset(),
        memory_readonly_prefixes: tuple[str, ...] = (),
        memory_request_check: Callable[[str, str, str], Awaitable[bool]] | None = None,
        memory_context_limit: int | None = None,
        memory_recall: bool = False,
        recall_history_compaction: bool = False,
        exercise_statistics: bool = False,
        feedback_contract: bool = False,
        stream_answer_feedback: bool = False,
        buffer_model_responses: bool = False,
        legacy_interact_args: bool = False,
    ) -> None:
        """Bind a model and the host's capabilities; sessions are supplied per turn.

        `interaction_check` is how a host says which questions it can show: given the spec an
        `interact` call would defer, it returns None, or the reason the host cannot render it.
        A question it cannot render is refused to the model, which asks it again, rather than
        left pending with nothing on the learner's screen to answer it.

        Enable `pauses_from_notation` to bypass model-generated navigation in scripts
        without authored single-button pauses. The model decides where to pause when
        the script contains such a button or the setting is off.

        `memory_admission` enables the AI-Shifu declared-or-requested policy. Undeclared notes
        require real accepted input and `memory_request_check`; that host callback decides
        whether the learner explicitly asked to remember the proposed value.

        `memory_context_limit` bounds the initial memory JSON payload, including legacy
        histories projected for a resumed request. It never bounds exact script substitution,
        answers or conversation history. None retains portable hosts' previous rendering.

        `memory_readonly_prefixes` prevents tools and named answers from overwriting
        host-owned references, even when a script declares them. Empty retains portable
        hosts' previous key contract.

        `allowed_authored_question_keys` lets a trusted host collect a specific reserved
        key only through a matching authored control with that exact question text.

        `memory_recall` offers bounded read-only access to the current session/user snapshot.
        The host must supply only authorized values and refresh deletions/references per turn.
        It excludes keys the main script collects again, just like the initial memory prompt.
        Off retains portable hosts' existing tools and instructions.

        `recall_history_compaction` projects older completed recall results to a small
        marker. It requires recall to remain available, preserves the latest teaching turn
        and all saved evidence, and never summarizes teaching text or learner answers.

        `exercise_statistics` offers bounded original-submission reads and a
        reference-validated arithmetic calculator. Semantic grades and question
        grouping still come from the model; no learner memory is written.

        `feedback_contract` requires a model-declared feedback branch before
        displaying supported returned text answers. Ordinary feedback uses review
        on an existing tool; checking directions with an authored positive count
        use interact.direction. Sources are checked before display, but the model
        still chooses the grade/stage. Unspecified counts retain ordinary feedback.
        Off preserves portable hosts' previous optional contract.

        `stream_answer_feedback` streams ordinary prose for a uniquely anchored answer,
        then allows a single request to repair missing or rejected tool calls.

        `buffer_model_responses` withholds each model response's text until its
        tools succeed or defer and discards the text if that response is retried.
        Successful tool steps keep their content. Off preserves immediate streaming.

        `legacy_interact_args` permits portable callers to replay the former tool argument shape.
        The provider schema always advertises the question-only contract.
        """
        self.feedback_contract = feedback_contract
        self.stream_answer_feedback = stream_answer_feedback
        self.buffer_model_responses = buffer_model_responses
        self.legacy_interact_args = legacy_interact_args
        self.feedback_instructions = (
            load_prompt("feedback_contract") if feedback_contract else ""
        )
        self.exercise_statistics = exercise_statistics
        self.exercise_instructions = (
            load_prompt("exercise_statistics") if exercise_statistics else ""
        )
        self.prompts = prompts or Prompts.default()
        self.interaction_check = interaction_check
        self.pauses_from_notation = pauses_from_notation
        self.memory_instructions = load_prompt(
            "memory_policy" if memory_admission else "memory_unrestricted"
        )
        self.memory_admission = memory_admission
        self.memory_reserved_keys = memory_reserved_keys
        self.allowed_authored_question_keys = allowed_authored_question_keys
        self.memory_readonly_prefixes = memory_readonly_prefixes
        self.memory_request_check = memory_request_check
        if memory_context_limit is not None and memory_context_limit < 2:
            message = "memory context limit must fit an empty JSON object"
            raise ValueError(message)
        self.memory_context_limit = memory_context_limit
        self.memory_recall = memory_recall
        if recall_history_compaction and not memory_recall:
            message = "recall history compaction requires memory recall"
            raise ValueError(message)
        self.recall_history_compaction = recall_history_compaction
        if memory_recall:
            self.memory_instructions += "\n\n" + load_prompt("memory_recall")
        if recall_history_compaction:
            self.memory_instructions += "\n\n" + load_prompt(
                "recall_history_compaction"
            )
        self.extra_instructions = extra_instructions
        self.output_language = output_language
        self.render: RenderProfile = render
        self.memory_store = memory_store
        self.limits = UsageLimits(
            request_limit=request_limit, tool_calls_limit=tool_calls_limit
        )
        # A backstop, not a teaching limit. The model often never calls `finish`, so nothing else
        # ends a lesson that has run out of script: the learner keeps continuing and the session
        # keeps growing, one model call at a time. The longest real lesson in production runs to
        # 138 blocks, and a 2.0 turn covers roughly one block, so this sits far above any lesson
        # anyone writes -- reaching it means the lesson is going in circles, not that it is long.
        self.turn_limit = turn_limit
        self.agent: Agent[Deps, str | DeferredToolRequests] = Agent(
            model,
            deps_type=Deps,
            output_type=[str, DeferredToolRequests],
            instructions=self._instructions,
            capabilities=[
                FinishAfterTools(),
                ProcessHistory(self._feedback_retry_history),
                CompleteFeedback(),
                ProcessHistory(self._language_request_history),
            ],
            # Three, not two: a refused question (`interaction_check`) takes a retry to be asked
            # again, and a model rewriting options sometimes needs more than one attempt.
            tools=[
                Tool(
                    interact,
                    # Navigation without a question must be able to omit the field.
                    strict=False,
                    max_retries=max(3, FEEDBACK_TOOL_RETRIES),
                    prepare=prepare_feedback_tool,
                    description=(interact.__doc__ or "")
                    + "\n"
                    + self.memory_instructions,
                ),
                Tool(
                    remember,
                    args_validator=validate_direction_call,
                    max_retries=FEEDBACK_TOOL_RETRIES,
                    prepare=prepare_memory_tool if memory_admission else None,
                    description=(remember.__doc__ or "")
                    + "\n"
                    + self.memory_instructions,
                ),
                Tool(
                    finish,
                    args_validator=validate_direction_call,
                    prepare=prepare_finish_tool,
                    max_retries=FEEDBACK_TOOL_RETRIES,
                ),
                *(
                    [
                        Tool(
                            read_exercise_history,
                            args_validator=validate_direction_call,
                            max_retries=FEEDBACK_TOOL_RETRIES,
                        ),
                        Tool(
                            calculate_exercise_statistics,
                            args_validator=validate_direction_call,
                            max_retries=FEEDBACK_TOOL_RETRIES,
                        ),
                    ]
                    if exercise_statistics
                    else []
                ),
                *(
                    [
                        Tool(
                            recall,
                            args_validator=validate_direction_call,
                            max_retries=FEEDBACK_TOOL_RETRIES,
                        )
                    ]
                    if memory_recall
                    else []
                ),
            ],
            toolsets=list(toolsets or []),
            model_settings=model_settings,
        )
        self.agent.output_validator(self._validate_output)

    def _validate_output(
        self, ctx: RunContext[Deps], output: str | DeferredToolRequests
    ) -> str | DeferredToolRequests:
        """Require an actual tool call after an unexecuted textual interaction."""
        if (
            isinstance(output, str)
            and ctx.deps.feedback_contract
            and not ctx.deps.stream_answer_feedback
        ):
            response = next(
                (m for m in reversed(ctx.messages) if isinstance(m, ModelResponse)),
                None,
            )
            if response is not None:
                problem, _ = feedback_response_problem(ctx.deps, response)
                if problem:
                    ctx.deps.hide_feedback_response(response)
                    if (
                        ctx.deps.interaction_markup_pending
                        or contains_interaction_markup(
                            output, ctx.deps.literal_interaction_markup
                        )
                    ):
                        ctx.deps.interaction_markup_pending = True
                        problem += "; " + INTERACTION_MARKUP_RETRY
                    raise ModelRetry(
                        problem + "; correct the whole response before any display"
                    )
        if isinstance(output, str) and (
            ctx.deps.interaction_markup_pending
            or contains_interaction_markup(output, ctx.deps.literal_interaction_markup)
        ):
            if self.buffer_model_responses:
                response = next(
                    (m for m in reversed(ctx.messages) if isinstance(m, ModelResponse)),
                    None,
                )
                if response is not None:
                    ctx.deps.hide_feedback_response(response)
            ctx.deps.interaction_markup_pending = True
            raise ModelRetry(INTERACTION_MARKUP_RETRY)
        if (
            isinstance(output, str)
            and ctx.deps.stream_answer_feedback
            and ctx.deps.finished is None
        ):
            message = "Call interact or finish for the next authored action with its feedback."
            raise ModelRetry(message)
        return output

    async def _feedback_retry_history(
        self, ctx: RunContext[Deps], messages: list[ModelMessage]
    ) -> list[ModelMessage]:
        if self.buffer_model_responses and not ctx.deps.feedback_contract:
            return direction_history(messages, {}, ctx.deps.hidden_feedback_responses)
        if not ctx.deps.feedback_contract or ctx.deps.stream_answer_feedback:
            return messages
        return feedback_retry_history(
            messages,
            ctx.deps.hidden_feedback_responses,
            feedback_text_pending=ctx.deps.feedback_text_pending,
        )

    async def _language_request_history(
        self, _ctx: RunContext[Deps], messages: list[ModelMessage]
    ) -> list[ModelMessage]:
        """Apply current language after the latest tool results without saving it."""
        return language_request_history(messages, self.output_language)

    def compose_instructions(
        self,
        *,
        listen_mode: bool = False,
        uses_syntax: bool = False,
        parsed_controls: bool = False,
        render: RenderProfile = "sandbox",
    ) -> str:
        """Build the single system message for a given host capability set.

        `render` says how the host shows HTML: `sandbox` (this project's UI, with Tailwind,
        DaisyUI and GSAP preloaded), `generic` (any assistant that can show plain HTML), or
        `none` (text only).
        """
        parts = [
            self.prompts.base,
            self.memory_instructions,
        ]
        if self.buffer_model_responses:
            parts.append(
                "This host buffers your prose until its tool calls pass validation. "
                "If an ordinary answer interaction is rejected, the learner did not "
                "see the prose from that response. Include any withheld teaching "
                "with the corrected call, and include the complete question if withheld."
            )
        else:
            parts.append(
                "This host shows your prose as you write it. If a tool call is rejected "
                "and you are asked to correct it, the learner has already seen the prose "
                "from that response: send the corrected call without writing that prose again."
            )
        if render == "sandbox":
            parts.append(self.prompts.html_display)
        elif render == "generic":
            parts.append(self.prompts.html_display_generic)
        if listen_mode:
            parts.append(self.prompts.listen_mode)
        if uses_syntax:
            parts.append(
                self.prompts.syntax_controls
                if parsed_controls and self.prompts.syntax_controls
                else self.prompts.syntax
            )
        if self.extra_instructions:
            parts.append(self.extra_instructions)
        parts.append(self.exercise_instructions)
        parts.append(output_language_instructions(self.output_language))
        return "\n\n".join(p.strip() for p in parts if p and p.strip())

    def _instructions(self, ctx: RunContext[Deps]) -> str:
        instructions = self.compose_instructions(
            listen_mode=ctx.deps.listen_mode,
            uses_syntax=ctx.deps.uses_syntax,
            parsed_controls=ctx.deps.parsed_controls,
            render=self.render,
        )
        if self.memory_recall:
            notice = current_recall_notice(
                ctx.messages,
                {**ctx.deps.user_memory, **ctx.deps.memory},
                excluded=recall_exclusions(ctx.deps),
            )
            if notice:
                instructions += "\n\n" + notice
        if self.exercise_statistics:
            instructions += "\n\n" + exercise_report_notice(ctx)
        if ctx.deps.resuming_interaction and self.prompts.answer_review:
            instructions += "\n\n" + self.prompts.answer_review
        if ctx.deps.feedback_contract and ctx.deps.direction_sections:
            instructions += "\n\n" + self.feedback_instructions
            if ctx.deps.stream_answer_feedback:
                instructions += (
                    "\n\nOrdinary teaching prose is shown as it arrives. In checking-direction "
                    "correction, use only structured interact.feedback and no free prose. "
                    "A repair requests only missing or rejected tool calls. Do not repeat teaching."
                )
        if ctx.deps.authored_answer_reference is not None:
            instructions += answer_reference_instructions(
                ctx.deps.authored_answer_reference
            )
        return instructions

    # -- sessions ----------------------------------------------------------------------------

    async def new_session(
        self,
        script: ScriptBundle | str,
        *,
        user_id: str | None = None,
        memory: dict[str, Any] | None = None,
        listen_mode: bool = False,
    ) -> Session:
        """Start a session for a script, seeded with what is already known about the learner."""
        bundle = (
            script if isinstance(script, ScriptBundle) else ScriptBundle(script=script)
        )
        user_memory: dict[str, Any] = {}
        if user_id and self.memory_store is not None:
            user_memory = await self.memory_store.load(user_id)
        return Session(
            script=bundle,
            user_id=user_id,
            listen_mode=listen_mode,
            memory=dict(memory or {}),
            user_memory=user_memory,
        )

    # -- turns -------------------------------------------------------------------------------

    async def run_turn(
        self,
        session: Session,
        turn: TurnInput | None = None,
        *,
        memory_deleted_keys: frozenset[str] = frozenset(),
        replaying_input: bool = False,
    ) -> AsyncIterator[Event]:
        """Run one turn of a session and stream its events.

        One `Engine` serves any number of sessions concurrently: the model, prompts and tools on
        it are read-only, and everything that changes lives on the `Session`.

        A single `Session` is not concurrency-safe. Two overlapping `run_turn` calls on the same
        session both pass the pending check, both call the model, and leave duplicated pending
        interactions behind, so the host must serialize turns per session -- a learner with the
        lesson open in two tabs is the case that matters.
        """
        if session.finished:
            # Terminal: a repeated or late request must not run the model on a finished lesson.
            yield TurnDone(reason="finished", usage=session.usage)
            return
        turn = turn or (StartTurn() if not session.started else ContinueTurn())
        script_text = session.script.all_text()
        uses_syntax = detect_syntax(script_text)
        script_questions = (
            authored_interaction_questions(session.script.script) if uses_syntax else ()
        )
        text_inputs = tuple(
            question for question in script_questions if question.placeholder
        )
        for pending in session.pending:
            pending.spec = normalize_script_text_input(pending.spec, script_questions)
            if pending.spec.question_owns_memory or pending.spec.generated_control:
                session.interaction_specs[pending.tool_call_id] = pending.spec
        deps = Deps(
            authored_text=session.script.all_text(),
            legacy_interact_args=self.legacy_interact_args,
            memory_deleted_keys=memory_deleted_keys,
            memory_current_inputs=(turn.text,)
            if isinstance(turn, MessageTurn) and not replaying_input
            else (),
            exercise_history=tuple(session.messages)
            if self.exercise_statistics
            else (),
            memory=session.memory,
            user_memory=session.user_memory,
            listen_mode=session.listen_mode,
            uses_syntax=uses_syntax,
            interaction_check=self.interaction_check,
            script_options=script_options(script_text) if uses_syntax else {},
            script_text_inputs=text_inputs,
            script_questions=script_questions,
            interaction_specs=session.interaction_specs,
            translated_controls=bool(self.output_language),
            literal_interaction_markup=authored_interaction_markup(script_text),
            # The lesson's own script only: a brief or a reference document may show `?[继续]`
            # as an example of the notation, which is not a pause in this lesson.
            no_pauses=(
                self.pauses_from_notation and script_pauses(session.script.script) == 0
            ),
            memory_keys=(
                collected_names(session.script.script)
                if self.memory_admission
                else None
            ),
            memory_reserved_keys=self.memory_reserved_keys,
            allowed_authored_question_keys=self.allowed_authored_question_keys,
            memory_readonly_prefixes=self.memory_readonly_prefixes,
            memory_request_check=self.memory_request_check,
            memory_recall_excluded_keys=collected_names(session.script.script),
            answer_hashes=session.answer_hashes,
            memory_recall_blocked_keys=memory_deleted_keys
            if replaying_input
            else frozenset(),
        )
        deps.history_len = len(session.messages) if session.started else 0
        deps.turn_starts_unasked = isinstance(turn, (StartTurn, MessageTurn))
        deps.parsed_controls = parsed_script(session.script) is not None
        if session.started and not session.pending:
            deps.interaction_markup_pending = _unanswered_interaction_markup(
                session.messages,
                deps.literal_interaction_markup,
            )
        deps.finished = _finished_in(session.messages)
        kwargs: dict[str, Any] = {"deps": deps, "usage_limits": self.limits}
        resumed: set[str] = set()
        prompt: str | None

        if not session.started:
            if isinstance(turn, InteractionResponseTurn):
                yield ErrorEvent(message="no interaction is pending on a new session")
                return
            initial = session.all_memory()
            session.initial_variables = {
                key: initial[key]
                for key in substitution_names(session.script)
                if key in initial
            }
            prompt = render_first_prompt(
                session.script,
                session.all_memory(),
                memory_limit=self.memory_context_limit,
                memory_priority=self.memory_reserved_keys,
            )
            if isinstance(turn, MessageTurn):
                prompt += f"\n\n{turn.text}"
            if self.memory_admission:
                session.request_inputs = (
                    [turn.text] if isinstance(turn, MessageTurn) else []
                )
        elif session.pending and self._unshowable(session.pending[0]):
            # A question saved before the host could refuse it, or refused by a host that has
            # learned something since. The learner has nothing on screen to answer it with, so
            # waiting for an answer would strand them for good: it goes back to the model as a
            # question never shown, to be asked again in a form that can be.
            self._set_aside_unshowable(session)
            if session.pending:
                pending = session.pending[0]
                yield InteractionRequest(id=pending.tool_call_id, spec=pending.spec)
                yield TurnDone(reason="interaction", usage=session.usage)
                return
            kwargs["deferred_tool_results"] = DeferredToolResults(
                calls=dict(session.answers)
            )
            resumed.update(session.answers)
            prompt = None
        elif session.pending:
            if not isinstance(turn, InteractionResponseTurn):
                yield ErrorEvent(
                    message="an interaction is pending; send interaction.response"
                )
                return
            pending = self._pick_pending(session, turn.id)
            if pending is None:
                yield ErrorEvent(message=f"unknown interaction id {turn.id!r}")
                return
            submitted = turn.answer()
            answer = normalize_answer(pending.spec, submitted)
            if not answer_is_usable(pending.spec, answer):
                # Resuming here would hand the model "continued without answering" and let a
                # question the script requires be skipped, so keep it pending and ask again.
                yield ErrorEvent(
                    message=f"interaction {pending.tool_call_id!r} needs an answer",
                    retryable=True,
                )
                yield InteractionRequest(
                    id=pending.tool_call_id, spec=pending.spec, asked_before=True
                )
                yield TurnDone(reason="interaction", usage=session.usage)
                return
            session.answers[pending.tool_call_id] = format_answer_for_model(answer)
            if self.memory_admission:
                session.request_inputs.extend(_free_text_inputs(pending.spec, answer))
                if not replaying_input:
                    deps.memory_current_inputs += tuple(
                        _free_text_inputs(pending.spec, answer)
                    )
            key = pending.spec.variable
            if (
                pending.spec.can_store_answer
                and key
                and not key.startswith(deps.memory_readonly_prefixes)
                and (
                    deps.memory_keys is None
                    or key in deps.memory_keys
                    or (
                        pending.spec.question_owns_memory
                        and key == pending.spec.question
                    )
                )
            ):
                value = stored_value(pending.spec, answer)
                if value is not None:
                    session.record_answer(key, value)
                    yield MemoryUpdated(
                        key=key,
                        value=value,
                        source="interaction",
                    )
            session.pending = [
                p for p in session.pending if p.tool_call_id != pending.tool_call_id
            ]
            # The next question is about to be shown; one the host cannot show is set aside
            # here too, not left for the learner to face.
            self._set_aside_unshowable(session)
            if session.pending:
                # The model raised several interactions in one turn. Ask the next one and wait:
                # pydantic-ai rejects a resume that leaves any deferred call unanswered, so the
                # model only runs again once every one of them has an answer.
                pending = session.pending[0]
                yield InteractionRequest(id=pending.tool_call_id, spec=pending.spec)
                yield TurnDone(reason="interaction", usage=session.usage)
                return
            kwargs["deferred_tool_results"] = DeferredToolResults(
                calls=dict(session.answers)
            )
            resumed.update(session.answers)
            prompt = None
        elif session.answers:
            # A previous resume never reached the model (a network error, a rate limit). The
            # answers are still here, so send them again. Without this the unanswered deferred
            # call stays in the history and every later turn fails on it, with no interaction
            # left to show the learner -- stuck for good.
            kwargs["deferred_tool_results"] = DeferredToolResults(
                calls=dict(session.answers)
            )
            resumed.update(session.answers)
            prompt = None
        else:
            if isinstance(turn, InteractionResponseTurn):
                yield ErrorEvent(message="no interaction is pending")
                return
            if isinstance(turn, MessageTurn):
                prompt = turn.text
            elif deps.interaction_markup_pending:
                prompt = MARKUP_CONTINUE_PROMPT
            else:
                prompt = CONTINUE_PROMPT
            if self.memory_admission and not (
                session.interrupted and isinstance(turn, ContinueTurn)
            ):
                session.request_inputs = (
                    [turn.text] if isinstance(turn, MessageTurn) else []
                )
        deps.request_inputs = tuple(session.request_inputs)
        if (
            prompt is not None
            and self.turn_limit
            and session.turn >= self.turn_limit
            and not (session.interrupted and isinstance(turn, ContinueTurn))
        ):
            # Out of turns: end the lesson rather than teach another one. Marked finished so a
            # reload does not start it over, and reported as finished rather than as an error --
            # everything the learner was taught stands, and the host reads this as a lesson that
            # is over.
            #
            # Only a new turn of teaching is refused. A `prompt` of None means this call is
            # finishing something already begun: the learner answering the question the last turn
            # asked, or a resume that never reached the model. Refusing those would throw away an
            # answer the script requires -- along with the memory it sets -- and would turn one
            # network failure on the last turn into a lesson that can never be continued.
            # Continuing saved partial teaching is also finishing an interrupted turn,
            # even though its deferred answers are already paired in the saved history.
            session.finished = True
            yield TurnDone(reason="finished", usage=session.usage)
            return

        deps.resuming_interaction = bool(resumed)
        deps.feedback_contract = self.feedback_contract
        for message in session.messages:
            for part in message.parts:
                if (
                    isinstance(part, ToolCallPart)
                    and part.tool_name == "interact"
                    and part.tool_call_id in resumed
                ):
                    spec = session.interaction_specs.get(part.tool_call_id)
                    if spec is None:
                        try:
                            spec = InteractionSpec.model_validate(part.args_as_dict())
                        except (TypeError, ValueError):
                            continue
                    if (
                        deps.memory_keys is not None
                        and spec.variable not in deps.memory_keys
                        and not spec.question_owns_memory
                    ):
                        spec = spec.model_copy(update={"variable": None})
                    spec = normalize_script_text_input(spec, script_questions)
                    if spec.type != "text":
                        continue
                    # Eligibility comes from the original text control, not the
                    # transport label: the browser returns text in `values`.
                    original = session.answers.get(part.tool_call_id)
                    if not isinstance(original, str):
                        continue
                    prefix = next(
                        (
                            p
                            for p in ("Learner wrote: ", "Learner chose: ")
                            if original.startswith(p)
                        ),
                        None,
                    )
                    if prefix is None:
                        continue
                    deps.direction_answers[part.tool_call_id] = original[len(prefix) :]
                    deps.direction_inputs[part.tool_call_id] = spec
                    section = authored_answer_section(session.script.script, spec)
                    if section is not None:
                        deps.direction_sections[part.tool_call_id] = section
        deps.stream_answer_feedback = (
            self.stream_answer_feedback
            and deps.feedback_contract
            and len(deps.direction_sections) == 1
            and not self.buffer_model_responses
        )
        if session.started:
            kwargs["message_history"] = (
                project_memory_history(
                    session.messages,
                    session.script,
                    limit=self.memory_context_limit,
                    priority=self.memory_reserved_keys,
                )
                if self.memory_context_limit is not None
                else session.messages
            )
            if self.recall_history_compaction:
                kwargs["message_history"] = compact_recall_history(
                    kwargs["message_history"]
                )
            if self.prompts.answer_review and resumed:
                deps.authored_answer_reference = authored_answer_reference(
                    kwargs["message_history"],
                    session.script.script,
                    resumed,
                    memory_keys=deps.memory_keys,
                    interaction_specs=session.interaction_specs,
                )
            if self.memory_recall and prompt is not None:
                notice = current_recall_notice(
                    kwargs["message_history"],
                    session.all_memory(),
                    excluded=recall_exclusions(deps),
                )
                if notice:
                    # This is host context, not accepted learner input or permission to write.
                    # Keep request_inputs and memory_current_inputs verbatim above.
                    prompt = (
                        "<memory_context>Host memory revalidation for this turn only.\n"
                        + notice
                        + "\n</memory_context>\n\n"
                        + prompt
                    )

        segmenter = Segmenter() if session.listen_mode else None
        seg_state: dict[str, Any] = {"n": 0, "id": None, "narration": []}
        session.turn += 1
        # Text sent to the learner so far this turn, and whether text may still go out once the
        # model has called `finish` (settled the first time that call is seen).
        #
        # Whitespace does not count as content delivered to the learner. A newline must not
        # suppress the closing line.
        delivered = 0
        speak_after_finish: bool | None = None

        # A turn the host began by telling the model to carry on. The previous turn ended with
        # nothing left to deliver as far as the model was concerned, and the host could not tell;
        # so what this turn writes may be nothing new -- see `_repeats_previous_turn` -- and that
        # is known only once it has been written. Text is therefore held back for as long as it
        # reads as something the previous turn already said, and released the moment it differs.
        # A turn with something new to say loses nothing but a few characters' worth of delay; one
        # that says the previous turn again is never shown. It was: a learner on the simulation
        # environment watched a lesson's last piece appear a second time and only then stop.
        #
        # Anywhere in the previous turn, not only its start. A model with nothing left often
        # writes the previous turn's closing line again and then calls `finish`: the learner read
        # "理解「名字指向什么」是同一件事。" twice in a row (boundary lesson 6-3, 2026-09-24),
        # and "你选了……" twice on 4-2.
        #
        # And never less than its opening `_CONTINUE_HOLD_CHARS`, new or not: a model with
        # nothing left announces it before calling `finish`, and whatever is still held when that
        # call comes is dropped with the turn.
        carried_on = isinstance(turn, ContinueTurn) and prompt is not None
        previous = (
            _previous_turn_text(session.messages, deps.history_len)
            if carried_on
            else ""
        )
        final_line = final_preserved_line(session.script.script) if carried_on else None
        if final_line is not None:
            # Use the prompt's substitution rules, and keep both original and rendered
            # uniqueness checks: distinct author blocks can render to the same text.
            final_line = final_preserved_line(
                substitute_variables(
                    session.script.script,
                    session.all_memory(),
                    collected=collected_names(session.script.script),
                )
            )
        final_line_text = (
            "".join(_display_text(final_line).split()) if final_line else ""
        )
        previous_raw = (
            _previous_turn_text(
                session.messages, deps.history_len, keep_whitespace=True
            )
            if carried_on
            else ""
        )
        held: list[tuple[int, str]] = []
        held_text = ""
        holding = carried_on
        hold_floor = _CONTINUE_HOLD_CHARS if carried_on else 0
        # The same, within a turn: a pause the script did not write is answered with `NO_PAUSE`,
        # which tells the model to go on -- and one that had delivered the whole lesson wrote it
        # all again (general-education course, 2026-09-24). From that answer on, text is held
        # back while it reads as something this turn already said.
        said: list[str] = []
        shown: list[str] = []
        response_index = 0
        response_shown_start = 0
        shown_response = 0
        # What the learner sees of each response whose tool call or output was rejected, as
        # written and as read, and the retried response's text held back while it reads as
        # one of them again. See `_retry_output`. `retry_dropped` is the start of the current
        # response left out as such a repeat: still on screen, so still part of what it says.
        retry_said: list[str] = []
        retry_reads: list[str] = []
        retry_holding = False
        retry_held: list[str] = []
        retry_dropped = ""
        after_pause = False
        history_saved = False
        was_interrupted = session.interrupted
        markup = InteractionMarkupFilter(deps.literal_interaction_markup)
        markup_noticed = False
        # Portable hosts may buffer an answer-feedback response. The course host
        # streams ordinary prose and validates structured hints and actions separately.
        buffer_direction = self.buffer_model_responses or (
            bool(deps.direction_sections) and not deps.stream_answer_feedback
        )
        direction_chunks: list[str] = []
        feedback_response: ModelResponse | None = None
        feedback_completed: set[str] = set()

        def _closing_was_shown() -> bool:
            """Require a complete standalone closing line in the latest displayed text."""
            return (
                bool(final_line_text)
                and _last_display_line("".join(shown) if shown else previous_raw)
                == final_line_text
            )

        def _held_output(*, trim_repeat: bool = False) -> str:
            """Hide only a single displayed closing line that was already shown."""
            # Every held-text release uses the same display comparison, including an
            # unscripted pause. Hiding a repeat never changes completion state.
            chunks = [chunk for _, chunk in held]
            text = "".join(chunks)
            if _closing_was_shown():
                lines = [
                    line for line in _display_text(text).splitlines() if line.strip()
                ]
                if "".join("".join(lines).split()) == final_line_text:
                    # The generic repeat trimmer also removes whitespace. Keep changed
                    # line boundaries here so it cannot erase a multiline closing.
                    return "" if len(lines) == 1 else text
            return _after_the_repeat(chunks, previous) if trim_repeat else text

        def _out(text: str, response: int) -> list[Event]:
            """Deliver text and track what this turn has sent to the learner."""
            nonlocal delivered, shown_response
            if response != shown_response and shown:
                text = _response_separator(shown, text) + text
            shown_response = response
            visible_length = _visible_length(text)
            delivered += visible_length
            if deps.stream_answer_feedback and visible_length:
                deps.feedback_response_displayed = True
                deps.feedback_text_delivered = True
            said.append("".join(text.split()))
            shown.append(text)
            out: list[Event] = [ContentDelta(text=text)]
            if segmenter:
                out.extend(self._segment(segmenter.feed(text), seg_state, session))
            return out

        def _release_held(remaining: str) -> list[Event]:
            """Release the retained suffix without losing its response boundaries."""
            skip = sum(len(chunk) for _, chunk in held) - len(remaining)
            out: list[Event] = []
            for response, group in groupby(held, key=lambda item: item[0]):
                text = "".join(chunk for _, chunk in group)
                if len(text) > skip:
                    out.extend(_out(text[skip:], response))
                skip = max(0, skip - len(text))
            held.clear()
            return out

        def _display(text: str) -> list[Event]:
            """Hold potential repeats until they are known or diverge into new content."""
            nonlocal holding, held_text
            if not holding:
                return _out(text, response_index)
            if held and held[-1][0] != response_index:
                # Repeat trimming reads the same line boundaries as delivery.
                prior_response, prior_chunk = held[-1]
                previous_chunks = [*shown, *(chunk for _, chunk in held)]
                held[-1] = (
                    prior_response,
                    prior_chunk + _response_separator(previous_chunks, text),
                )
            held.append((response_index, text))
            held_text += "".join(text.split())
            if _closing_was_shown():
                candidate = "".join(chunk for _, chunk in held)
                compared = "".join(_display_text(candidate, complete=False).split())
                # An unfinished inline construct can change its display when completed.
                # The author's exact source prefix still identifies that closing safely.
                source_prefix = re.sub(
                    r"^!?={3,}", "", re.sub(r"!?=*\Z", "", candidate).lstrip()
                )
                if final_line_text.startswith(compared) or (
                    final_line is not None
                    and "".join(final_line.split()).startswith(
                        "".join(source_prefix.split())
                    )
                ):
                    return []
            if len(held_text) < hold_floor or held_text in previous:
                return []
            holding = False
            return _release_held(_held_output(trim_repeat=True))

        def _retry_output(text: str) -> list[Event]:
            """Leave out what a retried response writes again of the rejected one.

            Streamed prose is already on the learner's screen when a tool call in its
            response is rejected, and the model asked again often starts over with the
            same words -- a question stem shown twice, or once per rejection. Text is held
            while it reads as the start of what was shown; the repeated lines or sentences
            are dropped when it diverges, and all of it when the response goes on to its
            tool call without diverging.
            """
            nonlocal retry_holding, retry_dropped
            if not retry_holding:
                return _display(text)
            retry_held.append(text)
            held_raw = "".join(retry_held)
            read = _read_retry_prose(held_raw)
            if any(rejected.startswith(read) for rejected in retry_reads):
                return []
            retry_holding = False
            retry_held.clear()
            remaining = _after_retried_repeat(held_raw, retry_said)
            retry_dropped = held_raw[: len(held_raw) - len(remaining)]
            return _display(remaining) if remaining else []

        def _settle_retry() -> list[Event]:
            """End the hold: drop a whole repeat, and show anything else held."""
            nonlocal retry_holding, retry_dropped
            if not retry_holding:
                return []
            held_raw = "".join(retry_held)
            retry_holding = False
            retry_held.clear()
            if not held_raw.strip() or _repeats_whole(held_raw, retry_said):
                retry_dropped = held_raw
                return []
            remaining = _after_retried_repeat(held_raw, retry_said)
            retry_dropped = held_raw[: len(held_raw) - len(remaining)]
            return _display(remaining) if remaining.strip() else []

        def _markup_output(displayed: str) -> list[Event]:
            """Keep the first suppressed question pending across intervening tools."""
            nonlocal markup_noticed
            if markup.invalid and not markup_noticed:
                deps.interaction_markup_pending = True
                markup_noticed = True
            return _retry_output(displayed) if displayed else []

        def _text(text: str, *, from_model: bool = False) -> list[Event]:
            if from_model and deps.feedback_repair_tools is not None:
                return []
            if buffer_direction:
                direction_chunks.append(text)
                return []
            return _markup_output(markup.feed(text))

        def _release_direction_chunks() -> list[Event]:
            """Release unchanged ordinary text once this response has no direction call."""
            released: list[Event] = []
            for chunk in direction_chunks:
                released.extend(_markup_output(markup.feed(chunk)))
            direction_chunks.clear()
            return released

        def _flush_markup() -> list[Event]:
            return _markup_output(markup.flush())

        def _settle_markup() -> list[Event]:
            return _markup_output(markup.settle())

        if deps.stream_answer_feedback and deps.direction_sections:
            # A streamed feedback response with no terminal tool is retried by the output
            # validator, whose per-run budget defaults to one: too few for both repairs.
            # Only answer-feedback turns get more; other output retries stay bounded.
            kwargs["retries"] = {"output": FEEDBACK_TOOL_RETRIES}
        try:
            async with self.agent.run_stream_events(prompt, **kwargs) as events:
                async for ev in events:
                    if (
                        isinstance(ev, PartStartEvent)
                        and ev.index == 0
                        and (deps.direction_sections or self.buffer_model_responses)
                    ):
                        # A validator can retry ordinary text without calling a tool.
                        # Preserve those original chunks before the next response.
                        if self.buffer_model_responses:
                            direction_chunks.clear()
                            feedback_response = None
                            feedback_completed.clear()
                        elif deps.feedback_contract and deps.feedback_review is None:
                            direction_chunks.clear()
                        else:
                            for e in _release_direction_chunks():
                                yield e
                        buffer_direction = not deps.stream_answer_feedback
                        deps.feedback_response_displayed = False
                    # FinishAfterTools stops the run after an accepted completion batch. Keep
                    # text already streamed in that response, including a closing line placed
                    # after the tool call, without requesting another closing response.
                    #
                    # Unless the turn has delivered nothing yet. A model that calls `finish`
                    # first and writes the closing line after it has still written the closing
                    # line, and a learner who is sent nothing for the turn has been robbed of
                    # it. Decided once, when the call is first seen: deciding it per chunk would
                    # let the first chunk through and cut the rest off mid-sentence.
                    #
                    # Not on a turn the host carried on, though. The closing line was written
                    # by the turn before, or the model would not have stopped there; a model
                    # that calls `finish` first on being told to carry on has nothing left, and
                    # what it writes after that is a farewell, an announcement that the lesson
                    # is over, or the closing line again -- each of which a learner has read.
                    # Text held back so far was the previous turn again, and is dropped with it.
                    if (
                        deps.finished is not None
                        and speak_after_finish is None
                        and not (
                            self.buffer_model_responses
                            and buffer_direction
                            and _visible_length("".join(direction_chunks))
                        )
                    ):
                        speak_after_finish = delivered == 0 and not carried_on
                        if after_pause and held:
                            # Held since the pause and still this turn's own words: a repeat,
                            # unless too short to be one.
                            if len(held_text) < _REPEAT_FLOOR_CHARS and (
                                released := _held_output()
                            ):
                                for e in _release_held(released):
                                    yield e
                            holding = False
                            held.clear()
                        elif carried_on:
                            held.clear()
                    silent = deps.finished is not None and not speak_after_finish
                    if isinstance(ev, PartStartEvent) and ev.index == 0:
                        # A new response ends a rejected block the previous one left open,
                        # including one rejected by output validation with no tool event.
                        for e in _flush_markup():
                            yield e
                        for e in _settle_retry():
                            yield e
                        request = next(
                            (
                                m
                                for m in reversed(events.new_messages())
                                if isinstance(m, ModelRequest)
                            ),
                            None,
                        )
                        if request is not None and any(
                            isinstance(part, RetryPromptPart) for part in request.parts
                        ):
                            # Asked again after a rejection: what the rejected response
                            # showed stays on screen, and text it left held back on a continue
                            # is still to be shown. Each rejection is matched on its own, with
                            # any start of it left out as a repeat of an earlier one.
                            rejected = (
                                retry_dropped
                                + "".join(shown[response_shown_start:])
                                + "".join(
                                    chunk for at, chunk in held if at == response_index
                                )
                            )
                            if rejected.strip():
                                retry_said.append(rejected)
                                # Compared as read: a retry may drop or add Markdown escapes.
                                retry_reads.append(_read_retry_prose(rejected))
                        else:
                            retry_said.clear()
                            retry_reads.clear()
                        retry_holding = bool(retry_said)
                        retry_dropped = ""
                        response_index += 1
                        response_shown_start = len(shown)
                    if isinstance(ev, PartStartEvent) and isinstance(ev.part, TextPart):
                        # A later text part of the same response can still carry that
                        # block's parameter body, so it is only settled here.
                        for e in _settle_markup():
                            yield e
                        if ev.part.content and not silent:
                            for e in _text(ev.part.content, from_model=True):
                                yield e
                    elif (
                        isinstance(ev, PartDeltaEvent)
                        and isinstance(ev.delta, TextPartDelta)
                        and not silent
                    ):
                        for e in _text(ev.delta.content_delta, from_model=True):
                            yield e
                    elif isinstance(ev, FunctionToolCallEvent):
                        if ev.part.tool_call_id in resumed:
                            continue
                        direction_call = None
                        if buffer_direction or deps.stream_answer_feedback:
                            response = next(
                                (
                                    m
                                    for m in reversed(events.new_messages())
                                    if isinstance(m, ModelResponse)
                                ),
                                None,
                            )
                            problem = (
                                feedback_response_problem(deps, response)[0]
                                if response is not None
                                else None
                            )
                            if response is not None:
                                direction_call = next(
                                    (
                                        p
                                        for p in response.parts
                                        if isinstance(p, ToolCallPart)
                                        and has_direction(p)
                                    ),
                                    None,
                                )
                            if problem or direction_call is not None:
                                # Interact validates the structured call separately
                                # from any prose already streamed by the host.
                                direction_chunks.clear()
                                if problem and response is not None:
                                    deps.hide_feedback_response(response)
                            elif (
                                deps.feedback_contract or self.buffer_model_responses
                            ) and response is not None:
                                # Validation is not tool success: later interaction guards
                                # and argument checks can still request a retry.
                                if response is not feedback_response:
                                    feedback_response = response
                                    feedback_completed.clear()
                            else:
                                for e in _release_direction_chunks():
                                    yield e
                                buffer_direction = False
                        for e in _flush_markup():
                            yield e
                        for e in _settle_retry():
                            yield e
                        if (
                            deps.stream_answer_feedback
                            and direction_call is not None
                            and deps.feedback_response_displayed
                        ):
                            deps.displayed_direction_prose[
                                direction_call.tool_call_id
                            ] = "".join(shown[response_shown_start:])
                        yield ToolCall(
                            id=ev.part.tool_call_id,
                            name=ev.part.tool_name,
                            args=ev.part.args_as_dict(),
                        )
                    elif isinstance(ev, FunctionToolResultEvent):
                        if ev.part.tool_call_id in resumed:
                            continue
                        if feedback_response is not None:
                            calls = {
                                p.tool_call_id: p
                                for p in feedback_response.parts
                                if isinstance(p, ToolCallPart)
                            }
                            if ev.part.tool_call_id in calls:
                                if isinstance(ev.part, RetryPromptPart):
                                    deps.hide_feedback_response(feedback_response)
                                    direction_chunks.clear()
                                    feedback_response = None
                                else:
                                    feedback_completed.add(ev.part.tool_call_id)
                                    if feedback_completed == calls.keys():
                                        _, review = feedback_response_problem(
                                            deps, feedback_response
                                        )
                                        deps.accept_feedback_response(
                                            feedback_response, review
                                        )
                                        for e in _release_direction_chunks():
                                            yield e
                                        buffer_direction = False
                                        feedback_response = None
                        if (
                            ev.part.tool_name == "interact"
                            and getattr(ev.part, "content", None) == NO_PAUSE
                        ):
                            # What was held so far came before the pause, and the model moved
                            # on from it: it is shown, unless it was a repeat -- the lesson written
                            # again after one untaken pause, and then a second pause.
                            if held:
                                for e in _release_held(_held_output(trim_repeat=True)):
                                    yield e
                            previous = (previous if carried_on else "") + "".join(said)
                            held_text = ""
                            holding = after_pause = True
                            hold_floor = 0
                        if ev.part.tool_name == "finish":
                            continue
                        if ev.part.tool_name == "remember":
                            while deps.memory_updates:
                                scope, key, value = deps.memory_updates.pop(0)
                                yield MemoryUpdated(
                                    key=key, value=value, scope=scope, source="tool"
                                )
                        else:
                            yield ToolResult(
                                id=ev.part.tool_call_id,
                                name=ev.part.tool_name or "",
                                content=getattr(ev.part, "content", None),
                            )
                    elif isinstance(ev, AgentRunResultEvent):
                        if feedback_response is not None:
                            calls = {
                                p.tool_call_id
                                for p in feedback_response.parts
                                if isinstance(p, ToolCallPart)
                            }
                            deferred = (
                                {call.tool_call_id for call in ev.result.output.calls}
                                if isinstance(ev.result.output, DeferredToolRequests)
                                else set()
                            )
                            if calls <= feedback_completed | deferred:
                                _, review = feedback_response_problem(
                                    deps, feedback_response
                                )
                                deps.accept_feedback_response(feedback_response, review)
                            else:
                                deps.hide_feedback_response(feedback_response)
                                direction_chunks.clear()
                            feedback_response = None
                        if buffer_direction:
                            if deps.direction_rendered or (
                                deps.feedback_contract and deps.feedback_review is None
                            ):
                                direction_chunks.clear()
                            else:
                                for e in _release_direction_chunks():
                                    yield e
                            buffer_direction = False
                        for e in _flush_markup():
                            yield e
                        for e in _settle_retry():
                            yield e
                        result = ev.result
                        # A resumed request may use a projected copy of an old initial prompt.
                        # Keep its original saved evidence and append only this run's messages.
                        session.messages = (
                            [
                                *session.messages,
                                *direction_history(
                                    without_answer_reference(
                                        result.new_messages(),
                                        deps.authored_answer_reference,
                                    ),
                                    deps.direction_rendered,
                                    deps.hidden_feedback_responses,
                                    displayed_prose=deps.displayed_direction_prose,
                                ),
                            ]
                            if session.started
                            and (
                                self.memory_context_limit is not None
                                or self.recall_history_compaction
                                or deps.resuming_interaction
                            )
                            else list(result.all_messages())
                        )
                        session.messages = language_request_history(
                            session.messages, None
                        )
                        if self.buffer_model_responses:
                            session.messages = direction_history(
                                session.messages,
                                deps.direction_rendered,
                                deps.hidden_feedback_responses,
                                displayed_prose=deps.displayed_direction_prose,
                            )
                        history_saved = True
                        direction_pending: set[str] = set()
                        if isinstance(result.output, DeferredToolRequests):
                            for call in result.output.calls:
                                if call.tool_call_id in deps.direction_rendered:
                                    spec = InteractionSpec.model_validate(
                                        result.output.metadata.get(
                                            call.tool_call_id, {}
                                        )
                                    )
                                    session.pending.append(
                                        PendingInteraction(call.tool_call_id, spec)
                                    )
                                    if (
                                        spec.question_owns_memory
                                        or spec.generated_control
                                    ):
                                        session.interaction_specs[call.tool_call_id] = (
                                            spec
                                        )
                                    direction_pending.add(call.tool_call_id)
                        repeated = carried_on and _repeats_previous_turn(
                            session.messages,
                            deps.history_len,
                            interrupted=was_interrupted,
                        )
                        # Repeating a failed stream's partial teaching proves nothing
                        # about whether the rest of the script has been delivered.
                        session.interrupted = (
                            was_interrupted
                            and repeated
                            and not isinstance(result.output, DeferredToolRequests)
                            and deps.finished is None
                        )
                        if after_pause and holding and held:
                            # Everything written since the pause was this turn over again. It is
                            # not shown, but it does not end the lesson either: the model may have
                            # paused before the script's end, and a repeat says only that this
                            # response added nothing. The host carries the lesson on, and a
                            # model with nothing left calls `finish` then.
                            for e in _release_held(_held_output(trim_repeat=True)):
                                yield e
                        elif held and not repeated:
                            # Still reading as the previous turn when the turn ended, but too
                            # little of it to be taken as a repeat: it is the model's text, and
                            # nothing says it was not meant. Held only for its length, and new
                            # after a repeat of the previous turn: the new part.
                            holding = False
                            released = _held_output(
                                trim_repeat=held_text not in previous
                            )
                            for e in _release_held(released):
                                yield e
                        held.clear()
                        holding = False
                        # Only now are the answers safely part of the history; clearing them any
                        # earlier would lose them if the request failed.
                        session.answers = {}
                        if not session.interrupted:
                            session.request_inputs = []
                        session.usage = accumulate_usage(session.usage, result.usage)
                        prepared_events: list[Event] = []
                        for call_id in direction_pending:
                            direction = deps.direction_rendered[call_id]
                            if call_id in deps.displayed_direction_prose:
                                direction = "\n\n" + direction
                            prepared_events.extend(_text(direction))
                        prepared_events.extend(_flush_markup())
                        prepared_content = "".join(shown)
                        for event in prepared_events:
                            if direction_pending and isinstance(event, ContentDelta):
                                yield event.model_copy(
                                    update={"prepared_content": prepared_content}
                                )
                            else:
                                yield event
                        if segmenter:
                            for e in self._segment(
                                segmenter.finish(), seg_state, session, final=True
                            ):
                                yield e
                        if isinstance(result.output, DeferredToolRequests):
                            # Every question here was asked before `finish`, if the model called
                            # it at all: `interact` defers nothing once the lesson is over. Asked
                            # in the same response as `finish`, the script's last question is
                            # still the learner's to answer, and the turn that takes the answer
                            # ends the lesson (see `_finished_in`).
                            for call in result.output.calls:
                                spec = InteractionSpec.model_validate(
                                    result.output.metadata.get(call.tool_call_id, {})
                                )
                                pending = PendingInteraction(call.tool_call_id, spec)
                                if call.tool_call_id not in direction_pending:
                                    session.pending.append(pending)
                                if spec.question_owns_memory:
                                    session.interaction_specs[call.tool_call_id] = spec
                                yield InteractionRequest(
                                    id=pending.tool_call_id, spec=spec
                                )
                            yield TurnDone(reason="interaction", usage=session.usage)
                        elif deps.finished is not None:
                            # The lesson is over, whatever the model did after saying so. Given
                            # the `finish` result it sometimes started the lesson again and asked
                            # its first question once more: taken as a question, that kept a
                            # finished lesson going, every answer followed by the same lesson and
                            # the same question (general-education course, 2026-09-24).
                            session.finished = True
                            yield TurnDone(
                                reason="finished",
                                usage=session.usage,
                                summary=deps.finished,
                            )
                        elif repeated and not session.interrupted:
                            # Told to carry on, the model wrote the previous turn over again.
                            # There is nothing left in the script for it to deliver, whether or
                            # not it says so; carrying on again would only produce a third copy.
                            # Only a host-initiated continue counts. A learner who asked for
                            # something to be repeated has been given exactly what they asked for.
                            session.finished = True
                            yield TurnDone(reason="finished", usage=session.usage)
                        else:
                            yield TurnDone(reason="end", usage=session.usage)
        # Surface any failure to the host and keep the session usable.
        except Exception as exc:
            if buffer_direction and direction_chunks:
                # Earlier pages may already be visible. Preserve their recovery
                # history without including the current undisplayed response.
                response = next(
                    (
                        m
                        for m in reversed(events.new_messages())
                        if isinstance(m, ModelResponse)
                    ),
                    None,
                )
                if response is not None:
                    deps.hide_feedback_response(response)
            if delivered and not history_saved:
                # The stream may fail after teaching has reached the learner. Keep the
                # interrupted run, including accepted answers and completed tool results,
                # so a retry can continue rather than replay that teaching. Appending only
                # new messages also preserves original evidence behind history projections.
                new_messages = events.new_messages()
                interrupted_response = deps.interrupted_feedback_response
                if (
                    deps.stream_answer_feedback
                    and new_messages
                    and isinstance(tail := new_messages[-1], ModelResponse)
                    and tail.state == "interrupted"
                ):
                    # A transport error leaves the raw partial response in SDK history.
                    interrupted_response = tail
                    new_messages.pop()
                if (
                    interrupted_response is not None
                    and deps.feedback_response_displayed
                    and any(
                        isinstance(part, TextPart)
                        for part in interrupted_response.parts
                    )
                    and (visible := "".join(shown[response_shown_start:]))
                ):
                    # Keep only what reached the learner. Unfinished tools never ran.
                    new_messages.append(
                        replace(interrupted_response, parts=[TextPart(visible)])
                    )
                session.messages = [
                    *session.messages,
                    *direction_history(
                        without_answer_reference(
                            new_messages, deps.authored_answer_reference
                        ),
                        deps.direction_rendered,
                        deps.hidden_feedback_responses,
                        displayed_prose=deps.displayed_direction_prose,
                    ),
                ]
                session.messages = language_request_history(session.messages, None)
                session.answers = {}
                session.usage = accumulate_usage(session.usage, events.usage)
                session.interrupted = True
            if deps.finished is not None:
                # The lesson had ended before this failure -- typically a model that kept calling
                # tools after `finish` until the request limit stopped it. What came after the
                # end was never shown, and the end stands.
                session.finished = True
                session.interrupted = False
                yield TurnDone(
                    reason="finished", usage=session.usage, summary=deps.finished
                )
                return
            budget_exceeded = isinstance(exc, InputBudgetExceededError)
            if budget_exceeded:
                # A refused request cannot consume the backstop and eventually complete a lesson.
                session.turn -= 1
            yield ErrorEvent(
                message=f"{type(exc).__name__}: {exc}",
                retryable=not budget_exceeded,
                code="input_budget_exceeded" if budget_exceeded else None,
                error_type=type(exc).__name__,
                error_reason=(
                    exc.reason if isinstance(exc, FeedbackRepairError) else None
                ),
            )
            return
        finally:
            if (
                session.user_id
                and self.memory_store is not None
                and (
                    any(scope == "user" for scope, _, _ in deps.memory_updates)
                    or session.user_memory
                )
            ):
                await self.memory_store.save(session.user_id, session.user_memory)

    def _set_aside_unshowable(self, session: Session) -> None:
        """Resolve, as never shown, every question at the head of the queue the host cannot show.

        Only the head is shown next, so only a run of unshowable questions there matters; they
        are all resolved at once so the learner is never handed one of them.
        """
        while session.pending and (unshowable := self._unshowable(session.pending[0])):
            stale = session.pending.pop(0)
            session.answers[stale.tool_call_id] = (
                f"The learner was never shown this question, so nothing was answered: "
                f"{unshowable}. Ask it again with `interact`, written so that it can be shown."
            )

    def _unshowable(self, pending: PendingInteraction) -> str | None:
        """Why the host cannot show this pending question, or None if it can (or cannot say)."""
        return self.interaction_check(pending.spec) if self.interaction_check else None

    @staticmethod
    def _pick_pending(
        session: Session, tool_call_id: str | None
    ) -> PendingInteraction | None:
        if tool_call_id is None:
            return session.pending[0] if session.pending else None
        return next(
            (p for p in session.pending if p.tool_call_id == tool_call_id), None
        )

    @staticmethod
    def _segment(
        pieces: Iterable[SegmentPiece],
        state: dict[str, Any],
        session: Session,
        final: bool = False,
    ) -> list[Event]:
        out: list[Event] = []
        for piece in pieces:
            if isinstance(piece, Narration):
                if state["id"] is None:
                    state["n"] += 1
                    state["id"] = f"{session.id[:8]}-{session.turn}-{state['n']}"
                    out.append(SegmentStart(segment_id=state["id"], visual=None))
                state["narration"].append(piece.text)
                out.append(NarrationDelta(segment_id=state["id"], text=piece.text))
            else:  # Visual opens a new segment
                if state["id"] is not None:
                    out.append(
                        SegmentEnd(
                            segment_id=state["id"],
                            narration="".join(state["narration"]),
                        )
                    )
                state["n"] += 1
                state["id"] = f"{session.id[:8]}-{session.turn}-{state['n']}"
                state["narration"] = []
                out.append(SegmentStart(segment_id=state["id"], visual=piece))
        if final and state["id"] is not None:
            out.append(
                SegmentEnd(
                    segment_id=state["id"], narration="".join(state["narration"])
                )
            )
            state["id"] = None
            state["narration"] = []
        return out


class Runner:
    """Engine + session store: the shape a host calls from an HTTP handler."""

    def __init__(self, engine: Engine, store: SessionStore) -> None:
        """Pair an engine with the store its sessions live in."""
        self.engine = engine
        self.store = store

    async def new_session(self, script: ScriptBundle | str, **kw: object) -> Session:
        """Start a session for a script, seeded with what is already known about the learner."""
        session = await self.engine.new_session(script, **kw)
        await self.store.save(session)
        return session

    async def run(
        self, session_id: str, turn: TurnInput | None = None
    ) -> AsyncIterator[Event]:
        """Run one turn for a stored session and save it afterwards."""
        session = await self.store.load(session_id)
        if session is None:
            yield ErrorEvent(message=f"unknown session {session_id!r}")
            return
        try:
            async for ev in self.engine.run_turn(session, turn):
                yield ev
        finally:
            await self.store.save(session)
