"""Verify server-owned Live course configuration contracts."""

import pytest
from flaskr.common.config import ENV_VARS
from flaskr.service.learn import live_follow_up_config
from flaskr.service.learn.live_follow_up_config import (
    GEMINI_LIVE_MODEL_ID,
    normalize_live_follow_up_course_config,
)


@pytest.mark.parametrize(
    ("model", "expected_mode"),
    [
        ("gemini-3.8-live", "live_voice"),
        ("gpt-live-1.1", "live_voice"),
        ("gemini-3.1-flash-live-preview", "live_voice"),
        ("gemini-3.8-live-extended-thinking", "live_voice"),
        ("gemini-3.8-flash", "text"),
    ],
)
def test_live_only_model_classification_is_independent_of_model_availability(
    model: str, expected_mode: str
) -> None:
    assert GEMINI_LIVE_MODEL_ID == "gemini-3.8-live"
    assert {"gemini-3.8-live"} == live_follow_up_config.GEMINI_LIVE_MODEL_ALLOWLIST
    assert live_follow_up_config.get_follow_up_interaction_mode(model) == expected_mode


@pytest.mark.parametrize(
    ("configured", "enabled"),
    [(None, False), (False, False), ("false", False), ("true", True), (True, True)],
)
def test_credential_rotation_defaults_off_and_requires_explicit_enablement(
    monkeypatch: pytest.MonkeyPatch, configured: object, enabled: bool
) -> None:
    assert ENV_VARS["GEMINI_LIVE_ROTATION_ENABLED"].default is False
    monkeypatch.setattr(
        live_follow_up_config, "get_config", lambda *_a, **_k: configured
    )
    assert live_follow_up_config.is_gemini_live_rotation_enabled() is enabled


@pytest.mark.parametrize("model", [GEMINI_LIVE_MODEL_ID, "gpt-live-1.1"])
def test_course_contract_rejects_live_primary_model(model: str) -> None:
    _normalized, error_field = normalize_live_follow_up_course_config(
        course_model=model,
        course_follow_up_model="gpt-text",
        provider_config={},
    )

    assert error_field == "model"


@pytest.mark.parametrize(
    ("provider_config", "error_field"),
    [
        (
            {
                "provider": "dify",
                "mode": "provider_only",
                "config": {"live_voice": "Kore"},
            },
            "provider",
        ),
        (
            {
                "provider": "llm",
                "mode": "provider_then_llm",
                "config": {"live_voice": "Kore"},
            },
            "mode",
        ),
        (
            {
                "provider": "llm",
                "mode": "provider_only",
                "config": {"live_voice": "InventedVoice"},
            },
            "live_voice",
        ),
    ],
)
def test_course_live_follow_up_enforces_course_provider_and_voice(
    provider_config: dict[str, object],
    error_field: str,
) -> None:
    _normalized, actual_error = normalize_live_follow_up_course_config(
        course_model="gpt-main",
        course_follow_up_model=GEMINI_LIVE_MODEL_ID,
        provider_config=provider_config,
    )

    assert actual_error == error_field


def test_course_live_follow_up_defaults_official_voice() -> None:
    normalized, error_field = normalize_live_follow_up_course_config(
        course_model="gpt-main",
        course_follow_up_model=GEMINI_LIVE_MODEL_ID,
        provider_config={},
    )

    assert error_field is None
    assert normalized == {
        "provider": "llm",
        "mode": "provider_only",
        "config": {"live_voice": "Kore"},
    }


@pytest.mark.parametrize(
    ("voice", "expected_voice"),
    [(None, "marin"), ("cedar", "cedar")],
)
def test_gpt_live_defaults_and_preserves_its_own_voice(
    voice: str | None, expected_voice: str
) -> None:
    normalized, error = normalize_live_follow_up_course_config(
        course_model="1",
        course_follow_up_model="gpt-live-1.1",
        provider_config={"config": {"live_voice": voice}},
    )
    assert error is None
    assert normalized == {
        "provider": "llm",
        "mode": "provider_only",
        "config": {"live_voice": expected_voice},
    }


@pytest.mark.parametrize(
    ("model", "voice"),
    [("gpt-live-1.1", "Kore"), (GEMINI_LIVE_MODEL_ID, "marin")],
)
def test_course_rejects_voice_from_another_live_model(model: str, voice: str) -> None:
    _, error = normalize_live_follow_up_course_config(
        course_model="1",
        course_follow_up_model=model,
        provider_config={"config": {"live_voice": voice}},
    )
    assert error == "live_voice"


@pytest.mark.parametrize(
    ("enabled", "api_key", "available"),
    [(False, "synthetic", False), (True, "", False), (True, "synthetic", True)],
)
def test_gpt_catalog_requires_only_its_own_credentials(
    monkeypatch: pytest.MonkeyPatch, enabled: bool, api_key: str, available: bool
) -> None:
    from flask import Flask
    from flaskr.api import llm
    from flaskr.service.config import config_overrides
    from flaskr.service.llm.route import register_llm_routes

    app = register_llm_routes(Flask(__name__))
    monkeypatch.setattr(llm, "get_legacy_course_model_options", lambda _: [])
    monkeypatch.setattr(llm, "GEMINI_MODELS", [])
    with config_overrides(
        {
            "GEMINI_LIVE_ENABLED": False,
            "GPT_LIVE_ENABLED": enabled,
            "OPENAI_API_KEY": api_key,
            "OPENAI_BASE_URL": "https://api.openai.com/v1",
        }
    ):
        assert llm.is_live_follow_up_model_available("gpt-live-1.1") is available
        response = app.test_client().get("/api/llm/follow-up-model-list")
        models = response.get_json()["data"]
    if not available:
        assert models == []
        return

    assert [item["model"] for item in models] == ["gpt-live-1.1"]
    assert models[0]["interaction_mode"] == "live_voice"
    assert models[0]["allowed_roles"] == ["follow_up"]
    assert models[0]["live_provider"] == "openai"
    assert {voice["voice_id"] for voice in models[0]["voices"]} == {
        "marin",
        "cedar",
        "stone",
        "willow",
        "pearl",
        "meridian",
    }
