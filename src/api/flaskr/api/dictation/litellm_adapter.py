"""Route one WAV through LiteLLM's transcription providers.

Use the pinned SDK's request/response transforms without its payload
callbacks. Keep redirects, retries and payload logging off
without changing process-wide settings for concurrent teaching calls.
"""

import os

import httpx
import litellm
import openai
from litellm.constants import OPENAI_AUDIO_TRANSCRIPTION_PROVIDERS
from litellm.llms.base_llm.audio_transcription.transformation import (
    BaseAudioTranscriptionConfig,
    acreate_sdk_transcription,
)
from litellm.utils import ProviderConfigManager
from pydantic import ValidationError

from flaskr.common.llm_routing import config_value, resolve_route

from .contracts import (
    ConfigReader,
    Transcriber,
    TranscriptionError,
)
from .http import deadline_transcriber, private_http_exchange, status_category


def _https(url: str, *, allow_query: bool = False) -> bool:
    try:
        endpoint = httpx.URL(url)
    except httpx.InvalidURL:
        return False
    return bool(
        endpoint.scheme == "https"
        and endpoint.host
        and not endpoint.userinfo
        and (allow_query or not endpoint.query)
        and not endpoint.fragment
    )


def bind_litellm(read: ConfigReader, model_id: str) -> Transcriber | None:
    """Resolve an API-key based, one-request LiteLLM transcription binding."""
    provider, _, model = model_id.partition("/")
    route = resolve_route(model_id)
    if route is None or route.provider != provider or route.model != model:
        return None

    def setting(name: str) -> str:
        # Flask only registers a subset of LiteLLM provider variables.
        return config_value(name, read if read(name) is not None else os.environ.get)

    prefix = provider.upper()
    key = setting(f"{prefix}_API_KEY")
    if provider == "gemini":
        key = key or setting("GOOGLE_API_KEY")
    if (
        not key
        or not key.isascii()
        or not key.isprintable()
        or any(ch.isspace() for ch in key)
    ):
        return None

    configured_base = setting(f"{prefix}_BASE_URL") or setting(f"{prefix}_API_BASE")
    # Respect deployment aliases, but reject known chat/embedding models
    # when using a managed provider's default endpoint.
    entry = litellm.model_cost.get(model_id)
    if not entry and provider == "openai":
        entry = litellm.model_cost.get(model)
    if (
        not configured_base
        and entry
        and entry.get("mode") not in {None, "audio_transcription"}
    ):
        return None
    base = configured_base or route.api_base
    if base and not _https(base):
        return None

    try:
        config = ProviderConfigManager.get_provider_audio_transcription_config(
            model=model, provider=litellm.LlmProviders(provider)
        )
        if provider == "azure" and config is None:
            version = setting("AZURE_API_VERSION")
            return _sdk_model(model, key, base, version) if base and version else None
        if provider in OPENAI_AUDIO_TRANSCRIPTION_PROVIDERS and not (
            config and config.has_native_transcription_endpoint
        ):
            if provider == "openai":
                base = base or "https://api.openai.com/v1"
            return _sdk_model(model, key, base) if base else None
        # Dedicated streaming, upload/poll and cloud-identity handlers do not
        # implement the single API-key HTTP exchange used for dictation.
        if config is None or provider in {"nvidia_riva", "soniox", "vertex_ai"}:
            return None
        return _native_model(config, provider, model, key, base)
    except Exception:
        # Optional dictation must not prevent the whole worker from starting.
        return None


def _native_model(
    config: BaseAudioTranscriptionConfig,
    provider: str,
    model: str,
    key: str,
    base: str | None,
) -> Transcriber | None:
    params = {
        "model": model,
        "api_key": key,
        "optional_params": {},
        "litellm_params": {},
    }
    headers = config.validate_environment(headers={}, messages=[], **params)
    url = config.get_complete_url(api_base=base, **params)
    if not _https(url, allow_query=True):
        return None

    async def exchange(wav: bytes, io_timeout: float) -> str | TranscriptionError:
        try:
            with private_http_exchange():
                request = config.transform_audio_transcription_request(
                    model=model,
                    audio_file=("recording.wav", wav, "audio/wav"),
                    optional_params={},
                    litellm_params={},
                )
                if request.files is not None:
                    payload = {"files": request.files, "data": request.data}
                elif isinstance(request.data, bytes):
                    payload = {"content": request.data}
                else:
                    payload = {"json": request.data}
                content_type = (
                    {"Content-Type": request.content_type}
                    if request.content_type
                    else {}
                )
                async with httpx.AsyncClient(follow_redirects=False) as client:
                    response = await client.post(
                        url,
                        headers={**headers, **content_type},
                        timeout=io_timeout,
                        **payload,
                    )
                try:
                    body = response.json()
                except ValueError:
                    body = None
                if not response.is_success:
                    return TranscriptionError(status_category(response.status_code))
                if not isinstance(body, dict) or body.get("error"):
                    return TranscriptionError("invalid_response")
                # Some transforms coerce a missing field into an empty
                # transcript, which would count a malformed reply as silence.
                if (
                    provider in {"elevenlabs", "mistral"} or "text" in body
                ) and not isinstance(body.get("text"), str):
                    return TranscriptionError("invalid_response")
                result = config.transform_audio_transcription_response_for_request(
                    model=model, raw_response=response, optional_params={}
                )
                if not isinstance(result.text, str):
                    return TranscriptionError("invalid_response")
                return result.text
        except httpx.TimeoutException:
            return TranscriptionError("timeout")
        except httpx.TransportError:
            return TranscriptionError("connection")
        except Exception:
            return TranscriptionError("invalid_response")

    return deadline_transcriber(exchange)


def _sdk_model(
    model: str, key: str, base_url: str, azure_version: str | None = None
) -> Transcriber:
    async def exchange(wav: bytes, io_timeout: float) -> str | TranscriptionError:
        try:
            async with httpx.AsyncClient(follow_redirects=False) as http_client:
                if azure_version:
                    client = openai.AsyncAzureOpenAI(
                        api_key=key,
                        azure_endpoint=base_url,
                        api_version=azure_version,
                        http_client=http_client,
                        max_retries=0,
                    )
                else:
                    client = openai.AsyncOpenAI(
                        api_key=key,
                        base_url=base_url,
                        http_client=http_client,
                        max_retries=0,
                    )
                with private_http_exchange():
                    _, response = await acreate_sdk_transcription(
                        client,
                        {"model": model, "file": ("recording.wav", wav, "audio/wav")},
                        io_timeout,
                    )
            text = getattr(response, "text", None)
            if isinstance(text, str):
                return text
            return TranscriptionError("invalid_response")
        except openai.APITimeoutError:
            return TranscriptionError("timeout")
        except openai.APIConnectionError:
            return TranscriptionError("connection")
        except openai.APIStatusError as exc:
            return TranscriptionError(status_category(exc.status_code))
        except (openai.APIResponseValidationError, ValidationError, ValueError):
            return TranscriptionError("invalid_response")
        except Exception:
            return TranscriptionError("unknown")

    return deadline_transcriber(exchange)
