"""Stable Live follow-up model and voice contracts."""

from __future__ import annotations

import json
from typing import Literal

from flask import current_app, has_app_context
from flaskr.common.llm_routing import config_value
from flaskr.service.config import get_config

GPT_LIVE_MODEL_ID = "gpt-live-1.1"
GPT_LIVE_VOICES = ("marin", "cedar", "stone", "willow", "pearl", "meridian")
GEMINI_LIVE_MODEL_ID = "gemini-3.8-live"
GEMINI_LIVE_MODEL_ALLOWLIST = frozenset({GEMINI_LIVE_MODEL_ID})
# Protocol identity is broader than availability: unsupported Live-only models
# must remain blocked from text/SSE, even when a proxy omits capability metadata.
GEMINI_LIVE_ONLY_MODEL_IDS = GEMINI_LIVE_MODEL_ALLOWLIST | {
    "gemini-3.1-flash-live-preview",
    "gemini-3.8-live-extended-thinking",
}
DEFAULT_GEMINI_LIVE_VOICE = "Kore"

# Google documents these identifiers as the 30 prebuilt voiceName values
# supported by native-audio models. Keep the provider identifiers stable; the
# frontend may localize the accompanying style labels independently.
GEMINI_LIVE_VOICE_STYLES: tuple[tuple[str, str], ...] = (
    ("Zephyr", "Bright"),
    ("Puck", "Upbeat"),
    ("Charon", "Informative"),
    ("Kore", "Firm"),
    ("Fenrir", "Excitable"),
    ("Leda", "Youthful"),
    ("Orus", "Firm"),
    ("Aoede", "Breezy"),
    ("Callirrhoe", "Easy-going"),
    ("Autonoe", "Bright"),
    ("Enceladus", "Breathy"),
    ("Iapetus", "Clear"),
    ("Umbriel", "Easy-going"),
    ("Algieba", "Smooth"),
    ("Despina", "Smooth"),
    ("Erinome", "Clear"),
    ("Algenib", "Gravelly"),
    ("Rasalgethi", "Informative"),
    ("Laomedeia", "Upbeat"),
    ("Achernar", "Soft"),
    ("Alnilam", "Firm"),
    ("Schedar", "Even"),
    ("Gacrux", "Mature"),
    ("Pulcherrima", "Forward"),
    ("Achird", "Friendly"),
    ("Zubenelgenubi", "Casual"),
    ("Vindemiatrix", "Gentle"),
    ("Sadachbia", "Lively"),
    ("Sadaltager", "Knowledgeable"),
    ("Sulafat", "Warm"),
)
GEMINI_LIVE_VOICE_IDS = frozenset(
    voice_id for voice_id, _style in GEMINI_LIVE_VOICE_STYLES
)

FollowUpInteractionMode = Literal["text", "live_voice"]


def _config_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def gpt_live_api_key() -> str:
    """Resolve the deployment opt-in without DB or Redis I/O on readiness probes."""
    if not has_app_context() or not _config_bool(
        current_app.config.get("GPT_LIVE_ENABLED")
    ):
        return ""
    return config_value("OPENAI_API_KEY", current_app.config.get)


def is_gemini_live_enabled() -> bool:
    """Return whether the global Gemini Live kill switch is enabled."""
    return _config_bool(get_config("GEMINI_LIVE_ENABLED", default=False))


def is_gemini_live_rotation_enabled() -> bool:
    """Allow bounded early credential replacement only after explicit rollout."""
    return _config_bool(get_config("GEMINI_LIVE_ROTATION_ENABLED", default=False))


def is_live_follow_up_model(model: object) -> bool:
    """Identify known Live-only models, including unavailable selections."""
    name = str(model or "").strip()
    return name == GPT_LIVE_MODEL_ID or name in GEMINI_LIVE_ONLY_MODEL_IDS


def get_follow_up_interaction_mode(model: object) -> FollowUpInteractionMode:
    """Resolve the backend-owned interaction mode for a configured model."""
    return "live_voice" if is_live_follow_up_model(model) else "text"


def is_valid_live_voice(voice_id: object, model: object = None) -> bool:
    """Validate the selected model's voice or a retained voice in text mode."""
    voice = str(voice_id or "").strip()
    name = str(model or "").strip()
    if name == GPT_LIVE_MODEL_ID:
        return voice in GPT_LIVE_VOICES
    if name in GEMINI_LIVE_ONLY_MODEL_IDS:
        return voice in GEMINI_LIVE_VOICE_IDS
    return voice in GEMINI_LIVE_VOICE_IDS or voice in GPT_LIVE_VOICES


def get_gemini_live_voice_options() -> list[dict[str, str]]:
    """Return JSON-ready voice metadata in the documented provider order."""
    return [
        {"voice_id": voice_id, "style": style}
        for voice_id, style in GEMINI_LIVE_VOICE_STYLES
    ]


def normalize_live_follow_up_provider_config(
    model: object,
    provider_config: object,
) -> tuple[dict[str, object], str | None]:
    """Normalize and validate the provider contract for a follow-up model.

    The returned error field is suitable for a bounded parameter error. Live
    sessions are deliberately restricted to the built-in LLM in provider-only
    mode; external workflows and knowledge providers cannot proxy Live audio.
    """
    parsed: dict[str, object] = {}
    if isinstance(provider_config, dict):
        parsed = provider_config
    elif isinstance(provider_config, str) and provider_config.strip():
        try:
            loaded = json.loads(provider_config)
        except json.JSONDecodeError:
            loaded = {}
        if isinstance(loaded, dict):
            parsed = loaded
    provider = str(parsed.get("provider") or "llm").strip().lower()
    mode = str(parsed.get("mode") or "provider_only").strip().lower()
    raw_config = parsed.get("config")
    config = dict(raw_config) if isinstance(raw_config, dict) else {}

    result = {"provider": provider, "mode": mode, "config": config}
    voice = str(config.get("live_voice") or "").strip()
    live = is_live_follow_up_model(model)
    gpt = str(model or "").strip() == GPT_LIVE_MODEL_ID
    if voice and not is_valid_live_voice(voice, model):
        return result, "live_voice"
    if live:
        if provider != "llm":
            return result, "provider"
        if mode != "provider_only":
            return result, "mode"
        config["live_voice"] = voice or (
            GPT_LIVE_VOICES[0] if gpt else DEFAULT_GEMINI_LIVE_VOICE
        )
    elif voice:
        config["live_voice"] = voice
    return result, None


def normalize_live_follow_up_course_config(
    *,
    course_model: object,
    course_follow_up_model: object,
    provider_config: object,
) -> tuple[dict[str, object], str | None]:
    """Validate the course-owned teaching and follow-up model selections."""
    normalized, error_field = normalize_live_follow_up_provider_config(
        course_follow_up_model,
        provider_config,
    )
    if is_live_follow_up_model(course_model):
        return normalized, "model"
    return normalized, error_field
