"""Verify runtime config billing behavior."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest
from flask import Flask
from flaskr import dao
from flaskr.common import public_urls
from flaskr.common.config import ENV_VARS
from flaskr.route import config as config_route
from flaskr.service.billing.consts import (
    BILLING_DOMAIN_BINDING_STATUS_PENDING,
    BILLING_DOMAIN_BINDING_STATUS_VERIFIED,
    BILLING_DOMAIN_SSL_STATUS_ACTIVE,
    BILLING_DOMAIN_SSL_STATUS_NOT_REQUESTED,
    BILLING_DOMAIN_VERIFICATION_METHOD_DNS_TXT,
    CREDIT_SOURCE_TYPE_MANUAL,
)
from flaskr.service.billing.dtos import RuntimeBillingContextDTO, RuntimeConfigDTO
from flaskr.service.billing.models import BillingDomainBinding, BillingEntitlement
from flaskr.service.billing.runtime_config import (
    build_default_runtime_billing_context,
    build_runtime_billing_context,
)
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.service.shifu.models import AiCourseAuth
from flaskr.util.datetime import now_utc

if TYPE_CHECKING:
    from collections.abc import Iterator

    from flask.testing import FlaskClient


@pytest.fixture
def runtime_config_client(monkeypatch: object) -> Iterator[FlaskClient]:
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
    config_values = {
        "WECHAT_APP_ID": "wechat-app-1",
        "BILL_ENABLED": True,
        "CREATOR_CUSTOMIZATION_ENABLED": True,
        "BILL_CREDIT_PRECISION": 4,
        "STRIPE_PUBLISHABLE_KEY": "pk_test_global",
        "STRIPE_ENABLED": True,
        "PAYMENT_CHANNELS_ENABLED": "alipay,wechatpay,stripe",
        "PAY_ORDER_EXPIRE_TIME": 600,
        "UI_ALWAYS_SHOW_LESSON_TREE": False,
        "LOGO_WIDE_URL": "https://cdn.example.com/global-wide.png",
        "LOGO_SQUARE_URL": "https://cdn.example.com/global-square.png",
        "FAVICON_URL": "https://cdn.example.com/global-favicon.ico",
        "ANALYTICS_UMAMI_SCRIPT": "",
        "ANALYTICS_UMAMI_SITE_ID": "",
        "DEBUG_ERUDA_ENABLED": False,
        "LOGIN_METHODS_ENABLED": "phone",
        "DEFAULT_LOGIN_METHOD": "phone",
        "HOME_URL": "/",
        "CONTACT_US_URL": "",
        "OFFICIAL_SITE_URL": "https://official.example.com",
        "HOST_URL": "https://app.example.com",
        "CURRENCY_SYMBOL": "¥",
        "LEGAL_AGREEMENT_URL_ZH_CN": "/legal/agreement/zh",
        "LEGAL_AGREEMENT_URL_EN_US": "/legal/agreement/en",
        "LEGAL_AGREEMENT_URL_DE_DE": "/legal/agreement/de",
        "LEGAL_AGREEMENT_URL_ES_ES": "/legal/agreement/es",
        "LEGAL_AGREEMENT_URL_FR_FR": "/legal/agreement/fr",
        "LEGAL_AGREEMENT_URL_UR_PK": "/legal/agreement/ur",
        "LEGAL_PRIVACY_URL_ZH_CN": "/legal/privacy/zh",
        "LEGAL_PRIVACY_URL_EN_US": "/legal/privacy/en",
        "LEGAL_PRIVACY_URL_DE_DE": "/legal/privacy/de",
        "LEGAL_PRIVACY_URL_ES_ES": "/legal/privacy/es",
        "LEGAL_PRIVACY_URL_FR_FR": "",
        "LEGAL_PRIVACY_URL_UR_PK": "/legal/privacy/ur",
    }

    monkeypatch.setattr(
        config_route,
        "get_config",
        lambda key, default="": config_values.get(key, default),
    )
    monkeypatch.setattr(
        public_urls,
        "get_config",
        lambda key, default="": config_values.get(key, default),
    )
    monkeypatch.setattr(
        "flaskr.service.common.payment_channels.get_config",
        lambda key, default="": config_values.get(key, default),
    )
    monkeypatch.setattr(
        "flaskr.service.billing.domains.get_config",
        lambda key, default="": config_values.get(key, default),
    )
    monkeypatch.setattr(
        "flaskr.service.billing.customization.get_config",
        lambda key, default="": config_values.get(key, default),
    )
    monkeypatch.setattr(
        "flaskr.service.billing.primitives.get_config",
        lambda key, default="": config_values.get(key, default),
    )
    monkeypatch.setattr(
        "flaskr.service.billing.primitives.get_common_config",
        lambda key, default=None: config_values.get(key, default),
    )
    monkeypatch.setattr(
        "flaskr.common.shifu_context._get_shifu_creator_bid_cached",
        lambda _app, bid: {"shifu-1": "creator-1", "shared": "creator-2"}.get(bid),
    )

    config_route.register_config_handler(app, "/api")

    now = datetime(2026, 4, 8, 12, 0, 0)
    with app.app_context():
        dao.db.create_all()
        dao.db.session.add_all(
            [
                BillingEntitlement(
                    entitlement_bid="runtime-ent-1",
                    creator_bid="creator-1",
                    source_type=CREDIT_SOURCE_TYPE_MANUAL,
                    source_bid="manual-1",
                    branding_enabled=1,
                    custom_domain_enabled=1,
                    priority_class=7702,
                    analytics_tier=7712,
                    support_tier=7722,
                    feature_payload={
                        "branding": {
                            "logo_wide_url": "https://cdn.example.com/creator-wide.png",
                            "logo_square_url": "https://cdn.example.com/creator-square.png",
                            "favicon_url": "https://cdn.example.com/creator-favicon.ico",
                            "home_url": "https://creator.example.com/home",
                            "contact_us_url": "https://creator.example.com/contact",
                        }
                    },
                    effective_from=now - timedelta(days=2),
                    effective_to=None,
                ),
                BillingEntitlement(
                    entitlement_bid="runtime-ent-2",
                    creator_bid="creator-2",
                    source_type=CREDIT_SOURCE_TYPE_MANUAL,
                    source_bid="manual-2",
                    branding_enabled=0,
                    custom_domain_enabled=0,
                    priority_class=7701,
                    analytics_tier=7711,
                    support_tier=7721,
                    effective_from=now - timedelta(days=2),
                    effective_to=None,
                ),
                BillingDomainBinding(
                    domain_binding_bid="runtime-binding-1",
                    creator_bid="creator-1",
                    host="creator.example.com",
                    status=BILLING_DOMAIN_BINDING_STATUS_VERIFIED,
                    verification_method=BILLING_DOMAIN_VERIFICATION_METHOD_DNS_TXT,
                    verification_token="token-runtime-1",
                    last_verified_at=now - timedelta(hours=1),
                    ssl_status=BILLING_DOMAIN_SSL_STATUS_ACTIVE,
                ),
                BillingDomainBinding(
                    domain_binding_bid="runtime-binding-2",
                    creator_bid="creator-2",
                    host="inactive.example.com",
                    status=BILLING_DOMAIN_BINDING_STATUS_VERIFIED,
                    verification_method=BILLING_DOMAIN_VERIFICATION_METHOD_DNS_TXT,
                    verification_token="token-runtime-2",
                    last_verified_at=now - timedelta(hours=1),
                ),
            ]
        )
        dao.db.session.commit()

        with app.test_client() as client:
            yield client

        dao.db.session.remove()
        dao.db.drop_all()


def test_runtime_config_reports_course_upload_limit(
    runtime_config_client: FlaskClient,
) -> None:
    response = runtime_config_client.get("/api/runtime-config")
    assert response.get_json()["data"]["courseUploadMaxBytes"] == 10 * 1024 * 1024

    runtime_config_client.application.config["COURSE_UPLOAD_MAX_BYTES"] = 123456
    response = runtime_config_client.get("/api/runtime-config")
    assert response.get_json()["data"]["courseUploadMaxBytes"] == 123456


def test_runtime_config_returns_billing_extensions_for_custom_domain(
    runtime_config_client: object,
) -> None:
    response = runtime_config_client.get(
        "/api/runtime-config",
        headers={"Host": "creator.example.com"},
    )
    payload = response.get_json(force=True)["data"]

    assert "courseId" not in payload
    assert payload["logoWideUrl"] == "https://cdn.example.com/creator-wide.png"
    assert payload["logoSquareUrl"] == "https://cdn.example.com/creator-square.png"
    assert payload["faviconUrl"] == "https://cdn.example.com/creator-favicon.ico"
    assert payload["homeUrl"] == "https://creator.example.com/home"
    assert payload["contactUsUrl"] == "https://creator.example.com/contact"
    assert payload["officialSiteUrl"] == "https://official.example.com"
    assert payload["billingEnabled"] is True
    assert payload["billingCreditPrecision"] == 4
    # Custom domains cannot complete the WeChat OAuth redirect (error 10003),
    # so the WeChat code flow must be disabled and the app id hidden.
    assert payload["wechatAppId"] == ""
    assert payload["enableWechatCode"] is False
    assert payload["googleOauthRedirect"] == (
        "https://app.example.com/login/google-callback"
    )
    assert payload["entitlements"] == {
        "branding_enabled": True,
        "custom_domain_enabled": True,
        "custom_wechat_enabled": False,
        "custom_payment_enabled": False,
        "priority_class": "priority",
        "analytics_tier": "advanced",
        "support_tier": "business_hours",
    }
    assert payload["branding"] == {
        "logo_wide_url": "https://cdn.example.com/creator-wide.png",
        "logo_square_url": "https://cdn.example.com/creator-square.png",
        "favicon_url": "https://cdn.example.com/creator-favicon.ico",
        "home_url": "https://creator.example.com/home",
        "contact_us_url": "https://creator.example.com/contact",
    }
    assert payload["legalUrls"]["privacy"]["ur-PK"] == "/legal/privacy/ur"
    assert payload["legalUrls"]["agreement"] == {
        "zh-CN": "/legal/agreement/zh",
        "en-US": "/legal/agreement/en",
        "de-DE": "/legal/agreement/de",
        "es-ES": "/legal/agreement/es",
        "fr-FR": "/legal/agreement/fr",
        "ar-SA": "",
        "th-TH": "",
        "ur-PK": "/legal/agreement/ur",
    }
    assert payload["domain"] == {
        "request_host": "creator.example.com",
        "matched": True,
        "is_custom_domain": True,
        "creator_bid": "creator-1",
        "domain_binding_bid": "runtime-binding-1",
        "host": "creator.example.com",
        "binding_status": "verified",
    }


def test_runtime_config_hides_creator_keys_without_matching_capability(
    runtime_config_client: object,
    monkeypatch: object,
) -> None:
    monkeypatch.setattr(
        config_route,
        "resolve_creator_public_integrations",
        lambda _creator_bid: {
            "wechat_oauth": {"app_id": "wx-custom"},
            "stripe": {"publishable_key": "pk_creator"},
        },
    )

    response = runtime_config_client.get(
        "/api/runtime-config?shifu_bid=shifu-1",
        headers={"Host": "creator.example.com"},
    )
    payload = response.get_json(force=True)["data"]

    assert payload["entitlements"]["custom_wechat_enabled"] is False
    assert payload["entitlements"]["custom_payment_enabled"] is False
    assert payload["wechatAppId"] == ""
    assert payload["enableWechatCode"] is False
    assert payload["stripePublishableKey"] == "pk_test_global"
    assert payload["paymentChannels"] == ["alipay", "wechatpay", "stripe"]
    assert payload["paymentConfigurationReady"] is False


def test_runtime_config_uses_origin_header_for_google_redirect_when_host_url_missing(
    runtime_config_client: object,
    monkeypatch: object,
) -> None:
    original_route_get_config = config_route.get_config

    def get_config_override(key: object, default: object = "") -> object:
        if key == "HOST_URL":
            return ""
        return original_route_get_config(key, default)

    monkeypatch.setattr(config_route, "get_config", get_config_override)
    monkeypatch.setattr(public_urls, "get_config", get_config_override)

    response = runtime_config_client.get(
        "/api/runtime-config",
        headers={
            "Origin": "https://frontend-origin.example.com",
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "forwarded.example.com",
        },
    )
    payload = response.get_json(force=True)["data"]

    assert response.status_code == 200
    assert payload["googleOauthRedirect"] == (
        "https://frontend-origin.example.com/login/google-callback"
    )


def test_runtime_config_returns_empty_official_site_url_when_unconfigured(
    runtime_config_client: object,
    monkeypatch: object,
) -> None:
    original_route_get_config = config_route.get_config

    def get_config_override(key: object, default: object = "") -> object:
        if key == "OFFICIAL_SITE_URL":
            return ""
        return original_route_get_config(key, default)

    monkeypatch.setattr(config_route, "get_config", get_config_override)

    response = runtime_config_client.get("/api/runtime-config")
    payload = response.get_json(force=True)["data"]

    assert response.status_code == 200
    assert payload["officialSiteUrl"] == ""


def test_runtime_config_uses_registered_home_url_default_on_config_lock_miss(
    runtime_config_client: object,
    monkeypatch: object,
) -> None:
    original_route_get_config = config_route.get_config

    def get_config_override(key: object, default: object = None) -> object:
        if key == "HOME_URL":
            return default
        return original_route_get_config(key, default)

    monkeypatch.setattr(config_route, "get_config", get_config_override)

    response = runtime_config_client.get("/api/runtime-config")
    payload = response.get_json(force=True)["data"]

    assert response.status_code == 200
    assert ENV_VARS["HOME_URL"].default == "/admin"
    assert payload["homeUrl"] == ENV_VARS["HOME_URL"].default


def test_runtime_config_keeps_global_branding_when_host_binding_is_not_effective(
    runtime_config_client: object,
) -> None:
    response = runtime_config_client.get(
        "/api/runtime-config",
        headers={"Host": "inactive.example.com"},
    )
    payload = response.get_json(force=True)["data"]

    assert payload["logoWideUrl"] == "https://cdn.example.com/global-wide.png"
    assert payload["logoSquareUrl"] == "https://cdn.example.com/global-square.png"
    assert payload["faviconUrl"] == "https://cdn.example.com/global-favicon.ico"
    assert payload["homeUrl"] == "/"
    assert payload["contactUsUrl"] == ""
    assert payload["billingEnabled"] is True
    assert payload["billingCreditPrecision"] == 4
    # Not an effective custom domain -> the WeChat code flow stays enabled.
    assert payload["wechatAppId"] == "wechat-app-1"
    assert payload["enableWechatCode"] is True
    assert payload["entitlements"] == {
        "branding_enabled": False,
        "custom_domain_enabled": False,
        "custom_wechat_enabled": False,
        "custom_payment_enabled": False,
        "priority_class": "standard",
        "analytics_tier": "basic",
        "support_tier": "self_serve",
    }
    assert payload["branding"] == {
        "logo_wide_url": None,
        "logo_square_url": None,
        "favicon_url": None,
        "home_url": None,
        "contact_us_url": None,
    }
    assert payload["domain"] == {
        "request_host": "inactive.example.com",
        "matched": True,
        "is_custom_domain": False,
        "creator_bid": None,
        "domain_binding_bid": None,
        "host": None,
        "binding_status": "verified",
    }


def _assert_global_site_branding(payload: dict[str, object]) -> None:
    assert payload["logoWideUrl"] == "https://cdn.example.com/global-wide.png"
    assert payload["logoSquareUrl"] == "https://cdn.example.com/global-square.png"
    assert payload["faviconUrl"] == "https://cdn.example.com/global-favicon.ico"
    assert payload["homeUrl"] == "/"
    assert payload["contactUsUrl"] == ""
    assert all(value is None for value in payload["branding"].values())


def test_runtime_config_keeps_course_entitlements_without_changing_official_branding(
    runtime_config_client: object,
) -> None:
    response = runtime_config_client.get(
        "/api/runtime-config?shifu_bid=shifu-1",
        headers={"Host": "app.example.com"},
    )
    payload = response.get_json(force=True)["data"]

    _assert_global_site_branding(payload)
    assert payload["billingEnabled"] is True
    assert payload["entitlements"]["branding_enabled"] is True
    assert payload["domain"] == {
        "request_host": "app.example.com",
        "matched": False,
        "is_custom_domain": False,
        "creator_bid": "creator-1",
        "domain_binding_bid": None,
        "host": None,
        "binding_status": None,
    }


def test_runtime_config_keeps_account_entitlements_without_changing_official_branding(
    runtime_config_client: object,
) -> None:
    # Legacy account-specific requests must not replace the site's brand.
    response = runtime_config_client.get(
        "/api/runtime-config?creator_bid=creator-1",
        headers={"Host": "localhost"},
    )
    payload = response.get_json(force=True)["data"]

    _assert_global_site_branding(payload)
    assert payload["entitlements"]["branding_enabled"] is True


@pytest.mark.parametrize("creator_bid", ["creator-1", "creator-2"])
def test_customer_site_branding_does_not_depend_on_the_requested_account(
    runtime_config_client: object,
    creator_bid: str,
) -> None:
    response = runtime_config_client.get(
        "/api/runtime-config",
        query_string={"creator_bid": creator_bid},
        headers={"Host": "creator.example.com"},
    )
    payload = response.get_json(force=True)["data"]

    assert payload["logoWideUrl"] == "https://cdn.example.com/creator-wide.png"
    assert payload["logoSquareUrl"] == "https://cdn.example.com/creator-square.png"
    assert payload["faviconUrl"] == "https://cdn.example.com/creator-favicon.ico"
    assert payload["homeUrl"] == "https://creator.example.com/home"
    assert payload["contactUsUrl"] == "https://creator.example.com/contact"
    assert payload["domain"]["creator_bid"] == "creator-1"
    assert payload["entitlements"]["branding_enabled"] is True


@pytest.mark.parametrize("creator_bid", ["creator-1", "creator-2"])
@pytest.mark.parametrize(
    "host", ["app.example.com", "creator.example.com", "inactive.example.com"]
)
@pytest.mark.parametrize("host_context_available", [True, False])
@pytest.mark.parametrize(
    ("course", "owner"),
    [(None, None), ("shifu-1", "creator-1"), ("shared", "creator-2")],
)
def test_only_an_effective_custom_domain_can_select_a_creator_checkout(
    runtime_config_client: object,
    monkeypatch: object,
    creator_bid: str,
    host: str,
    host_context_available: bool,
    course: str | None,
    owner: str | None,
) -> None:
    if not host_context_available:
        # Best-effort bootstrap lookup can fail before the billing lookup succeeds.
        monkeypatch.setattr(
            "flaskr.common.shifu_context._resolve_host_creator_bid",
            lambda _app, _host: None,
        )
    with runtime_config_client.application.app_context():
        dao.db.session.add(
            AiCourseAuth(
                course_id="shared", user_id="creator-1", status=1, auth_type='["view"]'
            )
        )
        row = BillingEntitlement.query.filter_by(creator_bid="creator-1").one()
        row.feature_payload = {
            **(row.feature_payload or {}),
            "custom_payment_enabled": True,
        }
        dao.db.session.commit()
    requested_accounts = []

    def integrations(account_bid: str) -> dict[str, dict[str, str]]:
        requested_accounts.append(account_bid)
        return {"stripe": {"publishable_key": f"pk_{account_bid}"}}

    monkeypatch.setattr(
        config_route, "resolve_creator_public_integrations", integrations
    )
    query = {"creator_bid": creator_bid}
    if course:
        query["shifu_bid"] = course
    payload = runtime_config_client.get(
        "/api/runtime-config",
        query_string=query,
        headers={"Host": host},
    ).get_json(force=True)["data"]

    custom_checkout = host == "creator.example.com"
    expected_creator_bid = owner or ("creator-1" if custom_checkout else creator_bid)
    assert payload["entitlements"]["branding_enabled"] is (
        expected_creator_bid == "creator-1"
    )
    if custom_checkout:
        assert payload["logoWideUrl"] == "https://cdn.example.com/creator-wide.png"
        assert payload["stripePublishableKey"] == "pk_creator-1"
        assert payload["paymentChannels"] == ["stripe"]
        assert requested_accounts == ["creator-1"]
    else:
        _assert_global_site_branding(payload)
        assert payload["stripePublishableKey"] == "pk_test_global"
        assert payload["paymentChannels"] == ["alipay", "wechatpay", "stripe"]
        assert requested_accounts == []
    assert payload["entitlements"]["custom_payment_enabled"] is custom_checkout
    assert payload["customizationCapabilities"]["custom_payment"] is custom_checkout
    assert payload["paymentConfigurationReady"] is custom_checkout
    assert payload["stripeEnabled"] is True


@pytest.mark.parametrize("domain_payment_enabled", [False, True])
def test_shared_course_cannot_supply_missing_domain_payment_configuration(
    runtime_config_client: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
    domain_payment_enabled: bool,
) -> None:
    with runtime_config_client.application.app_context():
        dao.db.session.add(
            AiCourseAuth(
                course_id="shared", user_id="creator-1", status=1, auth_type='["view"]'
            )
        )
        for row in BillingEntitlement.query.all():
            row.feature_payload = {
                **(row.feature_payload or {}),
                "custom_payment_enabled": (
                    domain_payment_enabled if row.creator_bid == "creator-1" else True
                ),
            }
        dao.db.session.commit()
    monkeypatch.setattr(
        "flaskr.service.billing.customization._active_version_bid",
        lambda bid, provider: (
            "course-stripe" if (bid, provider) == ("creator-2", "stripe") else ""
        ),
    )
    monkeypatch.setattr(
        config_route,
        "resolve_creator_public_integrations",
        lambda bid: (
            {"stripe": {"publishable_key": "pk_course"}} if bid == "creator-2" else {}
        ),
    )
    payload = runtime_config_client.get(
        "/api/runtime-config?shifu_bid=shared&creator_bid=creator-2",
        headers={"Host": "creator.example.com"},
    ).get_json(force=True)["data"]

    assert payload["paymentChannels"] == (
        [] if domain_payment_enabled else ["alipay", "wechatpay", "stripe"]
    )
    assert payload["stripeEnabled"] is not domain_payment_enabled
    assert payload["stripePublishableKey"] == (
        "" if domain_payment_enabled else "pk_test_global"
    )
    assert payload["paymentConfigurationReady"] is False
    assert payload["entitlements"]["custom_payment_enabled"] is domain_payment_enabled


@pytest.mark.parametrize("cause", ["entitlement_lost", "switch_off", "lookup_failed"])
def test_domain_with_unavailable_merchant_cannot_advertise_platform_fallback(
    runtime_config_client: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
    cause: str,
) -> None:
    if cause == "switch_off":
        with runtime_config_client.application.app_context():
            row = BillingEntitlement.query.filter_by(creator_bid="creator-1").one()
            row.feature_payload = {
                **row.feature_payload,
                "custom_payment_enabled": True,
            }
            dao.db.session.commit()
        monkeypatch.setattr(
            "flaskr.service.billing.customization.is_creator_customization_enabled",
            lambda: False,
        )

    def active_version(bid: str, provider: str) -> str:
        if cause == "lookup_failed":
            message = "Integration store unavailable"
            raise RuntimeError(message)
        return "active" if (bid, provider) == ("creator-1", "alipay") else ""

    monkeypatch.setattr(
        "flaskr.service.billing.customization._active_version_bid", active_version
    )
    payload = runtime_config_client.get(
        "/api/runtime-config?shifu_bid=shifu-1",
        headers={"Host": "creator.example.com"},
    ).get_json(force=True)["data"]

    assert payload["customizationCapabilities"]["custom_payment"] is False
    assert payload["paymentChannels"] == []
    assert payload["paymentConfigurationReady"] is False
    assert payload["stripeEnabled"] is False
    assert payload["stripePublishableKey"] == ""
    assert payload["logoWideUrl"] == "https://cdn.example.com/creator-wide.png"


def test_legacy_account_selector_cannot_override_the_requested_course_owner(
    runtime_config_client: object,
) -> None:
    payload = runtime_config_client.get(
        "/api/runtime-config?shifu_bid=shifu-1&creator_bid=creator-2",
        headers={"Host": "app.example.com"},
    ).get_json(force=True)["data"]

    _assert_global_site_branding(payload)
    assert payload["entitlements"]["branding_enabled"] is True
    assert payload["domain"]["creator_bid"] == "creator-1"


@pytest.mark.parametrize("reason", ["unshared", "unknown_owner", "lookup_failed"])
def test_recovered_host_lookup_rejects_inaccessible_courses(
    runtime_config_client: object,
    monkeypatch: pytest.MonkeyPatch,
    reason: str,
) -> None:
    monkeypatch.setattr(
        "flaskr.common.shifu_context._get_shifu_creator_bid_cached",
        lambda *_: None if reason == "unknown_owner" else "creator-2",
    )
    if reason == "lookup_failed":
        monkeypatch.setattr(
            "flaskr.service.shifu.funcs.shifu_permission_verification",
            Mock(side_effect=RuntimeError("Permission check failed")),
        )
    monkeypatch.setattr(
        "flaskr.common.shifu_context._resolve_host_creator_bid",
        lambda _app, _host: None,
    )
    fallback = Mock(wraps=build_default_runtime_billing_context)
    integrations = Mock()
    monkeypatch.setattr(config_route, "build_default_runtime_billing_context", fallback)
    monkeypatch.setattr(
        config_route, "resolve_creator_public_integrations", integrations
    )

    with pytest.raises(AppError) as error:
        runtime_config_client.get(
            "/api/runtime-config?shifu_bid=shifu-2&creator_bid=creator-1",
            headers={"Host": "creator.example.com"},
        )

    assert error.value.code == ERROR_CODE["server.shifu.shifuNotFound"]
    fallback.assert_not_called()
    integrations.assert_not_called()


@pytest.mark.parametrize(
    ("host", "course_creator_bid", "expected_creator_bid"),
    [
        ("app.example.com", "creator-1", "creator-1"),
        ("app.example.com", "creator-2", "creator-2"),
        ("creator.example.com", "creator-1", "creator-1"),
        ("creator.example.com", "creator-2", None),
    ],
)
def test_runtime_builder_preserves_course_ownership_independently_of_legacy_selectors(
    runtime_config_client: object,
    host: str,
    course_creator_bid: str,
    expected_creator_bid: str | None,
) -> None:
    app = runtime_config_client.application
    with app.app_context():
        if expected_creator_bid is None:
            with pytest.raises(AppError) as error:
                build_runtime_billing_context(
                    app,
                    creator_bid="collaborator-account",
                    course_creator_bid=course_creator_bid,
                    request_host=host,
                )
            assert error.value.code == ERROR_CODE["server.shifu.shifuNotFound"]
        else:
            context = build_runtime_billing_context(
                app,
                creator_bid="collaborator-account",
                course_creator_bid=course_creator_bid,
                request_host=host,
            )
            assert context.domain.creator_bid == expected_creator_bid
            assert context.entitlements.branding_enabled is (
                expected_creator_bid == "creator-1"
            )


@pytest.mark.parametrize("invalid_state", ["pending", "tls", "disabled", "expired"])
def test_ineffective_customer_domain_keeps_global_branding_even_with_a_branded_course(
    runtime_config_client: object,
    invalid_state: str,
) -> None:
    with runtime_config_client.application.app_context():
        binding = BillingDomainBinding.query.filter_by(host="creator.example.com").one()
        entitlement = BillingEntitlement.query.filter_by(creator_bid="creator-1").one()
        if invalid_state == "pending":
            binding.status = BILLING_DOMAIN_BINDING_STATUS_PENDING
        elif invalid_state == "tls":
            binding.ssl_status = BILLING_DOMAIN_SSL_STATUS_NOT_REQUESTED
        elif invalid_state == "disabled":
            entitlement.custom_domain_enabled = 0
        else:
            entitlement.effective_to = now_utc() - timedelta(days=1)
        dao.db.session.commit()

    payload = runtime_config_client.get(
        "/api/runtime-config?shifu_bid=shifu-1",
        headers={"Host": "creator.example.com"},
    ).get_json(force=True)["data"]

    _assert_global_site_branding(payload)
    assert payload["domain"]["is_custom_domain"] is False


def test_accidental_customer_binding_cannot_override_the_official_domain(
    runtime_config_client: object,
) -> None:
    from flaskr.service.billing.domains import (
        build_creator_domain_bindings,
        resolve_creator_bid_by_host,
    )

    app = runtime_config_client.application
    with app.app_context():
        assert (
            build_creator_domain_bindings(app, "creator-1").items[0].is_effective
            is True
        )
        binding = BillingDomainBinding.query.filter_by(host="creator.example.com").one()
        binding.host = "app.example.com"
        dao.db.session.commit()
        assert resolve_creator_bid_by_host(app, "APP.EXAMPLE.COM:443") is None
        assert (
            build_creator_domain_bindings(app, "creator-1").items[0].is_effective
            is False
        )

    payload = runtime_config_client.get(
        "/api/runtime-config?shifu_bid=shifu-1",
        headers={"Host": "app.example.com"},
    ).get_json(force=True)["data"]

    _assert_global_site_branding(payload)
    assert payload["domain"]["is_custom_domain"] is False
    assert payload["entitlements"]["branding_enabled"] is True


def test_runtime_config_without_creator_param_keeps_global_defaults(
    runtime_config_client: object,
) -> None:
    # No shifu_bid and no creator_bid -> existing behavior unchanged (global).
    response = runtime_config_client.get(
        "/api/runtime-config",
        headers={"Host": "localhost"},
    )
    payload = response.get_json(force=True)["data"]

    assert payload["logoWideUrl"] != "https://cdn.example.com/creator-wide.png"
    assert payload["entitlements"]["branding_enabled"] is False


def test_runtime_billing_builder_and_route_config_use_dto_outputs(
    runtime_config_client: object,
) -> None:
    app = runtime_config_client.application

    billing_context = build_runtime_billing_context(
        app,
        creator_bid="creator-1",
        request_host="creator.example.com",
    )
    assert isinstance(billing_context, RuntimeBillingContextDTO)
    assert billing_context.__json__()["domain"]["binding_status"] == "verified"

    response = runtime_config_client.get(
        "/api/runtime-config",
        headers={"Host": "creator.example.com"},
    )
    route_payload = response.get_json(force=True)["data"]
    config = RuntimeConfigDTO(**route_payload)

    assert isinstance(config, RuntimeConfigDTO)
    assert config.billing_enabled is True
    assert config.official_site_url == "https://official.example.com"
    assert config.__json__()["legalUrls"]["privacy"] == {
        "zh-CN": "/legal/privacy/zh",
        "en-US": "/legal/privacy/en",
        "de-DE": "/legal/privacy/de",
        "es-ES": "/legal/privacy/es",
        "fr-FR": "",
        "ar-SA": "",
        "th-TH": "",
        "ur-PK": "/legal/privacy/ur",
    }


def test_default_runtime_billing_context_is_database_free(monkeypatch: object) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.runtime_config.resolve_creator_entitlement_state",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("entitlement resolver must not run in default builder")
        ),
    )
    monkeypatch.setattr(
        "flaskr.service.billing.runtime_config.resolve_runtime_domain_result",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("domain resolver must not run in default builder")
        ),
    )
    payload = build_default_runtime_billing_context(
        creator_bid="creator-1",
        request_host="creator.example.com",
    ).__json__()

    assert payload == {
        "entitlements": {
            "branding_enabled": False,
            "custom_domain_enabled": False,
            "custom_wechat_enabled": False,
            "custom_payment_enabled": False,
            "priority_class": "standard",
            "analytics_tier": "basic",
            "support_tier": "self_serve",
        },
        "branding": {
            "logo_wide_url": None,
            "logo_square_url": None,
            "favicon_url": None,
            "home_url": None,
            "contact_us_url": None,
        },
        "domain": {
            "request_host": "creator.example.com",
            "matched": False,
            "is_custom_domain": False,
            "creator_bid": "creator-1",
            "domain_binding_bid": None,
            "host": None,
            "binding_status": None,
        },
    }


def test_runtime_config_reports_disabled_billing_flag(
    runtime_config_client: object,
    monkeypatch: object,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.primitives.get_config",
        lambda key, default="": False if key == "BILL_ENABLED" else default,
    )
    monkeypatch.setattr(
        "flaskr.service.billing.primitives.get_common_config",
        lambda key, default=None: False if key == "BILL_ENABLED" else default,
    )
    monkeypatch.setattr(
        config_route,
        "build_runtime_billing_context",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("billing builder should not run when disabled")
        ),
    )

    response = runtime_config_client.get("/api/runtime-config")
    payload = response.get_json(force=True)["data"]

    assert payload["billingEnabled"] is False
    # Billing disabled means no custom-domain resolution, so the WeChat code
    # flow keeps its global configuration.
    assert payload["wechatAppId"] == "wechat-app-1"
    assert payload["enableWechatCode"] is True
    assert payload["entitlements"] == {
        "branding_enabled": False,
        "custom_domain_enabled": False,
        "custom_wechat_enabled": False,
        "custom_payment_enabled": False,
        "priority_class": "standard",
        "analytics_tier": "basic",
        "support_tier": "self_serve",
    }
    assert payload["domain"] == {
        "request_host": None,
        "matched": False,
        "is_custom_domain": False,
        "creator_bid": None,
        "domain_binding_bid": None,
        "host": None,
        "binding_status": None,
    }


@pytest.mark.parametrize(
    ("origin", "host", "domain_host"),
    [
        ("https://app.example.com", "APP.EXAMPLE.COM:443", "app.example.com"),
        ("http://localhost:3000", "localhost:3000", None),
        ("http://127.0.0.1:3000", "127.0.0.1:3000", None),
    ],
)
def test_official_site_keeps_platform_checkout_when_course_entitlements_fail(
    runtime_config_client: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
    origin: str,
    host: str,
    domain_host: str | None,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.domains.get_config",
        lambda key, default="": origin if key == "HOST_URL" else default,
    )
    monkeypatch.setattr(
        "flaskr.service.billing.runtime_config.resolve_creator_entitlement_state",
        Mock(side_effect=RuntimeError("course entitlements unavailable")),
    )
    response = runtime_config_client.get(
        "/api/runtime-config?shifu_bid=shifu-1",
        headers={"Host": host},
    )
    payload = response.get_json(force=True)["data"]

    assert payload["domain"]["request_host"] == domain_host
    assert payload["entitlements"]["branding_enabled"] is False
    assert payload["paymentChannels"] == ["alipay", "wechatpay", "stripe"]
    assert payload["stripePublishableKey"] == "pk_test_global"
    assert payload["stripeEnabled"] is True
    assert payload["wechatAppId"] == "wechat-app-1"


@pytest.mark.parametrize(
    "failure",
    [
        RuntimeError("boom"),
        AppError(
            "Optional billing is unavailable", ERROR_CODE["server.billing.disabled"]
        ),
    ],
    ids=["unexpected_error", "optional_app_error"],
)
def test_runtime_config_falls_back_when_billing_context_build_fails(
    runtime_config_client: object,
    monkeypatch: object,
    failure: Exception,
) -> None:
    monkeypatch.setattr(
        config_route,
        "build_runtime_billing_context",
        Mock(side_effect=failure),
    )

    response = runtime_config_client.get(
        "/api/runtime-config?shifu_bid=shifu-1",
        headers={"Host": "creator.example.com"},
    )
    payload = response.get_json(force=True)["data"]

    assert payload["billingEnabled"] is True
    assert payload["paymentChannels"] == []
    assert payload["stripePublishableKey"] == ""
    assert payload["enableWechatCode"] is False
    assert payload["logoWideUrl"] == "https://cdn.example.com/global-wide.png"
    assert payload["logoSquareUrl"] == "https://cdn.example.com/global-square.png"
    assert payload["faviconUrl"] == "https://cdn.example.com/global-favicon.ico"
    assert payload["homeUrl"] == "/"
    assert payload["contactUsUrl"] == ""
    assert payload["entitlements"] == {
        "branding_enabled": False,
        "custom_domain_enabled": False,
        "custom_wechat_enabled": False,
        "custom_payment_enabled": False,
        "priority_class": "standard",
        "analytics_tier": "basic",
        "support_tier": "self_serve",
    }
    assert payload["domain"] == {
        "request_host": "creator.example.com",
        "matched": False,
        "is_custom_domain": False,
        "creator_bid": "creator-1",
        "domain_binding_bid": None,
        "host": None,
        "binding_status": None,
    }


@pytest.mark.parametrize("host", ["app.example.com", "creator.example.com"])
@pytest.mark.parametrize("creator_oauth_app", ["", "wx-other", "wx-creator-app"])
def test_wechat_oauth_follows_the_site_even_with_creator_wechat_pay(
    runtime_config_client: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
    host: str,
    creator_oauth_app: str,
) -> None:
    with runtime_config_client.application.app_context():
        entitlement = BillingEntitlement.query.filter_by(creator_bid="creator-1").one()
        entitlement.feature_payload = {
            **(entitlement.feature_payload or {}),
            "custom_payment_enabled": True,
            "custom_wechat_enabled": bool(creator_oauth_app),
        }
        dao.db.session.commit()

    integrations = {"wechatpay": {"app_id": "wx-creator-app"}}
    if creator_oauth_app:
        integrations["wechat_oauth"] = {"app_id": creator_oauth_app}
    monkeypatch.setattr(
        config_route, "resolve_creator_public_integrations", lambda _bid: integrations
    )
    monkeypatch.setitem(
        runtime_config_client.application.config,
        "TRUSTED_PROXY_CIDRS",
        "127.0.0.1/32",
    )
    payload = runtime_config_client.get(
        "/api/runtime-config?shifu_bid=shifu-1",
        headers={"Host": "internal.example.com", "X-Forwarded-Host": f"{host}, proxy"},
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    ).get_json(force=True)["data"]

    assert payload["entitlements"]["custom_wechat_enabled"] is bool(creator_oauth_app)
    if host == "creator.example.com":
        assert payload["paymentChannels"] == ["wechatpay"]
        assert payload["stripeEnabled"] is False
        assert payload["stripePublishableKey"] == ""
        assert payload["paymentConfigurationReady"] is True
        assert payload["wechatAppId"] == ""
        assert payload["enableWechatCode"] is False
    else:
        assert payload["paymentChannels"] == ["alipay", "wechatpay", "stripe"]
        assert payload["wechatAppId"] == "wechat-app-1"
        assert payload["enableWechatCode"] is True


def test_runtime_config_ignores_untrusted_forwarded_host(
    runtime_config_client: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with runtime_config_client.application.app_context():
        entitlement = BillingEntitlement.query.filter_by(creator_bid="creator-1").one()
        entitlement.feature_payload = {
            **(entitlement.feature_payload or {}),
            "custom_payment_enabled": True,
        }
        dao.db.session.commit()

    monkeypatch.setattr(
        config_route,
        "resolve_creator_public_integrations",
        lambda _bid: {"wechatpay": {"app_id": "wx-creator-app"}},
    )
    payload = runtime_config_client.get(
        "/api/runtime-config?shifu_bid=shifu-1",
        headers={
            "Host": "app.example.com",
            "X-Forwarded-Host": "creator.example.com",
        },
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    ).get_json(force=True)["data"]

    assert payload["domain"]["is_custom_domain"] is False
    assert payload["paymentChannels"] == ["alipay", "wechatpay", "stripe"]
    assert payload["paymentConfigurationReady"] is False
