"""Transcribe WAV recordings through the native DashScope speech API."""

import json
import re

import httpx
from pybase64 import b64encode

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

_WORKSPACE_ID = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?")


def _reported_usage(value: object) -> TranscriptionUsage | None:
    if not isinstance(value, dict):
        return None
    quantities = {}
    for name in ("input_tokens", "output_tokens", "total_tokens", "duration"):
        quantity = value.get(name)
        if type(quantity) is not int or quantity < 0:
            continue
        if name == "duration":
            quantities["audio_duration_ms"] = quantity * 1000
        else:
            quantities[name] = quantity
    return TranscriptionUsage(**quantities) if quantities else None


def _wav_envelope(model: str) -> tuple[bytes, bytes]:
    # Only the audio changes between calls. Standard Base64 never contains a
    # JSON quote or backslash, so its bytes need no further escaping.
    audio = {"type": "input_audio", "input_audio": {"data": ""}}
    template = {
        "model": model,
        "input": {"messages": [{"role": "user", "content": [audio]}]},
        "parameters": {"format": "wav", "sample_rate": "16000"},
    }
    body = json.dumps(template, ensure_ascii=False, separators=(",", ":")).encode()
    before, after = body.split(b'"data":""')
    return before + b'"data":"data:audio/wav;base64,', b'"' + after


def bind_dashscope(read: ConfigReader, model: str) -> Transcriber | None:
    """Bind a locally valid key and Beijing workspace to the configured model."""
    key = config_value("DASHSCOPE_API_KEY", read)
    workspace = str(read("DASHSCOPE_WORKSPACE_ID") or "").strip()
    if not re.fullmatch(r"[!-~]+", key) or not _WORKSPACE_ID.fullmatch(workspace):
        return None

    url = (
        f"https://{workspace}.cn-beijing.maas.aliyuncs.com"
        "/api/v1/services/aigc/multimodal-generation/generation"
    )
    prefix, suffix = _wav_envelope(model)

    async def exchange(
        wav: bytes, io_timeout: float
    ) -> TranscriptionResult | TranscriptionError:
        try:
            async with transcription_client() as client:
                with private_http_exchange():
                    response = await client.post(
                        url,
                        headers={
                            "Authorization": f"Bearer {key}",
                            "X-DashScope-SSE": "disable",
                            "Content-Type": "application/json",
                        },
                        content=b"".join((prefix, b64encode(wav), suffix)),
                        timeout=io_timeout,
                    )
        except httpx.TimeoutException:
            return TranscriptionError("timeout")
        except httpx.TransportError:
            return TranscriptionError("connection")
        except httpx.DecodingError:
            return TranscriptionError("invalid_response")
        except Exception:
            return TranscriptionError("unknown")

        try:
            body = response.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            body = {}
        usage = _reported_usage(body.get("usage"))
        if not response.is_success:
            if (
                response.status_code == 400
                and body.get("code") == "CLIENT_ERROR"
                and body.get("message") == "ASR_RESPONSE_HAVE_NO_WORDS"
            ):
                return TranscriptionResult("", usage)
            return TranscriptionError(status_category(response.status_code), usage)

        output = body.get("output")
        if isinstance(output, dict) and isinstance(text := output.get("text"), str):
            return TranscriptionResult(text, usage)
        return TranscriptionError("invalid_response", usage)

    return deadline_transcriber(exchange)
