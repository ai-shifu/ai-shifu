"""Local folding may change delivery boundaries only for adjacent, plain text."""

from __future__ import annotations

import json

import pytest
from flaskr.api.llm import ready_text
from flaskr.api.llm.buffered_usage import buffered_usage
from flaskr.api.llm.ready_text import join_ready_text
from litellm.types.utils import Usage
from openai._streaming import ServerSentEvent


def _chat(text: str, **extra: object) -> dict:
    return {
        "id": "msg-a",
        "model": "model",
        "object": "chat.completion.chunk",
        "created": 5,
        "choices": [
            {"index": 0, "delta": {"content": text}, "finish_reason": None},
        ],
        **extra,
    }


def _line(data: object) -> str:
    return "data: " + json.dumps(data)


def _response(text: str, sequence: int) -> ServerSentEvent:
    name = "response.output_text.delta"
    return ServerSentEvent(
        event=name,
        data=json.dumps(
            {
                "type": name,
                "sequence_number": sequence,
                "content_index": 0,
                "output_index": 1,
                "item_id": "msg",
                "delta": text,
                "logprobs": [],
            }
        ),
    )


def _messages(text: str) -> list[str]:
    name = "content_block_delta"
    return [
        "event: " + name,
        _line(
            {"type": name, "index": 1, "delta": {"type": "text_delta", "text": text}}
        ),
        "",
    ]


def _candidate(text: str, tokens: int) -> dict:
    return {
        "candidates": [
            {"index": 0, "content": {"role": "model", "parts": [{"text": text}]}},
        ],
        "responseId": "message",
        "modelVersion": "one",
        "usageMetadata": {
            "promptTokenCount": 13,
            "candidatesTokenCount": tokens,
            "totalTokenCount": 13 + tokens,
        },
    }


@pytest.mark.parametrize("status", ["completed", "incomplete", "failed"])
def test_unread_response_counts_are_cumulative(status: str) -> None:
    """Use the final response report once, even with an earlier SDK snapshot."""
    name = "response." + status
    payload = {
        "type": name,
        "response": {
            "object": "response",
            "status": status,
            "usage": {
                "input_tokens": 17,
                "output_tokens": 5,
                "total_tokens": 22,
                "input_tokens_details": {"cached_tokens": 8},
            },
        },
    }
    previous = Usage(prompt_tokens=17, completion_tokens=1, total_tokens=18)
    event = ServerSentEvent(event=name, data=json.dumps(payload))
    for frames in ([event], ["event: " + name, _line(payload), ""]):
        report = buffered_usage(frames, previous, ndjson=False)
        assert (
            report.prompt_tokens,
            report.completion_tokens,
            report.total_tokens,
        ) == (17, 5, 22)
        assert report.prompt_tokens_details.cached_tokens == 8


def test_unread_reports_preserve_provider_cache_and_reasoning_counts() -> None:
    """Use the provider's native accounting for cache writes and thinking."""
    start = _line(
        {
            "type": "message_start",
            "message": {
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": 1,
                    "cache_creation_input_tokens": 4,
                    "cache_read_input_tokens": 2,
                }
            },
        }
    )
    end = _line({"type": "message_delta", "usage": {"output_tokens": 6}})
    assert buffered_usage([end], None, ndjson=False) is None
    initial = buffered_usage([start], None, ndjson=False)
    repeated = _line(
        {"type": "message_delta", "usage": {"input_tokens": 10, "output_tokens": 6}}
    )
    for frames, previous in (
        ([start, end], None),
        ([end], initial),
        ([repeated], initial),
    ):
        report = buffered_usage(frames, previous, ndjson=False)
        assert (
            report.prompt_tokens,
            report.completion_tokens,
            report.total_tokens,
        ) == (16, 6, 22)
        assert report.prompt_tokens_details.cached_tokens == 2


@pytest.mark.parametrize("omit", ["responseId", "candidates", None])
def test_unread_gemini_usage_includes_thinking(omit: str | None) -> None:
    """Some final reports omit the response ID or candidates."""
    candidate = _candidate("answer", 5)
    if omit:
        del candidate[omit]
    candidate["usageMetadata"].update(
        totalTokenCount=20, thoughtsTokenCount=2, cachedContentTokenCount=4
    )
    report = buffered_usage(
        [_line(_candidate("first", 1)), _line(candidate)], None, ndjson=False
    )
    assert (report.prompt_tokens, report.completion_tokens, report.total_tokens) == (
        13,
        7,
        20,
    )
    assert report.prompt_tokens_details.cached_tokens == 4


@pytest.mark.parametrize("with_choice", [True, False])
def test_unread_chat_usage_with_cache_hits(with_choice: bool) -> None:
    """A provider can attach the final report to its stop chunk."""
    choices = (
        [{"index": 0, "delta": {}, "finish_reason": "stop"}] if with_choice else []
    )
    counts = {
        "prompt_tokens": 12,
        "completion_tokens": 4,
        "prompt_cache_hit_tokens": 3,
        "prompt_tokens_details": {"cached_tokens": 0},
    }
    report = buffered_usage(
        [_line(_chat("", choices=choices, usage=counts))], None, ndjson=False
    )
    assert report.prompt_tokens_details.cached_tokens == 3


def test_unread_reports_require_provider_counts_and_framing() -> None:
    """Malformed input, model text and partial reports cannot replace valid counts."""
    counts = {"prompt_tokens": 12, "completion_tokens": 4, "prompt_cache_hit_tokens": 3}
    valid = _chat("", choices=[], usage=counts)
    report = buffered_usage([_line(valid)], None, ndjson=False)
    assert (report.prompt_tokens, report.completion_tokens, report.total_tokens) == (
        12,
        4,
        16,
    )
    assert report.prompt_tokens_details.cached_tokens == 3
    invalid = [
        _line({"usage": counts}),
        _line(_chat(json.dumps(valid))),
        _line({**valid, "error": {"message": "failed"}}),
        _line({**valid, "usage": None}),
        _line(valid)[:-1],
        json.dumps(valid),
        ServerSentEvent(event="error", data=json.dumps(valid)),
        *[
            _line({**valid, "usage": {**counts, **change}})
            for change in (
                {"total_tokens": 1},
                {"prompt_tokens": True},
                {"completion_tokens": -1},
                {"prompt_tokens": "12"},
            )
        ],
    ]
    assert buffered_usage(invalid, None, ndjson=False) is None
    assert buffered_usage(invalid, report, ndjson=False) is report
    record = {"model": "test", "done": True, "eval_count": 3}
    assert buffered_usage([json.dumps(record)], None, ndjson=True) is None
    record["prompt_eval_count"] = 7
    assert buffered_usage([json.dumps(record)], None, ndjson=False) is None
    report = buffered_usage([json.dumps(record)], None, ndjson=True)
    assert (report.prompt_tokens, report.completion_tokens, report.total_tokens) == (
        7,
        3,
        10,
    )


def test_only_adjacent_complete_data_records_change() -> None:
    """Spaces, escapes and Unicode survive. The input remains caller-owned."""
    text = [
        "begin",
        " a",
        "\n",
        '"quoted"',
        "\\",
        "\u2028",
        "\u6c34",
        "\U0001f30d",
        "end",
    ]
    lines = ["", *[part for word in text for part in (_line(_chat(word)), "")]]
    trailer = ["data: [DONE]", "", "data: partial"]
    original = lines + trailer
    result = join_ready_text(original)
    assert original == lines + trailer
    assert result[:3] == lines[:3]
    assert json.loads(result[3][5:]) == _chat("".join(text[1:-1]))
    assert result[4:] == ["", *lines[-2:], *trailer]


def test_predecoded_events_keep_item_identity_and_sequence() -> None:
    events = [_response(t, i) for i, t in enumerate(["a", "b", "c", "d", "e"])]
    first, middle, last = join_ready_text(events)
    assert first is events[0]
    assert last is events[-1]
    assert middle.event == events[-2].event
    assert middle.json() == _response("bcd", 3).json()
    assert [e.json()["delta"] for e in events] == list("abcde")


def test_event_lines_keep_block_index_and_header() -> None:
    lines = [line for c in "abcde" for line in _messages(c)]
    result = join_ready_text(lines)
    assert result[0:3] == _messages("a")
    assert result[3] == _messages("bcd")[0]
    assert json.loads(result[4][5:]) == json.loads(_messages("bcd")[1][5:])
    assert result[5:] == ["", *_messages("e")]


def test_cumulative_counters_are_carried_from_the_last_matching_event() -> None:
    docs = [_candidate(c, i + 10) for i, c in enumerate("abcde")]
    lines = [part for d in docs for part in (_line(d), "")]
    result = join_ready_text(lines)
    assert len(result) == 6
    assert json.loads(result[2][5:]) == _candidate("bcd", 13)
    assert result[-2:] == lines[-2:]


@pytest.mark.parametrize(
    "extra",
    [
        {"tool_calls": [{"index": 0}]},
        {"function_call": {"arguments": "{}"}},
        {"reasoning_content": "private"},
        {"reasoning": "chain"},
        {"role": "assistant"},
        {"annotations": ["link"]},
        {"audio": {"data": ""}},
        {"refusal": "no"},
        {"unknown": False},
    ],
)
def test_text_with_other_deltas_is_always_passthrough(extra: dict) -> None:
    documents = [_chat(word) for word in "abcdef"]
    for document in documents:
        document["choices"][0]["delta"].update(extra)
    lines = [part for d in documents for part in (_line(d), "")]
    assert join_ready_text(lines) == lines


@pytest.mark.parametrize(
    "barrier",
    [
        _line(_chat("c", id="msg-b")),
        _line(_chat("c", model="changed")),
        _line(_chat("c", usage={"total_tokens": 9})),
        _line(_chat("c", provider_extension=1)),
        _line(_chat("c", choices=[])),
        _line(_chat("c", choices=_chat("c")["choices"] * 2)),
        _line(_chat("")),
        _line(_chat("<think>")),
        _line({"error": {"message": "stop"}}),
        "data: [DONE]",
        "data: {",
        "data: null",
        "data: []",
        ": keepalive",
        "id: offset",
    ],
)
def test_no_fold_across_metadata_or_an_unrecognized_record(barrier: str) -> None:
    lines = [part for s in "abde" for part in (_line(_chat(s)), "")]
    lines[4:4] = [barrier, ""]
    assert join_ready_text(lines) == lines


@pytest.mark.parametrize(
    "words",
    [["a", "same", "same", "z"], ["abc", "a", "bc", "d"], ["d", "a", "bc", "abc"]],
)
def test_repetition_cannot_be_hidden_or_invented(words: list[str]) -> None:
    events = [_response(text, i) for i, text in enumerate(words)]
    assert join_ready_text(events) == events


@pytest.mark.parametrize("text", [" ", "\n", "\r\n", "ab", "\U0001f30d"])
def test_short_repetition_preserves_indentation_and_punctuation(text: str) -> None:
    """The pinned SDK ignores one- and two-character deltas in its loop check."""
    parts = ["A", *([text] * 102), "end"]
    events = [_response(t, i) for i, t in enumerate(parts)]
    result = join_ready_text(events)
    assert [e.json()["delta"] for e in result] == ["A", text * 102, "end"]
    assert result[1].json()["sequence_number"] == 102


def test_loop_detection_still_sees_every_long_duplicate() -> None:
    parts = ["Opening", "a", "b", "c", *(["xyz"] * 105), "d", "e", "f", "end"]
    events = [_response(t, i) for i, t in enumerate(parts)]
    result = [e.json()["delta"] for e in join_ready_text(events)]
    assert result.count("xyz") == 105
    assert "".join(result) == "".join(parts)


def test_non_contiguous_sequence_is_a_boundary() -> None:
    items = [_response(c, n) for c, n in zip("abcd", (1, 2, 4, 5), strict=True)]
    assert join_ready_text(items) == items


@pytest.mark.parametrize(
    "extra",
    [
        {"choices": [{"index": False, "delta": {"content": "x"}}]},
        {"choices": [{"index": 0.0, "delta": {"content": "x"}}]},
        {"system_fingerprint": {"multi": True}},
        {"service_tier": 0},
    ],
)
def test_nonstandard_chat_envelopes_reach_the_original_parser(extra: dict) -> None:
    lines = []
    for char in "abcd":
        item = _chat(char, **extra)
        item["choices"][0]["delta"]["content"] = char
        lines.extend((_line(item), ""))
    assert join_ready_text(lines) == lines


@pytest.mark.parametrize(
    "change",
    [
        {"responseId": 1},
        {"modelVersion": ["a"]},
        {"usageMetadata": None},
        {"usageMetadata": {"totalTokenCount": 0}},
        {"usageMetadata": {"error": "invalid"}},
    ],
)
def test_unrecognized_candidate_metadata_is_preserved(change: dict) -> None:
    lines = []
    for char in "abcd":
        lines.extend((_line({**_candidate(char, 3), **change}), ""))
    assert join_ready_text(lines) == lines


def test_invalid_candidate_choice_is_preserved() -> None:
    lines = []
    for char in "abcd":
        candidate = _candidate(char, 3)
        candidate["candidates"][0]["index"] = False
        lines.extend((_line(candidate), ""))
    assert join_ready_text(lines) == lines


def _record(text: str, i: int = 0, *, chat: bool = False, **extra: object) -> str:
    record = {
        "model": "lesson",
        "created_at": f"2026-10-09T13:00:01.{i:09}Z",
        "done": False,
    }
    if chat:
        record["message"] = {"role": "assistant", "content": text}
    else:
        record["response"] = text
    return json.dumps({**record, **extra})


@pytest.mark.parametrize("chat", [False, True])
def test_json_lines_keep_order_boundary_timestamps_and_usage(chat: bool) -> None:
    parts = ["A", " ", "B", "\n", "\U0001f30d", "C"]
    lines = [_record(text, i, chat=chat) for i, text in enumerate(parts)]
    end = _record("", 6, chat=chat, done=True, eval_count=6)
    original = [*lines, end]
    assert join_ready_text(original) == original
    first, body, last, terminal = ready_text.JsonLines()(original)
    assert (first, last, terminal) == (lines[0], lines[-1], end)
    assert json.loads(body) == json.loads(_record("".join(parts[1:-1]), 4, chat=chat))
    assert original == [*lines, end]


@pytest.mark.parametrize(
    "barrier",
    [
        _record("<think>"),
        _record("</think>"),
        _record("visible", thinking="reasoning"),
        _record("visible", id="provider-id"),
        _record("visible", done=True),
        _record("visible", done=0),
        _record("visible", created_at="not a timestamp"),
        _record("visible", model=None),
        _record("visible", chat=True, message={"role": "user", "content": "input"}),
        _record("visible", chat=True, message={"role": "assistant", "tool_calls": []}),
        '{"error":"stop"}',
        "data: [DONE]",
        "",
        "{",
    ],
)
def test_ambiguous_line_disables_joining_for_all_later_batches(barrier: str) -> None:
    """A marker may change how the SDK interprets even ordinary-looking text."""
    join = ready_text.JsonLines()
    assert join([barrier]) == [barrier]
    later = [_record(t, i) for i, t in enumerate(["a", " ", "b", "\n", "end"])]
    assert join(later) == later
    assert len(ready_text.JsonLines()(later)) == 3


def test_json_lines_cannot_cross_changed_metadata_or_clock_reversal() -> None:
    for change in (
        {"model": "second"},
        {"created_at": "2026-10-09T13:00:02.000123Z"},
        {"created_at": "2026-10-09T13:00:01.000000000Z"},
    ):
        lines = [
            _record(t, n, **(change if n == 2 else {})) for n, t in enumerate("abcde")
        ]
        assert ready_text.JsonLines()(lines) == lines
