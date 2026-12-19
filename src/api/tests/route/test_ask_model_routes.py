"""Protect model selection for older authoring clients and the Ask API."""

import pytest
from flask import Flask
from flaskr.api import llm
from flaskr.api.llm import live_catalog
from flaskr.service.llm import route


def test_ask_catalog_keeps_legacy_route_and_roles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = Flask(__name__)
    options = [
        {
            "model": "1",
            "display_name": "Text",
            "interaction_mode": "text",
            "allowed_roles": ["main", "follow_up"],
            "billing_mode": "billable",
        },
        {
            "model": "voice",
            "display_name": "Voice",
            "interaction_mode": "live_voice",
            "allowed_roles": ["follow_up"],
            "billing_mode": "free_preview",
        },
    ]
    monkeypatch.setattr(route, "get_ask_models", lambda _app: options)
    route.register_llm_routes(app)
    client = app.test_client()
    legacy = client.get("/api/llm/follow-up-model-list")
    current = client.get("/api/llm/ask-model-list")

    assert legacy.status_code == current.status_code == 200
    assert legacy.get_json() == current.get_json()
    assert [item["allowed_roles"] for item in current.get_json()["data"]] == [
        ["main", "follow_up"],
        ["follow_up"],
    ]


def test_public_ask_catalog_keeps_older_imports() -> None:
    assert llm.is_live_follow_up_model is live_catalog.is_live_ask_model
    assert llm.get_follow_up_models is llm.get_ask_models
    assert llm.is_live_follow_up_model_available is llm.is_live_ask_model_available
    assert live_catalog.FollowUpInteractionMode is live_catalog.AskInteractionMode
    assert (
        live_catalog.get_follow_up_interaction_mode
        is live_catalog.get_ask_interaction_mode
    )
    assert live_catalog.is_live_follow_up_model is live_catalog.is_live_ask_model
    assert (
        live_catalog.normalize_live_follow_up_provider_config
        is live_catalog.normalize_live_ask_provider_config
    )
