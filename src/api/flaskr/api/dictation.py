"""Select the course's speech recognizer for one finished recording."""

from __future__ import annotations

import base64
import re
from collections.abc import Callable

import httpx
import litellm

from flaskr.api.llm import get_litellm_params_and_model
from flaskr.common import config, llm_routing

Transcriber = Callable[[bytes], str]
_TIMEOUT_SECONDS = 30
DICTATION_MODELS = (config.OPENAI_DICTATION_MODEL, config.QWEN_DICTATION_MODEL)


def default_dictation_model() -> str:
    """Expose only an allowlisted speech model ID from deployment settings."""
    model = str(config.get_config("FOLLOW_UP_DICTATION_MODEL") or "").strip()
    return model if model in DICTATION_MODELS else ""


def available_dictation_models() -> list[str]:
    """List the speech models a teacher can select without sharing credentials."""
    return [model for model in DICTATION_MODELS if resolve_dictation_provider(model)]


def resolve_dictation_provider(model: str = "") -> Transcriber | None:
    """Use the same local readiness checks for the microphone and the upload."""
    enabled = str(config.get_config("FOLLOW_UP_DICTATION_ENABLED")).strip()
    if enabled.lower() not in {"1", "true", "yes", "on"}:
        return None
    if not model:
        model = default_dictation_model()
    if model == config.OPENAI_DICTATION_MODEL:
        if str(config.get_config("OPENAI_API_KEY") or "").strip():
            return _transcribe_openai
    elif model == config.QWEN_DICTATION_MODEL:
        key = llm_routing.config_value("DASHSCOPE_API_KEY", config.get_config)
        workspace = str(config.get_config("DASHSCOPE_WORKSPACE_ID") or "").strip()
        # Only a single DNS label may vary in the Beijing speech endpoint.
        if key and re.fullmatch(
            r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", workspace
        ):
            return lambda wav: _transcribe_qwen(wav, key, workspace)
    return None


def _transcribe_openai(wav: bytes) -> str:
    params, model, provider = get_litellm_params_and_model(
        config.OPENAI_DICTATION_MODEL
    )
    if provider != "openai" or params is None:
        message = "OpenAI transcription unavailable"
        raise ValueError(message)
    return litellm.transcription(
        model=model,
        file=("question.wav", wav, "audio/wav"),
        timeout=_TIMEOUT_SECONDS,
        max_retries=0,
        **params,
    ).text


def _transcribe_qwen(wav: bytes, key: str, workspace: str) -> str:
    # DashScope's native ASR endpoint is separate from the text API base.
    data = "data:audio/wav;base64," + base64.b64encode(wav).decode("ascii")
    audio = {"type": "input_audio", "input_audio": {"data": data}}
    response = httpx.post(
        f"https://{workspace}.cn-beijing.maas.aliyuncs.com"
        "/api/v1/services/aigc/multimodal-generation/generation",
        headers={"Authorization": f"Bearer {key}"},
        json={
            "model": config.QWEN_DICTATION_MODEL.split("/", 1)[1],
            "input": {"messages": [{"role": "user", "content": [audio]}]},
            "parameters": {"format": "wav", "sample_rate": "16000"},
        },
        timeout=_TIMEOUT_SECONDS,
    )
    # Qwen reports a valid recording with no recognized words as HTTP 400.
    if response.status_code == 400:
        error = response.json()
        if (
            error.get("code") == "CLIENT_ERROR"
            and error.get("message") == "ASR_RESPONSE_HAVE_NO_WORDS"
        ):
            return ""
    response.raise_for_status()
    # sentence.text only contains the last sentence of a multi-sentence answer.
    return response.json()["output"]["text"]
