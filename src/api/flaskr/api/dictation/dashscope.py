"""Transcribe WAV recordings through the native DashScope speech API."""

import base64
import re

import httpx

from flaskr.common.llm_routing import config_value
from flaskr.common.numbered_models import ConfigReader

from .contracts import (
    Transcriber,
    TranscriptionError,
    TranscriptionResult,
    TranscriptionUsage,
)
from .http import private_http_exchange, status_category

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

    def exchange(
        wav: bytes, timeout: float
    ) -> TranscriptionResult | TranscriptionError:
        data = "data:audio/wav;base64," + base64.b64encode(wav).decode("ascii")
        audio = {"type": "input_audio", "input_audio": {"data": data}}
        try:
            with (
                private_http_exchange(),
                httpx.Client(follow_redirects=False) as client,
            ):
                response = client.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {key}",
                        "X-DashScope-SSE": "disable",
                    },
                    json={
                        "model": model,
                        "input": {"messages": [{"role": "user", "content": [audio]}]},
                        "parameters": {"format": "wav", "sample_rate": "16000"},
                    },
                    timeout=timeout,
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

    def transcribe(wav: bytes, timeout: float) -> TranscriptionResult:
        result = exchange(wav, timeout)
        if isinstance(result, TranscriptionError):
            # Raise outside the exchange so the original provider data is released.
            del wav
            raise result
        return result

    return transcribe
