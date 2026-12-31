"""Verify billing ownership behavior."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from flask import Flask
from flaskr import dao
from flaskr.service.billing.ownership import (
    resolve_shifu_creator_bid,
    resolve_usage_creator_bid,
)
from flaskr.service.metering.api import UsageContext, record_llm_usage
from flaskr.service.metering.consts import (
    BILL_USAGE_SCENE_LEGACY_DEBUG,
    BILL_USAGE_SCENE_PREVIEW,
    BILL_USAGE_SCENE_PROD,
    BILL_USAGE_TYPE_LLM,
    BILL_USAGE_TYPE_TTS,
    USAGE_SCENE_NAMES,
)
from flaskr.service.metering.models import BillUsageRecord
from flaskr.service.shifu.models import DraftShifu, PublishedShifu

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture
def billing_ownership_app() -> Iterator[Flask]:
    app = Flask(__name__)
    app.testing = True
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_BINDS={
            "ai_shifu_saas": "sqlite:///:memory:",
            "ai_shifu_admin": "sqlite:///:memory:",
        },
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        TZ="UTC",
    )
    dao.db.init_app(app)
    with app.app_context():
        dao.db.create_all()
        yield app
        dao.db.session.remove()
        dao.db.drop_all()


def test_resolve_shifu_creator_bid_prefers_draft_record(
    billing_ownership_app: Flask,
) -> None:
    with billing_ownership_app.app_context():
        dao.db.session.add(
            DraftShifu(
                shifu_bid="shifu-1",
                created_user_bid="creator-draft-1",
            )
        )
        dao.db.session.add(
            PublishedShifu(
                shifu_bid="shifu-1",
                created_user_bid="creator-published-1",
            )
        )
        dao.db.session.commit()

    assert (
        resolve_shifu_creator_bid(billing_ownership_app, "shifu-1") == "creator-draft-1"
    )


def test_resolve_usage_creator_bid_accepts_usage_record(
    billing_ownership_app: Flask,
) -> None:
    with billing_ownership_app.app_context():
        dao.db.session.add(
            PublishedShifu(
                shifu_bid="shifu-usage-1",
                created_user_bid="creator-usage-1",
            )
        )
        usage = BillUsageRecord(
            usage_bid="usage-1",
            shifu_bid="shifu-usage-1",
        )
        dao.db.session.add(usage)
        dao.db.session.commit()

    with billing_ownership_app.app_context():
        persisted_usage = BillUsageRecord.query.filter_by(usage_bid="usage-1").one()

    assert (
        resolve_usage_creator_bid(billing_ownership_app, persisted_usage)
        == "creator-usage-1"
    )


def test_resolve_usage_creator_bid_accepts_usage_payload_dict(
    billing_ownership_app: Flask,
) -> None:
    with billing_ownership_app.app_context():
        dao.db.session.add(
            PublishedShifu(
                shifu_bid="shifu-payload-1",
                created_user_bid="creator-payload-1",
            )
        )
        dao.db.session.commit()

    assert (
        resolve_usage_creator_bid(
            billing_ownership_app,
            {"usage_bid": "usage-payload-1", "shifu_bid": "shifu-payload-1"},
        )
        == "creator-payload-1"
    )


@pytest.mark.parametrize(
    ("usage_scene", "usage_bid"),
    [
        (BILL_USAGE_SCENE_PROD, "usage-prod-1"),
        (BILL_USAGE_SCENE_PREVIEW, "usage-preview-1"),
        (BILL_USAGE_SCENE_LEGACY_DEBUG, "usage-debug-1"),
    ],
)
def test_resolve_usage_creator_bid_uses_same_creator_for_all_billing_scenes(
    billing_ownership_app: Flask,
    usage_scene: int,
    usage_bid: str,
) -> None:
    with billing_ownership_app.app_context():
        dao.db.session.add(
            PublishedShifu(
                shifu_bid="shifu-scene-1",
                created_user_bid="creator-scene-1",
            )
        )
        dao.db.session.commit()

    assert (
        resolve_usage_creator_bid(
            billing_ownership_app,
            {
                "usage_bid": usage_bid,
                "shifu_bid": "shifu-scene-1",
                "usage_scene": usage_scene,
            },
        )
        == "creator-scene-1"
    )


def test_resolve_usage_creator_bid_returns_none_without_match(
    billing_ownership_app: Flask,
) -> None:
    assert resolve_shifu_creator_bid(billing_ownership_app, "") is None
    assert (
        resolve_usage_creator_bid(
            billing_ownership_app,
            {"usage_bid": "usage-missing-1", "shifu_bid": "missing-shifu-1"},
        )
        is None
    )


def test_resolve_usage_creator_bid_falls_back_to_legacy_debug_creator_user_bid(
    billing_ownership_app: Flask,
) -> None:
    assert (
        resolve_usage_creator_bid(
            billing_ownership_app,
            {
                "usage_bid": "usage-debug-direct-1",
                "user_bid": "creator-debug-direct-1",
                "shifu_bid": "",
                "usage_scene": BILL_USAGE_SCENE_LEGACY_DEBUG,
            },
        )
        == "creator-debug-direct-1"
    )


@pytest.mark.parametrize(
    ("extra", "usage_scene", "usage_type", "expected"),
    [
        (
            {"billing_source": "model_gateway"},
            BILL_USAGE_SCENE_PROD,
            BILL_USAGE_TYPE_LLM,
            "gateway-user",
        ),
        ({}, BILL_USAGE_SCENE_PROD, BILL_USAGE_TYPE_LLM, None),
        ({"billing_source": "other"}, BILL_USAGE_SCENE_PROD, BILL_USAGE_TYPE_LLM, None),
        (
            {"billing_source": "model_gateway"},
            BILL_USAGE_SCENE_PREVIEW,
            BILL_USAGE_TYPE_LLM,
            None,
        ),
        (
            {"billing_source": "model_gateway"},
            BILL_USAGE_SCENE_PROD,
            BILL_USAGE_TYPE_TTS,
            None,
        ),
    ],
)
def test_gateway_usage_resolves_only_server_marked_account_usage(
    billing_ownership_app: Flask,
    extra: dict,
    usage_scene: int,
    usage_type: int,
    expected: str | None,
) -> None:
    payload = {
        "user_bid": "gateway-user",
        "shifu_bid": "",
        "extra": extra,
        "usage_scene": usage_scene,
        "usage_type": usage_type,
    }
    assert resolve_usage_creator_bid(billing_ownership_app, payload) == expected
    assert (
        resolve_usage_creator_bid(billing_ownership_app, BillUsageRecord(**payload))
        == expected
    )


def test_course_ownership_takes_priority_over_gateway_marker(
    billing_ownership_app: Flask,
) -> None:
    with billing_ownership_app.app_context():
        dao.db.session.add(
            PublishedShifu(shifu_bid="course-priority", created_user_bid="course-owner")
        )
        dao.db.session.commit()
    assert (
        resolve_usage_creator_bid(
            billing_ownership_app,
            {
                "user_bid": "learner",
                "shifu_bid": "course-priority",
                "usage_scene": BILL_USAGE_SCENE_PROD,
                "usage_type": BILL_USAGE_TYPE_LLM,
                "extra": {"billing_source": "model_gateway"},
            },
        )
        == "course-owner"
    )


@pytest.mark.parametrize("scene", USAGE_SCENE_NAMES)
def test_only_explicit_account_usage_is_self_paid_in_every_scene(
    billing_ownership_app: Flask,
    scene: int,
) -> None:
    record = BillUsageRecord(
        user_bid="account",
        shifu_bid="",
        usage_scene=scene,
        usage_type=BILL_USAGE_TYPE_LLM,
    )
    assert resolve_usage_creator_bid(billing_ownership_app, record) is None
    record.extra = {"billing_payer": "account"}
    assert resolve_usage_creator_bid(billing_ownership_app, record) is None
    record.extra = {"billing_source": "model_gateway", "billing_payer": "account"}
    assert resolve_usage_creator_bid(billing_ownership_app, record) == "account"
    record.usage_type = BILL_USAGE_TYPE_TTS
    assert resolve_usage_creator_bid(billing_ownership_app, record) is None


def test_missing_legacy_scene_never_creates_a_payer(
    billing_ownership_app: Flask,
) -> None:
    usage = BillUsageRecord(
        user_bid="old-account", usage_scene=0, usage_type=BILL_USAGE_TYPE_LLM
    )
    assert resolve_usage_creator_bid(billing_ownership_app, usage) is None


@pytest.mark.parametrize("scene", USAGE_SCENE_NAMES)
@pytest.mark.parametrize(
    "metadata",
    [
        {},
        {"billing_source": "model_gateway"},
        {"billing_source": "model_gateway", "billing_payer": "account"},
    ],
)
def test_free_form_metadata_cannot_assign_a_payer(
    billing_ownership_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    scene: int,
    metadata: dict[str, str],
) -> None:
    monkeypatch.setattr(
        "flaskr.service.metering.recorder._enqueue_usage_settlement",
        lambda *_args, **_kwargs: None,
    )
    record_llm_usage(
        billing_ownership_app,
        UsageContext(user_bid="operator", usage_scene=scene),
        usage_bid="unbound-usage",
        provider="provider",
        model="model",
        is_stream=False,
        input=1000,
        output=1,
        total=1001,
        extra=metadata,
    )
    row = BillUsageRecord.query.one()
    assert row.usage_scene == scene
    assert row.extra == {"billing_payer": "none"}
    assert resolve_usage_creator_bid(billing_ownership_app, row) is None
    # A mislabeled current record must never enter legacy ownership inference.
    row.usage_scene = BILL_USAGE_SCENE_LEGACY_DEBUG
    assert resolve_usage_creator_bid(billing_ownership_app, row) is None
