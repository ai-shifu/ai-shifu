"""Join already decoded, adjacent text before LiteLLM builds model objects.

LiteLLM supplies complete lines or parsed server-sent events.
Keep its framing, protocol translation, usage accounting and error handling.
Only the contents of a run of otherwise identical plain deltas may change.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from pydantic_core import from_json, to_json

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from openai._streaming import ServerSentEvent

    Frame = str | ServerSentEvent

_CHAT = frozenset(
    (
        "id",
        "object",
        "model",
        "created",
        "choices",
        "system_fingerprint",
        "service_tier",
        "usage",
    )
)
_CHOICE = frozenset(("delta", "index", "finish_reason", "logprobs"))
_OUTPUT = frozenset(
    (
        "type",
        "item_id",
        "output_index",
        "content_index",
        "sequence_number",
        "delta",
        "logprobs",
    )
)
_CANDIDATE = frozenset(("responseId", "modelVersion", "candidates", "usageMetadata"))
_COUNTS = frozenset(("promptTokenCount", "candidatesTokenCount", "totalTokenCount"))
_UTC = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z")


def _index(value: object) -> bool:
    return type(value) is int and value >= 0


def _plain_field(data: dict) -> tuple[dict, str] | None:
    """Return the editable text field in a freshly decoded, single-choice event."""
    if data.get("object") == "chat.completion.chunk":
        if not _CHAT.issuperset(data) or data.get("usage") is not None:
            return None
        if not isinstance(data["id"], str) or not isinstance(data["model"], str):
            return None
        for key in ("service_tier", "system_fingerprint"):
            if data.get(key) is not None and not isinstance(data[key], str):
                return None
        if not _index(data["created"]):
            return None
        (choice,) = data["choices"]
        delta = choice["delta"]
        if (
            _CHOICE.issuperset(choice)
            and type(choice["index"]) is int
            and choice["index"] == 0
            and choice.get("logprobs") is None
            and choice.get("finish_reason") is None
            and len(delta) == 1
        ):
            return delta, "content"
    elif data.get("type") == "response.output_text.delta":
        if (
            _OUTPUT.issuperset(data)
            and isinstance(data["item_id"], str)
            and _index(data["output_index"])
            and _index(data["content_index"])
            and _index(data["sequence_number"])
            and data.get("logprobs") in (None, [])
        ):
            return data, "delta"
    elif data.get("type") == "content_block_delta":
        delta = data["delta"]
        if (
            len(data) == 3
            and _index(data["index"])
            and len(delta) == 2
            and delta["type"] == "text_delta"
        ):
            return delta, "text"
    elif "candidates" in data and _CANDIDATE.issuperset(data):
        for key in ("responseId", "modelVersion"):
            if key in data and not isinstance(data[key], str):
                return None
        if "usageMetadata" in data and data["usageMetadata"] is None:
            return None
        (choice,) = data["candidates"]
        content = choice["content"]
        (part,) = content["parts"]
        if (
            len(choice) == 2
            and type(choice["index"]) is int
            and choice["index"] == 0
            and len(content) == 2
            and content["role"] == "model"
            and len(part) == 1
        ):
            return part, "text"
    return None


@dataclass(slots=True)
class _Text:
    start: int
    end: int
    event: str | None
    data: dict
    container: dict
    key: str
    text: str
    sequence: int | None
    counts: dict | None
    timestamp: str = ""

    def follows(self, previous: _Text) -> bool:
        if (
            self.start != previous.end
            or self.event != previous.event
            or self.data != previous.data
        ):
            return False
        if self.sequence is not None and self.sequence != previous.sequence + 1:
            return False
        if self.timestamp and self.timestamp[:-1] < previous.timestamp[:-1]:
            return False
        # The SDK uses the latest cumulative usage. Keep its exact record,
        # and do not join a reset, a change in prompt cost or extra details.
        if self.counts is not None or previous.counts is not None:
            if not (self.counts and previous.counts):
                return False
            if self.counts["promptTokenCount"] != previous.counts["promptTokenCount"]:
                return False
            if (
                self.counts["candidatesTokenCount"]
                < previous.counts["candidatesTokenCount"]
            ):
                return False
        # The pinned SDK resets its repetition count for one or two
        # characters. Preserve longer repeats exactly as received.
        return self.text != previous.text or len(self.text) <= 2

    def render(self, text: str) -> str:
        self.container[self.key] = text
        if self.sequence is not None:
            self.data["sequence_number"] = self.sequence
        if self.counts is not None:
            self.data["usageMetadata"] = self.counts
        if self.timestamp:
            self.data["created_at"] = self.timestamp
        return to_json(self.data).decode()


def _line_field(data: dict) -> tuple[dict, str] | None:
    """Only unlabelled, incremental message or response records."""
    if (
        len(data) != 4
        or data.get("done") is not False
        or not isinstance(data.get("model"), str)
        or not data["model"]
        or not _UTC.fullmatch(data["created_at"])
    ):
        return None
    # These records carry a per-delta timestamp. Stay in the same second
    # and preserve the precise timestamp of the last contributing record.
    datetime.fromisoformat(data["created_at"])
    if "response" in data:
        return data, "response"
    message = data["message"]
    if len(message) == 2 and message.get("role") == "assistant":
        return message, "content"
    return None


def _text(
    start: int, end: int, event: str | None, payload: str, *, line: bool = False
) -> _Text | None:
    if len(payload) > 65536:
        return None
    try:
        data = from_json(payload, allow_inf_nan=False, cache_strings=False)
        if type(data) is not dict or (event and event != data.get("type")):
            return None
        field = _line_field(data) if line else _plain_field(data)
        if field is None:
            return None
        container, key = field
        text = container.pop(key)
        if not isinstance(text, str) or not text or "<" in text or ">" in text:
            return None
        sequence = data.pop("sequence_number", None)
        counts = data.pop("usageMetadata", None)
        if counts is not None and (
            counts.keys() != _COUNTS
            or not all(_index(v) for v in counts.values())
            or counts["totalTokenCount"]
            != counts["promptTokenCount"] + counts["candidatesTokenCount"]
        ):
            return None
        timestamp = data["created_at"] if line else ""
        if timestamp:
            data["created_at"] = timestamp[:19]
        return _Text(
            start, end, event, data, container, key, text, sequence, counts, timestamp
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        # Malformed or unfamiliar input belongs to the original SDK parser.
        return None


def _records(frames: list[Frame]) -> Iterator[_Text]:
    """Leave partial lines, comments, ids, retries and multi-line events alone."""
    i = 0
    while i < len(frames):
        start = i
        item = frames[i]
        i += 1
        if isinstance(item, str):
            event = None
            if item.startswith("event:") and i < len(frames):
                event = item[6:].strip()
                item = frames[i]
                i += 1
            if not item.startswith("data:") or i == len(frames) or frames[i] != "":
                continue
            i += 1
            text = _text(start, i, event, item[5:])
        elif item.id is None and item.retry is None:
            text = _text(start, i, item.event, item.data)
        else:
            continue
        if text is not None:
            yield text


def join_ready_text(frames: list[Frame]) -> list[Frame]:
    """Join complete SSE events in the current batch."""
    return _join(frames, _records(frames))


class JsonLines:
    """Stop grouping on the first unknown record or possible change of channel."""

    def __init__(self) -> None:
        """Track eligibility for a single response."""
        self._stopped = False

    def __call__(self, frames: list[Frame]) -> list[Frame]:
        """Check every line, including the unbuffered first record."""
        if self._stopped:
            return frames
        records = []
        for i, frame in enumerate(frames):
            record = (
                _text(i, i + 1, None, frame, line=True)
                if isinstance(frame, str)
                else None
            )
            if record is None:
                # A reasoning marker can change how the SDK treats plain
                # text on later lines, even after a transport pause.
                self._stopped = True
                break
            records.append(record)
        return _join(frames, records)


def _join(frames: list[Frame], records: Iterable[_Text]) -> list[Frame]:
    """Keep the two boundary deltas of each run for SDK repetition detection."""
    if len(frames) < 4:
        return frames
    result = []
    run: list[_Text] = []
    cursor = 0

    def emit() -> None:
        nonlocal cursor
        if len(run) < 4:
            return
        joined = "".join(part.text for part in run[1:-1])
        if joined in (run[0].text, run[-1].text):
            return
        first, last = run[1], run[-2]
        result.extend(frames[cursor : first.start])
        original = frames[first.start]
        payload = last.render(joined)
        if first.timestamp:
            result.append(payload)
        elif isinstance(original, str):
            if original.startswith("event:"):
                result.append(original)
            result.extend(("data: " + payload, ""))
        else:
            result.append(type(original)(event=first.event, data=payload))
        cursor = last.end

    for item in records:
        if run and not item.follows(run[-1]):
            emit()
            run.clear()
        run.append(item)
    emit()
    if not result:
        return frames
    result.extend(frames[cursor:])
    return result
