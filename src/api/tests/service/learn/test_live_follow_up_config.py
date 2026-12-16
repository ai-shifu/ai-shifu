"""Verify server-owned Gemini Live course configuration contracts."""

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


def test_course_contract_rejects_live_primary_model() -> None:
    _normalized, error_field = normalize_live_follow_up_course_config(
        course_model=GEMINI_LIVE_MODEL_ID,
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
    ("model", "voice"), [("gpt-live-1.1", "Kore"), ("gemini-3.8-live", "marin")]
)
def test_live_voices_are_provider_specific(model: str, voice: str) -> None:
    config = {"config": {"live_voice": voice}}
    assert (
        live_follow_up_config.normalize_live_follow_up_provider_config(model, config)[1]
        == "live_voice"
    )
    assert (
        live_follow_up_config.normalize_live_follow_up_provider_config("1", config)[0][
            "config"
        ]
        == config["config"]
    )


def test_gpt_live_catalog_requires_opt_in_and_key_independent_of_gemini(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from flask import Flask
    from flaskr.api import llm

    app = Flask(__name__)
    monkeypatch.setattr(llm, "is_gemini_live_enabled", lambda: False)
    monkeypatch.setattr(llm, "get_legacy_course_model_options", lambda _: [])
    with app.app_context():
        app.config["OPENAI_API_KEY"] = "configured"
        assert llm.get_follow_up_models(app) == []
        app.config["GPT_LIVE_ENABLED"] = True
        [item] = llm.get_follow_up_models(app)
        assert item["model"] == "gpt-live-1.1"
        assert item["interaction_mode"] == "live_voice"
        assert item["allowed_roles"] == ["follow_up"]
        assert item["voices"][0]["voice_id"] == "marin"
        monkeypatch.setattr(llm, "is_gemini_live_enabled", lambda: True)
        monkeypatch.setattr(llm, "GEMINI_MODELS", {GEMINI_LIVE_MODEL_ID})
        monkeypatch.setattr(
            llm,
            "MODEL_SUPPORTED_GENERATION_METHODS",
            {GEMINI_LIVE_MODEL_ID: frozenset({"bidiGenerateContent"})},
        )
        gemini, gpt = llm.get_follow_up_models(app)
        assert gemini["model"] == GEMINI_LIVE_MODEL_ID
        assert gpt == item
        app.config["OPENAI_API_KEY"] = " "
        assert llm.get_follow_up_models(app) == [gemini]
        assert live_follow_up_config.is_live_follow_up_model(item["model"])
        assert (
            normalize_live_follow_up_course_config(
                course_model=item["model"],
                course_follow_up_model="1",
                provider_config={},
            )[1]
            == "model"
        )
