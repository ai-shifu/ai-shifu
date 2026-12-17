"""Stable Live model and voice contracts for Ask selection."""

from flaskr.service.learn.live_ask_config import (
    DEFAULT_GEMINI_LIVE_VOICE,
    GEMINI_LIVE_MODEL_ALLOWLIST,
    GEMINI_LIVE_MODEL_ID,
    GEMINI_LIVE_VOICE_IDS,
    GEMINI_LIVE_VOICE_STYLES,
    GPT_LIVE_MODEL_ID,
    GPT_LIVE_VOICES,
    AskInteractionMode,
    get_ask_interaction_mode,
    get_gemini_live_voice_options,
    is_gemini_live_enabled,
    is_gpt_live_enabled,
    is_live_ask_model,
    is_valid_live_voice,
    live_provider,
    normalize_live_ask_provider_config,
)

# Keep the public catalog importable by integrations from earlier releases.
FollowUpInteractionMode = AskInteractionMode
get_follow_up_interaction_mode = get_ask_interaction_mode
is_live_follow_up_model = is_live_ask_model
normalize_live_follow_up_provider_config = normalize_live_ask_provider_config

__all__ = [
    "DEFAULT_GEMINI_LIVE_VOICE",
    "GEMINI_LIVE_MODEL_ALLOWLIST",
    "GEMINI_LIVE_MODEL_ID",
    "GEMINI_LIVE_VOICE_IDS",
    "GEMINI_LIVE_VOICE_STYLES",
    "GPT_LIVE_MODEL_ID",
    "GPT_LIVE_VOICES",
    "AskInteractionMode",
    "FollowUpInteractionMode",
    "get_ask_interaction_mode",
    "get_follow_up_interaction_mode",
    "get_gemini_live_voice_options",
    "is_gemini_live_enabled",
    "is_gpt_live_enabled",
    "is_live_ask_model",
    "is_live_follow_up_model",
    "is_valid_live_voice",
    "live_provider",
    "normalize_live_ask_provider_config",
    "normalize_live_follow_up_provider_config",
]
