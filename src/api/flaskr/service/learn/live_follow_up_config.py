"""Stable Live follow-up model and voice contracts."""

from __future__ import annotations

import json
from typing import Literal

from flaskr.service.config import get_cached_config, get_config

LIVE_FOLLOW_UP_SESSION_SECONDS = 15 * 60
LIVE_FOLLOW_UP_SESSION_MS = LIVE_FOLLOW_UP_SESSION_SECONDS * 1000

GPT_LIVE_MODEL_ID = "gpt-live-1.1"
GPT_LIVE_VOICES = ("marin", "cedar", "stone", "willow", "pearl", "meridian")
DEFAULT_GPT_LIVE_VOICE = GPT_LIVE_VOICES[0]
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


def is_gpt_live_enabled(*, cached: bool = False) -> bool:
    """Enable paid GPT sessions only with an explicit opt-in and a server key."""
    read = get_cached_config if cached else get_config
    return _config_bool(read("GPT_LIVE_ENABLED", default=False)) and bool(
        str(read("OPENAI_API_KEY") or "").strip()
    )


def live_provider(model: object) -> Literal["openai", "google"] | None:
    """Resolve protocol identity independently of the deployment configuration."""
    name = str(model or "").strip()
    if name == GPT_LIVE_MODEL_ID:
        return "openai"
    if name in GEMINI_LIVE_ONLY_MODEL_IDS:
        return "google"
    return None


def live_usage_provider(model: object) -> Literal["openai", "gemini"]:
    """Keep legacy usage and diagnostic provider labels aligned."""
    return "openai" if live_provider(model) == "openai" else "gemini"


def is_gemini_live_enabled() -> bool:
    """Return whether the global Gemini Live kill switch is enabled."""
    return _config_bool(get_config("GEMINI_LIVE_ENABLED", default=False))


def is_gemini_live_rotation_enabled() -> bool:
    """Allow bounded early credential replacement only after explicit rollout."""
    return _config_bool(get_config("GEMINI_LIVE_ROTATION_ENABLED", default=False))


def is_live_follow_up_model(model: object) -> bool:
    """Identify known Live-only models, including unavailable selections."""
    return live_provider(model) is not None


def get_follow_up_interaction_mode(model: object) -> FollowUpInteractionMode:
    """Resolve the backend-owned interaction mode for a configured model."""
    return "live_voice" if is_live_follow_up_model(model) else "text"


def is_valid_live_voice(voice_id: object) -> bool:
    """Validate an exact provider voiceName identifier."""
    return str(voice_id or "").strip() in GEMINI_LIVE_VOICE_IDS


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

    voice_value = config.get("live_voice")
    normalized_voice = str(voice_value or "").strip()
    owner = live_provider(model)
    voices = {
        "openai": GPT_LIVE_VOICES,
        "google": GEMINI_LIVE_VOICE_IDS,
        None: GEMINI_LIVE_VOICE_IDS.union(GPT_LIVE_VOICES),
    }[owner]
    if normalized_voice and normalized_voice not in voices:
        return {
            "provider": provider,
            "mode": mode,
            "config": config,
        }, "live_voice"

    if is_live_follow_up_model(model):
        if provider != "llm":
            return {
                "provider": provider,
                "mode": mode,
                "config": config,
            }, "provider"
        if mode != "provider_only":
            return {
                "provider": provider,
                "mode": mode,
                "config": config,
            }, "mode"
        config["live_voice"] = normalized_voice or (
            DEFAULT_GPT_LIVE_VOICE if owner == "openai" else DEFAULT_GEMINI_LIVE_VOICE
        )
    elif normalized_voice:
        # Preserve a valid teacher selection when switching temporarily back to
        # a text follow-up model.
        config["live_voice"] = normalized_voice

    return {
        "provider": provider,
        "mode": mode,
        "config": config,
    }, None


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
