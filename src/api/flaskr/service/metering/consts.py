"""Define constants for usage metering."""

from __future__ import annotations

from flaskr.i18n import _

# Use 4-digit numeric codes starting with "1" to distinguish from legacy enums.
BILL_USAGE_TYPE_LLM = 1101
BILL_USAGE_TYPE_TTS = 1102
BILL_USAGE_TYPE_TRANSCRIPTION = 1103

# 1201 is reserved for old rows. It once also implied a payer for standalone
# requests, so never reuse it as a current scene.
BILL_USAGE_SCENE_LEGACY_DEBUG = 1201
BILL_USAGE_SCENE_PREVIEW = 1202
BILL_USAGE_SCENE_LEARN = 1203
BILL_USAGE_SCENE_TRYOUT = 1204
BILL_USAGE_SCENE_PUBLISH = 1205
BILL_USAGE_SCENE_PROFILE = 1206
BILL_USAGE_SCENE_GATEWAY = 1207
BILL_USAGE_SCENE_SYSTEM = 1208
BILL_USAGE_SCENE_DEBUG = 1209
BILL_USAGE_SCENE_PROD = BILL_USAGE_SCENE_LEARN  # Legacy import only.

USAGE_SCENE_NAMES = {
    BILL_USAGE_SCENE_LEARN: "learn",
    BILL_USAGE_SCENE_PREVIEW: "preview",
    BILL_USAGE_SCENE_DEBUG: "debug",
    BILL_USAGE_SCENE_TRYOUT: "tryout",
    BILL_USAGE_SCENE_PUBLISH: "publish",
    BILL_USAGE_SCENE_PROFILE: "profile",
    BILL_USAGE_SCENE_GATEWAY: "gateway",
    BILL_USAGE_SCENE_SYSTEM: "system",
}

BILL_USAGE_TYPE_DICT = {
    _("server.metering.usageTypeLlm"): BILL_USAGE_TYPE_LLM,
    _("server.metering.usageTypeTts"): BILL_USAGE_TYPE_TTS,
}

BILL_USAGE_SCENE_DICT = {
    _("server.metering.usageSceneLearn"): BILL_USAGE_SCENE_LEARN,
    _("server.metering.usageScenePreview"): BILL_USAGE_SCENE_PREVIEW,
    _("server.metering.usageSceneDebug"): BILL_USAGE_SCENE_DEBUG,
    _("server.metering.usageSceneTryout"): BILL_USAGE_SCENE_TRYOUT,
    _("server.metering.usageScenePublish"): BILL_USAGE_SCENE_PUBLISH,
    _("server.metering.usageSceneProfile"): BILL_USAGE_SCENE_PROFILE,
    _("server.metering.usageSceneGateway"): BILL_USAGE_SCENE_GATEWAY,
    _("server.metering.usageSceneSystem"): BILL_USAGE_SCENE_SYSTEM,
}

_LEGACY_USAGE_TYPE_MAP = {
    1: BILL_USAGE_TYPE_LLM,
    2: BILL_USAGE_TYPE_TTS,
}

_LEGACY_USAGE_SCENE_MAP = {
    0: BILL_USAGE_SCENE_TRYOUT,
    BILL_USAGE_SCENE_LEGACY_DEBUG: BILL_USAGE_SCENE_TRYOUT,
    1: BILL_USAGE_SCENE_PREVIEW,
    2: BILL_USAGE_SCENE_LEARN,
}


def normalize_usage_type(
    value: object, *, default: int = BILL_USAGE_TYPE_LLM, strict: bool = False
) -> int:
    """Normalize usage type."""
    if value is None or value == "":
        if strict:
            message = "usage_type is required"
            raise ValueError(message)
        return default
    try:
        numeric_value = int(value)
    except (TypeError, ValueError):
        numeric_value = None
    if numeric_value in (
        BILL_USAGE_TYPE_LLM,
        BILL_USAGE_TYPE_TTS,
        BILL_USAGE_TYPE_TRANSCRIPTION,
    ):
        return int(numeric_value)
    if numeric_value in _LEGACY_USAGE_TYPE_MAP:
        return _LEGACY_USAGE_TYPE_MAP[numeric_value]
    if strict:
        message = "usage_type is invalid"
        raise ValueError(message)
    return default


def normalize_usage_scene(
    value: object, *, default: int = BILL_USAGE_SCENE_LEARN, strict: bool = False
) -> int:
    """Normalize usage scene."""
    if value is None or value == "":
        if strict:
            message = "usage_scene is required"
            raise ValueError(message)
        return default
    try:
        numeric_value = int(value)
    except (TypeError, ValueError):
        numeric_value = None
    if numeric_value in USAGE_SCENE_NAMES:
        return int(numeric_value)
    if numeric_value in _LEGACY_USAGE_SCENE_MAP:
        return _LEGACY_USAGE_SCENE_MAP[numeric_value]
    if strict:
        message = "usage_scene is invalid"
        raise ValueError(message)
    return default


_SCENE_ALIASES = {"production": "learn", "learning": "learn"}


def normalize_usage_scene_name(value: object) -> str:
    """Normalize wire names from older ledger clients and filter requests."""
    name = str(value or "").strip().lower()
    name = _SCENE_ALIASES.get(name, name)
    return name if name in USAGE_SCENE_NAMES.values() else ""


def usage_scene_name(value: object) -> str:
    """Resolve a scene code or wire name without guessing for unknown records."""
    return USAGE_SCENE_NAMES.get(
        normalize_usage_scene(value, default=-1), ""
    ) or normalize_usage_scene_name(value)


def stored_usage_scene_name(value: object) -> str:
    """Read a raw ledger snapshot before converting any scene codes to labels."""
    # The settlement writer persists numeric codes. A literal debug in an
    # old snapshot predates editor debug (1209) and used the legacy meaning.
    if isinstance(value, str) and value.strip().lower() == "debug":
        return "tryout"
    return usage_scene_name(value)
