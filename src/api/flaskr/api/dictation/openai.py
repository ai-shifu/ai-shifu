"""Transcribe through LiteLLM's OpenAI SDK transport without replay or estimates."""

import math
from collections.abc import Mapping

import httpx
import openai
from litellm.llms.base_llm.audio_transcription.transformation import (
    acreate_sdk_transcription,
)
from pydantic import BaseModel, ValidationError

from flaskr.common.llm_routing import config_value
from flaskr.common.numbered_models import ConfigReader

from .contracts import (
    Transcriber,
    TranscriptionError,
    TranscriptionResult,
    TranscriptionUsage,
)
from .http import (
    deadline_transcriber,
    private_http_exchange,
    status_category,
    transcription_client,
)


def _token_count(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _duration_ms(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, int):
        return value * 1000 if value >= 0 else None
    millis = value * 1000
    return round(millis) if math.isfinite(millis) and millis >= 0 else None


def _reported_usage(body: object) -> TranscriptionUsage | None:
    if not isinstance(body, Mapping):
        return None
    usage = body.get("usage")
    if not isinstance(usage, Mapping):
        usage = {}
    details = usage.get("input_token_details")
    if not isinstance(details, Mapping):
        details = {}
    duration = (
        _duration_ms(usage.get("seconds")) if usage.get("type") == "duration" else None
    )
    if duration is None:
        duration = _duration_ms(body.get("duration"))

    quantities = {
        "input_tokens": _token_count(usage.get("input_tokens")),
        "output_tokens": _token_count(usage.get("output_tokens")),
        "total_tokens": _token_count(usage.get("total_tokens")),
        "input_audio_tokens": _token_count(details.get("audio_tokens")),
        "input_text_tokens": _token_count(details.get("text_tokens")),
        "audio_duration_ms": duration,
    }
    return (
        TranscriptionUsage(**quantities)
        if any(value is not None for value in quantities.values())
        else None
    )


def bind_openai(read: ConfigReader, model: str) -> Transcriber | None:
    """Bind the shared OpenAI key and base URL to a one-shot transcriber."""
    key = config_value("OPENAI_API_KEY", read)
    base_url = config_value("OPENAI_BASE_URL", read) or "https://api.openai.com/v1"
    try:
        endpoint = httpx.URL(base_url)
    except httpx.InvalidURL:
        return None
    if (
        not key
        or endpoint.scheme != "https"
        or not endpoint.host
        or endpoint.userinfo
        or endpoint.query
        or endpoint.fragment
    ):
        return None

    async def exchange(
        wav: bytes, io_timeout: float
    ) -> TranscriptionResult | TranscriptionError:
        try:
            async with (
                transcription_client() as http_client,
                openai.AsyncOpenAI(
                    api_key=key,
                    base_url=base_url,
                    http_client=http_client,
                    max_retries=0,
                ) as client,
            ):
                # The top-level LiteLLM transcription function adds computed
                # usage and can log request and response bodies.
                with private_http_exchange():
                    _, response = await acreate_sdk_transcription(
                        client,
                        {"model": model, "file": ("recording.wav", wav, "audio/wav")},
                        io_timeout,
                    )
            body = (
                response.model_dump(exclude_unset=True, warnings=False)
                if isinstance(response, BaseModel)
                else {}
            )
            usage = _reported_usage(body)
            text = body.get("text")
            if isinstance(text, str):
                return TranscriptionResult(text, usage)
            return TranscriptionError("invalid_response", usage)
        except openai.APITimeoutError:
            return TranscriptionError("timeout")
        except openai.APIConnectionError:
            return TranscriptionError("connection")
        except openai.APIStatusError as exc:
            try:
                # The SDK unwraps the error field and can omit sibling usage.
                usage = _reported_usage(exc.response.json())
            except ValueError:
                usage = None
            return TranscriptionError(
                status_category(exc.status_code), usage or _reported_usage(exc.body)
            )
        except (openai.APIResponseValidationError, ValidationError, ValueError):
            return TranscriptionError("invalid_response")
        except Exception:
            return TranscriptionError("unknown")

    return deadline_transcriber(
        exchange, preload=("openai.resources.audio.transcriptions",)
    )
