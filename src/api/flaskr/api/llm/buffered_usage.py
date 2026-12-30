"""Recover explicit provider counts from unread lesson frames after close."""

from __future__ import annotations

from contextlib import suppress
from typing import TYPE_CHECKING

from litellm.types.utils import Usage
from pydantic_core import from_json

if TYPE_CHECKING:
    from .ready_text import Frame


def _count(value: object) -> bool:
    return type(value) is int and value >= 0


def _usage(prompt: int, output: int, cached: int | None = None) -> Usage | None:
    if not _count(prompt) or not _count(output):
        return None
    details = {"cached_tokens": cached} if _count(cached) and cached <= prompt else None
    return Usage(
        prompt_tokens=prompt,
        completion_tokens=output,
        total_tokens=prompt + output,
        prompt_tokens_details=details,
    )


def _report(data: dict, previous: Usage | None, ndjson: bool) -> Usage | None:
    if ndjson:
        if data.get("done") is True and data.get("model"):
            return _usage(data["prompt_eval_count"], data["eval_count"])
        return None
    if data.get("object") == "chat.completion.chunk" and isinstance(
        data.get("choices"), list
    ):
        usage = data["usage"]
        prompt, output = usage["prompt_tokens"], usage["completion_tokens"]
        details = usage.get("prompt_tokens_details")
        cached = usage.get("prompt_cache_hit_tokens")
    elif data.get("type") in (
        "response.completed",
        "response.incomplete",
        "response.failed",
    ):
        response = data["response"]
        if (
            response.get("object") != "response"
            or data["type"] != "response." + response["status"]
        ):
            return None
        usage = response["usage"]
        prompt, output = usage["input_tokens"], usage["output_tokens"]
        details = usage.get("input_tokens_details")
        cached = None
    elif "usageMetadata" in data and (data.get("responseId") or "candidates" in data):
        from litellm.llms.vertex_ai.gemini.vertex_and_google_ai_studio_gemini import (
            VertexGeminiConfig,
        )

        counts = data["usageMetadata"]
        if not all(
            _count(counts[key])
            for key in ("promptTokenCount", "candidatesTokenCount", "totalTokenCount")
        ):
            return None
        # The SDK knows whether thinking tokens are included in the candidate count.
        report = VertexGeminiConfig.calculate_usage(data)
        if report.total_tokens == report.prompt_tokens + report.completion_tokens:
            return report
        return None
    elif data.get("type") in ("message_start", "message_delta"):
        return _message_usage(data, previous)
    else:
        return None
    if "total_tokens" in usage and (
        not _count(usage["total_tokens"]) or usage["total_tokens"] != prompt + output
    ):
        return None
    if not _count(cached) and isinstance(details, dict):
        cached = details.get("cached_tokens")
    return _usage(prompt, output, cached)


def _message_usage(data: dict, previous: Usage | None) -> Usage | None:
    # Anthropic reports cumulative output and can omit the input counts
    # already sent at message_start. Never invent input for an isolated delta.
    from litellm.llms.anthropic.chat.transformation import AnthropicConfig

    usage = (
        data["message"]["usage"] if data["type"] == "message_start" else data["usage"]
    )
    if previous is not None and data["type"] == "message_delta":
        details = previous.prompt_tokens_details
        read = getattr(details, "cached_tokens", None) or 0
        written = getattr(details, "cache_creation_tokens", None) or 0
        usage.setdefault("input_tokens", previous.prompt_tokens - read - written)
        usage.setdefault("cache_read_input_tokens", read)
        usage.setdefault("cache_creation_input_tokens", written)
    if not all(
        _count(n)
        for n in (
            usage["input_tokens"],
            usage["output_tokens"],
            usage.get("cache_read_input_tokens", 0),
            usage.get("cache_creation_input_tokens", 0),
        )
    ):
        return None
    return AnthropicConfig().calculate_usage(usage, reasoning_content=None)


def buffered_usage(
    frames: list[Frame], latest: Usage | None, *, ndjson: bool
) -> Usage | None:
    """Use cumulative reports in wire order. Never sum snapshots or replay text."""
    for frame in frames:
        # Ignore unrecognized frames without discarding a valid earlier report.
        with suppress(AttributeError, KeyError, TypeError, ValueError, OverflowError):
            if isinstance(frame, str):
                if not ndjson and not frame.startswith("data:"):
                    continue
                payload = frame if ndjson else frame[5:]
                event = None
            else:
                payload, event = frame.data, frame.event
            if ("eval_count" if ndjson else "usage") not in payload:
                continue
            data = from_json(payload, allow_inf_nan=False, cache_strings=False)
            if (
                not isinstance(data, dict)
                or data.get("error")
                or (event and event != data.get("type"))
            ):
                continue
            report = _report(data, latest, ndjson)
            if report is not None:
                latest = report
    return latest
