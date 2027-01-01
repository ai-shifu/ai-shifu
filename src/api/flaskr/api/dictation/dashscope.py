"""Transcribe WAV recordings through the native DashScope speech API."""

import base64
import re
from urllib.parse import urlsplit

import httpx
from litellm.llms.dashscope.common_utils import (
    DASHSCOPE_DEFAULT_ORIGIN,
    DASHSCOPE_MULTIMODAL_GENERATION_PATH,
    resolve_dashscope_endpoints,
)

from flaskr.common.llm_routing import config_value

from .contracts import (
    ConfigReader,
    Transcriber,
    TranscriptionError,
    TranscriptionResult,
    TranscriptionUsage,
)
from .http import deadline_transcriber, private_http_exchange, status_category

# Codes accepted by every Qwen Audio model on this path. Other languages, such as
# Urdu, keep automatic detection.
_HINT_LANGUAGES = frozenset(
    (
        "zh",
        "en",
        "ja",
        "ko",
        "vi",
        "th",
        "id",
        "ms",
        "tl",
        "hi",
        "ar",
        "fr",
        "de",
        "es",
        "pt",
        "ru",
        "it",
        "nl",
        "sv",
        "da",
        "fi",
        "no",
        "el",
        "pl",
        "cs",
        "hu",
        "ro",
        "bg",
        "hr",
        "sk",
    )
)
_DNS_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_WORKSPACE_HOST = re.compile(rf"{_DNS_LABEL}\.{_DNS_LABEL}\.maas\.aliyuncs\.com")


def _speech_url(base: str) -> str | None:
    # Use the same origin rules as text. A custom text proxy is not
    # automatically trusted to receive learner recordings.
    endpoints = resolve_dashscope_endpoints(base or DASHSCOPE_DEFAULT_ORIGIN)
    if endpoints is None or not base.isprintable():
        return None
    origin = urlsplit(endpoints.origin)
    host = origin.hostname or ""
    if origin.scheme != "https" or origin.netloc.lower() not in {host, f"{host}:443"}:
        return None
    if host.endswith(".maas.aliyuncs.com") and not _WORKSPACE_HOST.fullmatch(host):
        return None
    return endpoints.origin + DASHSCOPE_MULTIMODAL_GENERATION_PATH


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
    """Bind the native speech path to the deployment's DashScope host."""
    try:
        key = config_value("DASHSCOPE_API_KEY", read)
        url = _speech_url(config_value("DASHSCOPE_API_BASE", read))
    except ValueError:
        # Malformed URLs, including legacy QWEN_API_URL, only disable dictation.
        return None
    if not re.fullmatch(r"[!-~]+", key) or url is None:
        return None

    async def exchange(
        wav: bytes, io_timeout: float, language: str | None
    ) -> TranscriptionResult | TranscriptionError:
        data = "data:audio/wav;base64," + base64.b64encode(wav).decode("ascii")
        audio = {"type": "input_audio", "input_audio": {"data": data}}
        parameters: dict[str, object] = {"format": "wav", "sample_rate": "16000"}
        if language in _HINT_LANGUAGES:
            parameters["language_hints"] = [language]
        try:
            async with httpx.AsyncClient(follow_redirects=False) as client:
                with private_http_exchange():
                    response = await client.post(
                        url,
                        headers={
                            "Authorization": f"Bearer {key}",
                            "X-DashScope-SSE": "disable",
                        },
                        json={
                            "model": model,
                            "input": {
                                "messages": [{"role": "user", "content": [audio]}]
                            },
                            "parameters": parameters,
                        },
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

        # Qwen Audio 4 returns the complete transcript at the top level.
        output = body.get("output", body)
        if isinstance(output, dict) and isinstance(text := output.get("text"), str):
            return TranscriptionResult(text, usage)
        return TranscriptionError("invalid_response", usage)

    return deadline_transcriber(exchange)
