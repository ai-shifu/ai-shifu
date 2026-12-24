"""Verify legacy purchase flow behavior."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import flaskr.common.config as common_config
import pytest
from cryptography.fernet import Fernet
from flask import Flask
from flaskr import dao
from flaskr.common import shifu_context
from flaskr.dao.uow import unit_of_work
from flaskr.framework.plugin import plugin_manager
from flaskr.service.billing import customization
from flaskr.service.billing.consts import (
    BILLING_DOMAIN_BINDING_STATUS_VERIFIED,
    BILLING_DOMAIN_SSL_STATUS_ACTIVE,
)
from flaskr.service.billing.entitlements import grant_creator_manual_entitlement
from flaskr.service.billing.models import BillingDomainBinding, BillingOrder
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.service.config import config_overrides, get_config
from flaskr.service.order import funs as order_funs
from flaskr.service.order.consts import (
    ORDER_STATUS_INIT,
    ORDER_STATUS_REPRICING,
    ORDER_STATUS_SUCCESS,
    ORDER_STATUS_TO_BE_PAID,
)
from flaskr.service.order.funs import (
    BuyRecordDTO,
    assign_free_order_payment_channel,
    generate_charge,
    init_buy_record,
    query_buy_record,
)
from flaskr.service.order.models import AlipayOrder, Order, StripeOrder
from flaskr.service.order.payment_providers import PaymentCreationResult
from flaskr.service.order.payment_providers.base import (
    PaymentCancellationResult,
    PaymentNotificationResult,
)
from flaskr.service.shifu.models import AiCourseAuth

if TYPE_CHECKING:
    from collections.abc import Iterator

    from flaskr.service.order.payment_providers.base import PaymentRequest


def _reset_config_cache(*keys: str) -> None:
    for key in keys:
        common_config.__ENHANCED_CONFIG__._cache.pop(key, None)


@pytest.fixture(autouse=True)
def clear_legacy_order_url_config_cache() -> Iterator[None]:
    _reset_config_cache("HOST_URL", "PATH_PREFIX")
    yield
    _reset_config_cache("HOST_URL", "PATH_PREFIX")


@pytest.fixture
def legacy_order_app() -> Iterator[Flask]:
    app = Flask(__name__)
    app.testing = True
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_BINDS={
            "ai_shifu_saas": "sqlite:///:memory:",
            "ai_shifu_admin": "sqlite:///:memory:",
        },
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        REDIS_KEY_PREFIX="legacy-order-test",
        TZ="UTC",
    )
    dao.db.init_app(app)
    with app.app_context():
        dao.db.create_all()
        yield app
        dao.db.session.remove()
        dao.db.drop_all()


def test_legacy_order_purchase_flow_stays_on_order_tables(
    legacy_order_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def get_shifu_info(app: object, bid: str, preview_mode: object) -> SimpleNamespace:
        del app, bid, preview_mode
        return SimpleNamespace(
            price=Decimal("99.00"),
            title="Legacy course",
            description="Legacy checkout flow",
        )

    monkeypatch.setattr(order_funs, "get_shifu_creator_bid", lambda _app, _bid: "u1")
    monkeypatch.setattr(order_funs, "set_shifu_context", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        order_funs,
        "get_shifu_info",
        get_shifu_info,
    )
    monkeypatch.setattr(
        order_funs, "apply_promo_campaigns", lambda *_args, **_kwargs: []
    )
    monkeypatch.setattr(
        order_funs, "resolve_creator_public_integrations", lambda _creator_bid: {}
    )
    monkeypatch.setattr(
        order_funs,
        "resolve_payment_integration_for_new_order",
        lambda *_args, **_kwargs: None,
    )

    def _fake_wechatpay_charge(**kwargs: object) -> object:
        buy_record = kwargs["buy_record"]
        buy_record.status = ORDER_STATUS_TO_BE_PAID
        dao.db.session.add(buy_record)
        dao.db.session.commit()
        return BuyRecordDTO(
            buy_record.order_bid,
            buy_record.user_bid,
            buy_record.paid_price,
            kwargs["channel"],
            "legacy-qr-url",
            payment_channel="wechatpay",
        )

    monkeypatch.setattr(
        order_funs,
        "_generate_wechatpay_charge",
        _fake_wechatpay_charge,
    )
    monkeypatch.setattr(
        "flaskr.service.common.payment_channels.get_config",
        lambda key, default="": (
            "alipay,wechatpay" if key == "PAYMENT_CHANNELS_ENABLED" else default
        ),
    )

    init_result = init_buy_record(
        legacy_order_app,
        "legacy-user-1",
        "legacy-course-1",
    )
    charge_result = generate_charge(
        legacy_order_app,
        init_result.order_id,
        "wx_pub_qr",
        "127.0.0.1",
    )
    query_result = query_buy_record(legacy_order_app, init_result.order_id)

    assert charge_result.payment_channel == "wechatpay"
    assert charge_result.channel == "wx_pub_qr"
    assert charge_result.qr_url == "legacy-qr-url"
    assert query_result.order_id == init_result.order_id
    assert query_result.user_id == "legacy-user-1"
    assert query_result.course_id == "legacy-course-1"

    with legacy_order_app.app_context():
        order = Order.query.filter(Order.order_bid == init_result.order_id).first()

        assert order is not None
        assert order.status == ORDER_STATUS_TO_BE_PAID
        assert order.payment_channel == "wechatpay"
        assert BillingOrder.query.count() == 0


@pytest.mark.parametrize(
    ("enabled_payment_channels", "expected_payment_channel"),
    [("alipay,wechatpay", "alipay"), ("stripe", "stripe"), ("", "")],
)
def test_zero_price_order_completes_with_market_channel_without_provider(
    legacy_order_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    enabled_payment_channels: str,
    expected_payment_channel: str,
) -> None:
    monkeypatch.setattr(order_funs, "get_shifu_creator_bid", lambda *_args: "u1")
    monkeypatch.setattr(order_funs, "set_shifu_context", lambda *_args: None)
    monkeypatch.setattr(
        order_funs,
        "get_shifu_info",
        lambda *_args, **_kwargs: SimpleNamespace(
            price=Decimal("0.00"), title="Free course", description="Free"
        ),
    )
    monkeypatch.setattr(order_funs, "apply_promo_campaigns", lambda *_a, **_k: [])
    monkeypatch.setattr(order_funs, "set_user_state", lambda *_args: None)
    monkeypatch.setattr(
        "flaskr.service.common.payment_channels.get_config",
        lambda key, default=None: (
            enabled_payment_channels if key == "PAYMENT_CHANNELS_ENABLED" else default
        ),
    )
    notification_calls: list[str] = []
    monkeypatch.setattr(
        order_funs,
        "send_order_feishu",
        lambda _app, order_bid: notification_calls.append(order_bid),
    )
    provider_calls: list[str] = []

    def record_provider_call(name: str) -> None:
        provider_calls.append(name)

    monkeypatch.setattr(
        order_funs,
        "get_payment_provider",
        record_provider_call,
    )

    result = init_buy_record(legacy_order_app, "free-user", "free-course")
    repeated = init_buy_record(legacy_order_app, "free-user", "free-course")

    assert result.status == ORDER_STATUS_SUCCESS
    assert repeated.order_id == result.order_id
    assert Decimal(result.value_to_pay) == Decimal("0.00")
    assert provider_calls == []
    assert notification_calls == [result.order_id]
    with legacy_order_app.app_context():
        order = Order.query.filter_by(order_bid=result.order_id).one()
        assert order.status == ORDER_STATUS_SUCCESS
        assert order.payment_channel == expected_payment_channel
        assert Order.query.filter_by(user_bid="free-user").count() == 1


@pytest.mark.parametrize("payment_channel", ["manual", "open_api"])
def test_free_order_keeps_explicit_non_provider_channel(
    monkeypatch: pytest.MonkeyPatch, payment_channel: str
) -> None:
    order = SimpleNamespace(
        payment_channel=payment_channel,
        status=ORDER_STATUS_INIT,
    )

    def fail_if_called() -> None:
        pytest.fail("market provider should not be resolved")

    monkeypatch.setattr(
        "flaskr.service.order.funs.resolve_market_payment_provider", fail_if_called
    )

    assign_free_order_payment_channel(order)

    assert order.payment_channel == payment_channel


def test_successful_order_retry_does_not_reprice_purchase_history(
    legacy_order_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(order_funs, "get_shifu_creator_bid", lambda *_args: "u1")
    monkeypatch.setattr(order_funs, "set_shifu_context", lambda *_args: None)
    monkeypatch.setattr(
        order_funs,
        "get_shifu_info",
        lambda *_args, **_kwargs: SimpleNamespace(price=Decimal("20.00")),
    )
    with legacy_order_app.app_context():
        order = Order(
            order_bid="paid-order",
            user_bid="paid-user",
            shifu_bid="paid-course",
            creator_bid="u1",
            payable_price=Decimal("20.00"),
            paid_price=Decimal("20.00"),
            status=ORDER_STATUS_SUCCESS,
        )
        dao.db.session.add(order)
        dao.db.session.commit()

    monkeypatch.setattr(
        order_funs,
        "_sync_order_campaign_pricing",
        lambda *_args, **_kwargs: pytest.fail("successful orders must not be repriced"),
    )

    result = init_buy_record(legacy_order_app, "paid-user", "paid-course")

    assert result.order_id == "paid-order"
    assert Decimal(result.value_to_pay) == Decimal("20.00")


def test_repricing_order_retry_reuses_the_same_business_order(
    legacy_order_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(order_funs, "get_shifu_creator_bid", lambda *_args: "u1")
    monkeypatch.setattr(order_funs, "set_shifu_context", lambda *_args: None)
    monkeypatch.setattr(
        order_funs,
        "get_shifu_info",
        lambda *_args, **_kwargs: SimpleNamespace(price=Decimal("200.00")),
    )
    with legacy_order_app.app_context():
        dao.db.session.add(
            Order(
                order_bid="repricing-order",
                user_bid="repricing-user",
                shifu_bid="repricing-course",
                creator_bid="u1",
                payable_price=Decimal("200.00"),
                paid_price=Decimal("200.00"),
                status=ORDER_STATUS_REPRICING,
            )
        )
        dao.db.session.commit()

    result = init_buy_record(
        legacy_order_app,
        "repricing-user",
        "repricing-course",
    )

    assert result.order_id == "repricing-order"
    with legacy_order_app.app_context():
        assert Order.query.filter_by(user_bid="repricing-user").count() == 1


class _FakeSaasConfigFuncs:
    @dataclass
    class SaasUserConfigCreateDTO:
        user_bid: str
        key: str
        value: str
        is_encrypted: int | bool = 0
        remark: str = ""
        updated_by: str = ""
        config_bid: str = ""

    def __init__(self) -> None:
        self._by_bid: dict[str, dict[str, Any]] = {}
        self._by_user_key: dict[tuple[str, str], str] = {}
        self._next_id = 1

    def create_versioned_saas_user_config(
        self,
        app: object,
        *,
        user_bid: str,
        key: str,
        value: str,
        is_encrypted: bool,
        remark: str,
        updated_by: str,
        config_bid: str,
    ) -> None:
        del app, is_encrypted, remark, updated_by
        self._by_bid[config_bid] = {
            "id": self._next_id,
            "config_bid": config_bid,
            "user_bid": user_bid,
            "key": key,
            "value": value,
            "deleted": 0,
        }
        self._next_id += 1

    def create_or_update_saas_user_config(self, app: object, dto: object) -> None:
        del app
        self._by_user_key[(dto.user_bid, dto.key)] = dto.value
        if dto.config_bid:
            self._by_bid[dto.config_bid] = {
                "id": self._next_id,
                "config_bid": dto.config_bid,
                "user_bid": dto.user_bid,
                "key": dto.key,
                "value": dto.value,
                "deleted": 0,
            }
            self._next_id += 1

    def get_sass_config(self, user_bid: str, key: str, default: str = "") -> str:
        return self._by_user_key.get((user_bid, key), default)

    def get_saas_user_config_value_by_bid(self, app: object, config_bid: str) -> object:
        del app
        record = self._by_bid.get(config_bid)
        return None if record is None else record["value"]

    def update_saas_user_config_version(
        self,
        app: object,
        *,
        config_bid: str,
        value: str,
        is_encrypted: bool,
    ) -> None:
        del app, is_encrypted
        self._by_bid[config_bid]["value"] = value

    def soft_delete_saas_user_config(
        self, app: object, user_bid: str, key: str
    ) -> None:
        del app
        self._by_user_key.pop((user_bid, key), None)


class _FakeSaasColumn:
    __hash__ = None

    def __init__(self, name: str) -> None:
        self.name = name

    def __eq__(self, value: object) -> tuple[str, object]:  # type: ignore[override]
        return self.name, value

    def desc(self) -> _FakeSaasColumn:
        return self


class _FakeSaasQuery:
    def __init__(
        self,
        fake_saas: _FakeSaasConfigFuncs,
        conditions: list[tuple[str, object]] | None = None,
    ) -> None:
        self._fake_saas = fake_saas
        self._conditions = conditions or []

    def filter(self, *conditions: tuple[str, object]) -> _FakeSaasQuery:
        return _FakeSaasQuery(self._fake_saas, [*self._conditions, *conditions])

    def order_by(self, *_args: object) -> _FakeSaasQuery:
        return self

    def first(self) -> object:
        rows = sorted(
            self._fake_saas._by_bid.values(),
            key=lambda row: int(row["id"]),
            reverse=True,
        )
        for row in rows:
            if all(row.get(key) == value for key, value in self._conditions):
                return SimpleNamespace(**row)
        return None


def _make_fake_saas_model(fake_saas: _FakeSaasConfigFuncs) -> object:
    class FakeSaasUserConfig:
        id = _FakeSaasColumn("id")
        user_bid = _FakeSaasColumn("user_bid")
        key = _FakeSaasColumn("key")
        deleted = _FakeSaasColumn("deleted")
        created_at = _FakeSaasColumn("id")
        query = _FakeSaasQuery(fake_saas)

    return FakeSaasUserConfig


def _grant_site(app: Flask, owner: str, *, independent_payments: bool = True) -> None:
    grant_creator_manual_entitlement(
        app,
        owner,
        custom_payment_enabled=independent_payments,
        custom_domain_enabled=True,
    )
    with unit_of_work():
        dao.db.session.add(
            BillingDomainBinding(
                domain_binding_bid=f"{owner}-domain",
                creator_bid=owner,
                host=f"{owner}.example.com",
                status=BILLING_DOMAIN_BINDING_STATUS_VERIFIED,
                ssl_status=BILLING_DOMAIN_SSL_STATUS_ACTIVE,
            )
        )


@pytest.fixture
def school_checkout(
    legacy_order_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Flask]:
    """Exercise real domain bindings and credential versions with an offline store."""
    fake_saas = _FakeSaasConfigFuncs()
    monkeypatch.setattr(customization, "_saas_funcs", lambda **_kwargs: fake_saas)
    monkeypatch.setattr(
        customization, "_saas_model", lambda: _make_fake_saas_model(fake_saas)
    )
    monkeypatch.setattr(
        customization,
        "_config_owner_bid",
        lambda integration_bid: fake_saas._by_bid[integration_bid]["user_bid"],
    )
    monkeypatch.setattr(customization, "is_creator_customization_enabled", lambda: True)
    monkeypatch.setattr(
        customization, "_probe_provider_credentials", lambda *_args, **_kwargs: None
    )
    legacy_order_app.config["CREATOR_INTEGRATION_ENCRYPTION_KEY"] = (
        Fernet.generate_key().decode()
    )
    monkeypatch.setenv("BILL_ENABLED", "true")
    _reset_config_cache("BILL_ENABLED")
    monkeypatch.setattr(
        order_funs, "get_shifu_creator_bid", lambda _app, _bid: "school"
    )
    monkeypatch.setattr(order_funs, "set_shifu_context", lambda *_args, **_kwargs: None)

    def get_shifu_info(app: object, bid: str, preview_mode: object) -> SimpleNamespace:
        del app, preview_mode
        return SimpleNamespace(
            bid=bid,
            price=Decimal("99.00"),
            title="Paid course",
            description="Course checkout",
        )

    monkeypatch.setattr(
        order_funs,
        "get_shifu_info",
        get_shifu_info,
    )
    monkeypatch.setattr(
        order_funs, "apply_promo_campaigns", lambda *_args, **_kwargs: []
    )

    _grant_site(legacy_order_app, "school")
    with (
        config_overrides(
            {
                "HOST_URL": "https://learn.example.com",
                "PATH_PREFIX": "/api",
                "PAYMENT_CHANNELS_ENABLED": "alipay,wechatpay",
                "ALIPAY_APP_ID": "platform",
            }
        ),
        legacy_order_app.test_request_context(base_url="https://school.example.com"),
    ):
        yield legacy_order_app
    _reset_config_cache("BILL_ENABLED")


class _RecordingAlipay:
    """Produce distinct QR codes and capture the actual credentials at provider I/O."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []

    def create_payment(
        self, *, request: PaymentRequest, **_kwargs: object
    ) -> PaymentCreationResult:
        self.calls.append(("create", get_config("ALIPAY_APP_ID"), request.order_bid))
        url = f"https://alipay.test/{request.order_bid}"
        return PaymentCreationResult(
            request.order_bid, {"qr_code": url}, extra={"qr_url": url}
        )

    def cancel_payment(
        self, *, provider_reference: str, **_kwargs: object
    ) -> PaymentCancellationResult:
        self.calls.append(("cancel", get_config("ALIPAY_APP_ID"), provider_reference))
        return PaymentCancellationResult(provider_reference, {}, "cancelled")

    def sync_reference(
        self, *, provider_reference: str, **_kwargs: object
    ) -> PaymentNotificationResult:
        self.calls.append(("sync", get_config("ALIPAY_APP_ID"), provider_reference))
        return PaymentNotificationResult(provider_reference, "WAIT_BUYER_PAY", {})


@pytest.fixture
def shared_checkout(
    school_checkout: Flask, monkeypatch: pytest.MonkeyPatch
) -> tuple[_RecordingAlipay, str]:
    """Share one paid course with sites using independent and platform settlement."""
    app = school_checkout
    monkeypatch.setattr(order_funs, "get_shifu_creator_bid", lambda *_: "teacher")
    _grant_site(app, "teacher")
    _grant_site(app, "academy", independent_payments=False)
    with unit_of_work():
        dao.db.session.add_all(
            AiCourseAuth(
                course_id="shared", user_id=site, status=1, auth_type='["view"]'
            )
            for site in ("school", "academy")
        )
    integrations = {}
    for owner in ("teacher", "school"):
        record = customization.save_creator_integration(
            app,
            owner,
            "alipay",
            {
                "public_config": {"app_id": owner},
                "secret_config": {
                    "app_private_key": f"{owner}-private",
                    "alipay_public_key": "ali-public",
                },
            },
        )
        integrations[owner] = record["integration_bid"]
        assert (
            customization.verify_creator_integration(
                app, owner, "alipay", integrations[owner]
            )["status"]
            == "verified"
        )
    provider = _RecordingAlipay()
    monkeypatch.setattr(order_funs, "get_payment_provider", lambda _name: provider)
    monkeypatch.setitem(app.config, "TRUSTED_PROXY_CIDRS", "127.0.0.1/32")
    return provider, integrations["school"]


def _pay_alipay(app: Flask, order_id: str, host: str) -> BuyRecordDTO:
    with app.test_request_context(
        "/api/order/reqiure-to-pay",
        base_url="https://learn.example.com",
        headers={"X-Forwarded-Host": f"{host}, proxy.example.com"},
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
        json={"order_id": order_id, "shifu_bid": "shared", "creator_bid": "teacher"},
    ):
        return generate_charge(
            app,
            order_id,
            "alipay_qr",
            "127.0.0.1",
            payment_channel="alipay",
            expected_user="learner",
        )


@pytest.mark.parametrize(
    ("host", "merchant"),
    [
        ("learn.example.com", "platform"),
        ("unbound.example.com", "platform"),
        ("academy.example.com", "platform"),
        ("SCHOOL.EXAMPLE.COM:443", "school"),
    ],
)
def test_checkout_uses_site_merchant_and_keeps_course_owner(
    legacy_order_app: Flask,
    shared_checkout: tuple[_RecordingAlipay, str],
    host: str,
    merchant: str,
) -> None:
    provider, school_bid = shared_checkout
    order = init_buy_record(legacy_order_app, "learner", "shared")
    _pay_alipay(legacy_order_app, order.order_id, host)

    assert [app_id for _, app_id, _ in provider.calls] == [merchant]
    stored = Order.query.filter_by(order_bid=order.order_id).one()
    assert (stored.creator_bid, stored.shifu_bid) == ("teacher", "shared")
    assert stored.payment_integration_bid == (
        school_bid if merchant == "school" else ""
    )
    assert stored.payment_creator_bid == ("school" if merchant == "school" else "")


@pytest.mark.parametrize(
    ("trusted_cidrs", "remote_addr", "base_url", "spoofed_host", "expected_merchant"),
    [
        (
            "",
            "127.0.0.1",
            "https://learn.example.com",
            "school.example.com",
            "platform",
        ),
        (
            "10.0.0.1/32",
            "198.51.100.9",
            "https://learn.example.com",
            "school.example.com",
            "platform",
        ),
        ("", "127.0.0.1", "https://school.example.com", "learn.example.com", "school"),
    ],
)
def test_untrusted_forwarded_host_cannot_override_checkout_merchant(
    legacy_order_app: Flask,
    shared_checkout: tuple[_RecordingAlipay, str],
    monkeypatch: pytest.MonkeyPatch,
    trusted_cidrs: str,
    remote_addr: str,
    base_url: str,
    spoofed_host: str,
    expected_merchant: str,
) -> None:
    provider, _ = shared_checkout
    monkeypatch.setitem(legacy_order_app.config, "TRUSTED_PROXY_CIDRS", trusted_cidrs)
    order = init_buy_record(legacy_order_app, "learner", "shared")

    with legacy_order_app.test_request_context(
        "/api/order/reqiure-to-pay",
        base_url=base_url,
        headers={"X-Forwarded-Host": spoofed_host},
        environ_base={"REMOTE_ADDR": remote_addr},
        json={"order_id": order.order_id, "shifu_bid": "shared"},
    ):
        generate_charge(
            legacy_order_app,
            order.order_id,
            "alipay_qr",
            remote_addr,
            payment_channel="alipay",
            expected_user="learner",
        )

    assert [app_id for _, app_id, _ in provider.calls] == [expected_merchant]


def test_interrupted_repricing_order_recovers_on_charge_retry(
    legacy_order_app: Flask,
    shared_checkout: tuple[_RecordingAlipay, str],
) -> None:
    app = legacy_order_app
    provider, school_bid = shared_checkout
    order = init_buy_record(app, "learner", "shared")
    _pay_alipay(app, order.order_id, "school.example.com")
    first_attempt = AlipayOrder.query.filter_by(order_bid=order.order_id).one()

    # Simulate a worker crash after claiming ORDER_STATUS_REPRICING.
    with unit_of_work():
        stored = Order.query.filter_by(order_bid=order.order_id).one()
        stored.status = ORDER_STATUS_REPRICING

    _pay_alipay(app, order.order_id, "learn.example.com")

    assert provider.calls == [
        ("create", "school", first_attempt.provider_attempt_id),
        ("cancel", "school", first_attempt.provider_attempt_id),
        ("create", "platform", provider.calls[-1][2]),
    ]
    refreshed_first = AlipayOrder.query.filter_by(id=first_attempt.id).one()
    assert refreshed_first.status == 3
    stored = Order.query.filter_by(order_bid=order.order_id).one()
    assert stored.status == ORDER_STATUS_TO_BE_PAID
    assert stored.payment_creator_bid == ""
    assert stored.payment_integration_bid == ""
    assert school_bid != ""


def test_platform_checkout_cannot_inherit_course_plugin_credentials(
    legacy_order_app: Flask,
    shared_checkout: tuple[_RecordingAlipay, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = legacy_order_app
    provider, _ = shared_checkout
    order = init_buy_record(app, "learner", "shared")
    manager = plugin_manager.PluginManager(app)
    manager.is_enabled = True

    def course_config(
        value: object, key: str, *_args: object, **_kwargs: object
    ) -> object:
        if key == "ALIPAY_APP_ID" and shifu_context.get_shifu_creator_bid():
            return "course-owner"
        return value

    manager.register_extension("get_config", course_config)
    monkeypatch.setattr(plugin_manager, "get_plugin_manager", lambda: manager)
    monkeypatch.setattr(
        order_funs, "set_shifu_context", shifu_context.set_shifu_context
    )
    try:
        _pay_alipay(app, order.order_id, "learn.example.com")
        assert provider.calls[0][:2] == ("create", "platform")
        assert shifu_context.get_shifu_creator_bid() == "teacher"
    finally:
        shifu_context.clear_shifu_context()


def test_unhinted_charge_uses_the_domains_only_channel(
    legacy_order_app: Flask, shared_checkout: tuple[_RecordingAlipay, str]
) -> None:
    provider, _ = shared_checkout
    order = init_buy_record(legacy_order_app, "learner", "shared")
    with config_overrides({"PAYMENT_CHANNELS_ENABLED": "stripe"}):
        charge = generate_charge(legacy_order_app, order.order_id, "", "127.0.0.1")
    assert charge.payment_channel == "alipay"
    assert provider.calls[0][:2] == ("create", "school")


@pytest.mark.parametrize("mode", ["payment_intent", "checkout_session"])
def test_domain_stripe_works_without_platform_stripe(
    school_checkout: Flask, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    app = school_checkout
    saved = customization.save_creator_integration(
        app,
        "school",
        "stripe",
        {
            "public_config": {"publishable_key": "pk_test_school"},
            "secret_config": {
                "secret_key": "sk_test_school",
                "webhook_secret": "whsec_test",
            },
        },
    )
    customization.verify_creator_integration(
        app, "school", "stripe", saved["integration_bid"]
    )
    calls = []

    def create_payment(*, request: PaymentRequest, app: Flask) -> PaymentCreationResult:
        assert app is school_checkout
        calls.append((request.channel, get_config("STRIPE_SECRET_KEY")))
        if mode == "checkout_session":
            path = "https://school.example.com/payment/stripe/result"
            assert request.extra["success_url"] == f"{path}?order_id={order_id}"
            assert (
                request.extra["cancel_url"] == f"{path}?canceled=1&order_id={order_id}"
            )
            return PaymentCreationResult(
                "cs_school",
                {"url": "https://checkout.test/session"},
                checkout_session_id="cs_school",
            )
        return PaymentCreationResult(
            "pi_school", {"client_secret": "local"}, client_secret="local"
        )

    monkeypatch.setattr(
        order_funs,
        "get_payment_provider",
        lambda _: SimpleNamespace(create_payment=create_payment),
    )
    order_id = init_buy_record(app, "learner", "course").order_id
    charge = generate_charge(app, order_id, f"stripe:{mode}", "127.0.0.1")
    assert charge.payment_channel == "stripe"
    assert calls == [(mode, "sk_test_school")]
    assert (
        Order.query.filter_by(order_bid=order_id).one().payment_creator_bid == "school"
    )


@pytest.mark.usefixtures("shared_checkout")
def test_platform_stripe_session_follows_the_verified_checkout_site(
    legacy_order_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = legacy_order_app
    order_id = init_buy_record(app, "learner", "shared").order_id
    returns = []
    cancelled = []

    def create_payment(
        *, request: PaymentRequest, **_kwargs: object
    ) -> PaymentCreationResult:
        success, cancel = request.extra["success_url"], request.extra["cancel_url"]
        returns.append((success, cancel))
        session_id = f"cs_{len(returns)}"
        url = f"https://checkout.test/{session_id}"
        return PaymentCreationResult(
            session_id,
            {"url": url, "success_url": success, "cancel_url": cancel},
            checkout_session_id=session_id,
            extra={"url": url},
        )

    def cancel_payment(
        *, provider_reference: str, **_kwargs: object
    ) -> PaymentCancellationResult:
        cancelled.append(provider_reference)
        return PaymentCancellationResult(provider_reference, {}, "cancelled")

    provider = SimpleNamespace(
        create_payment=create_payment, cancel_payment=cancel_payment
    )
    monkeypatch.setattr(order_funs, "get_payment_provider", lambda _: provider)
    with config_overrides({"PAYMENT_CHANNELS_ENABLED": "stripe"}):
        for host in ("academy", "academy", "unbound", "learn"):
            with app.test_request_context(
                base_url=f"https://{host}.example.com",
                headers={"Origin": "https://other.example.com"},
            ):
                generate_charge(app, order_id, "stripe:checkout_session", "127.0.0.1")

    assert returns == [
        (
            f"https://{host}.example.com/payment/stripe/result?order_id={order_id}",
            f"https://{host}.example.com/payment/stripe/result?canceled=1&order_id={order_id}",
        )
        for host in ("academy", "learn")
    ]
    assert cancelled == ["cs_1"]


def test_domain_must_have_access_to_the_order_course_before_payment(
    legacy_order_app: Flask, shared_checkout: tuple[_RecordingAlipay, str]
) -> None:
    provider, _ = shared_checkout
    with legacy_order_app.test_request_context(base_url="https://learn.example.com"):
        order = init_buy_record(legacy_order_app, "learner", "private")
    with pytest.raises(AppError) as exc:
        _pay_alipay(legacy_order_app, order.order_id, "school.example.com")

    assert exc.value.code == ERROR_CODE["server.shifu.shifuNotFound"]
    assert provider.calls == []
    assert (
        Order.query.filter_by(order_bid=order.order_id).one().status
        == ORDER_STATUS_INIT
    )


@pytest.mark.parametrize(
    ("first_host", "second_host", "old_merchant", "new_merchant"),
    [
        ("school.example.com", "learn.example.com", "school", "platform"),
        ("learn.example.com", "school.example.com", "platform", "school"),
        ("teacher.example.com", "school.example.com", "teacher", "school"),
    ],
)
def test_cross_domain_retry_closes_old_qr_under_its_own_merchant(
    legacy_order_app: Flask,
    shared_checkout: tuple[_RecordingAlipay, str],
    first_host: str,
    second_host: str,
    old_merchant: str,
    new_merchant: str,
) -> None:
    app = legacy_order_app
    provider, school_bid = shared_checkout
    order_id = init_buy_record(app, "learner", "shared").order_id
    first = _pay_alipay(app, order_id, first_host)
    assert _pay_alipay(app, order_id, first_host).qr_url == first.qr_url
    replacement = _pay_alipay(app, order_id, second_host)
    assert replacement.qr_url != first.qr_url

    old, new = (
        AlipayOrder.query.filter_by(order_bid=order_id).order_by(AlipayOrder.id).all()
    )
    assert (old.status, new.status) == (3, 0)
    assert provider.calls == [
        ("create", old_merchant, old.provider_attempt_id),
        ("cancel", old_merchant, old.provider_attempt_id),
        ("create", new_merchant, new.provider_attempt_id),
    ]
    stored = Order.query.filter_by(order_bid=order_id).one()
    assert stored.creator_bid == "teacher"
    assert stored.payment_integration_bid == (
        school_bid if new_merchant == "school" else ""
    )


@pytest.mark.parametrize("original_merchant", ["school", "teacher"])
def test_sync_uses_original_merchant_after_domain_and_integration_change(
    legacy_order_app: Flask,
    shared_checkout: tuple[_RecordingAlipay, str],
    original_merchant: str,
) -> None:
    app = legacy_order_app
    provider, _ = shared_checkout
    order_id = init_buy_record(app, "learner", "shared").order_id
    _pay_alipay(app, order_id, f"{original_merchant}.example.com")
    if original_merchant == "teacher":
        # Before the migration, the course owner always owned the integration.
        with unit_of_work():
            Order.query.filter_by(order_bid=order_id).one().payment_creator_bid = ""
    customization.disable_creator_integration(app, original_merchant, "alipay")
    with app.test_request_context(base_url="https://learn.example.com"):
        order_funs.sync_native_payment_order(app, order_id, expected_user="learner")

    attempt = AlipayOrder.query.filter_by(order_bid=order_id).one()
    assert provider.calls[-1] == (
        "sync",
        original_merchant,
        attempt.provider_attempt_id,
    )


@pytest.mark.usefixtures("school_checkout")
def test_creator_payment_config_smoke_supports_alipay_and_wechatpay_checkout(
    legacy_order_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider_requests: list[dict[str, Any]] = []

    class FakeNativeProvider:
        def __init__(self, provider_name: str) -> None:
            self.provider_name = provider_name

        def create_payment(self, *, request: object, app: object) -> object:
            del app
            if self.provider_name == "alipay":
                assert request.channel == "alipay_qr"
                provider_requests.append(
                    {
                        "provider": self.provider_name,
                        "channel": request.channel,
                        "app_id": get_config("ALIPAY_APP_ID"),
                        "private_key": get_config("ALIPAY_APP_PRIVATE_KEY"),
                        "webhook_url": get_config("ALIPAY_WEBHOOK_URL"),
                    }
                )
                return PaymentCreationResult(
                    provider_reference="ali_native_attempt_1",
                    raw_response={"qr_code": "https://alipay.test/qr"},
                    extra={"credential": {"alipay_qr": "https://alipay.test/qr"}},
                )

            assert self.provider_name == "wechatpay"
            assert request.channel == "wx_pub_qr"
            provider_requests.append(
                {
                    "provider": self.provider_name,
                    "channel": request.channel,
                    "app_id": get_config("WECHATPAY_APP_ID"),
                    "mch_id": get_config("WECHATPAY_MCH_ID"),
                    "private_key": get_config("WECHATPAY_PRIVATE_KEY"),
                    "webhook_url": get_config("WECHATPAY_WEBHOOK_URL"),
                }
            )
            return PaymentCreationResult(
                provider_reference="wx_native_attempt_1",
                raw_response={"code_url": "weixin://wxpay/test"},
                extra={"credential": {"wx_pub_qr": "weixin://wxpay/test"}},
            )

    monkeypatch.setattr(order_funs, "get_payment_provider", FakeNativeProvider)
    with legacy_order_app.app_context():
        alipay = customization.save_creator_integration(
            legacy_order_app,
            "school",
            "alipay",
            {
                "public_config": {"app_id": "ali-app-id"},
                "secret_config": {
                    "app_private_key": "ali-private-key",
                    "alipay_public_key": "ali-public-key",
                },
            },
        )
        assert (
            customization.verify_creator_integration(
                legacy_order_app,
                "school",
                "alipay",
                alipay["integration_bid"],
            )["status"]
            == "verified"
        )
        wechatpay = customization.save_creator_integration(
            legacy_order_app,
            "school",
            "wechatpay",
            {
                "public_config": {
                    "app_id": "wx-app-id",
                    "mch_id": "wx-mch-id",
                    "merchant_serial_no": "wx-serial-no",
                },
                "secret_config": {
                    "api_v3_key": "wx-api-v3-key",
                    "private_key": "wx-private-key",
                    "platform_cert": "wx-platform-cert",
                },
            },
        )
        assert (
            customization.verify_creator_integration(
                legacy_order_app,
                "school",
                "wechatpay",
                wechatpay["integration_bid"],
            )["status"]
            == "verified"
        )

    alipay_order = init_buy_record(
        legacy_order_app,
        "learner-alipay-1",
        "course-alipay-1",
    )
    alipay_charge = generate_charge(
        legacy_order_app,
        alipay_order.order_id,
        "alipay_qr",
        "127.0.0.1",
        payment_channel="alipay",
    )
    wechat_order = init_buy_record(
        legacy_order_app,
        "learner-wechat-1",
        "course-wechat-1",
    )
    wechat_charge = generate_charge(
        legacy_order_app,
        wechat_order.order_id,
        "wx_pub_qr",
        "127.0.0.1",
        payment_channel="wechatpay",
    )

    assert alipay_charge.payment_channel == "alipay"
    assert alipay_charge.channel == "alipay_qr"
    assert alipay_charge.qr_url == "https://alipay.test/qr"
    assert alipay_charge.payment_payload["credential"]["alipay_qr"] == (
        "https://alipay.test/qr"
    )
    assert wechat_charge.payment_channel == "wechatpay"
    assert wechat_charge.channel == "wx_pub_qr"
    assert wechat_charge.qr_url == "weixin://wxpay/test"
    assert wechat_charge.payment_payload["credential"]["wx_pub_qr"] == (
        "weixin://wxpay/test"
    )
    assert provider_requests == [
        {
            "provider": "alipay",
            "channel": "alipay_qr",
            "app_id": "ali-app-id",
            "private_key": "ali-private-key",
            "webhook_url": alipay["callback_url"],
        },
        {
            "provider": "wechatpay",
            "channel": "wx_pub_qr",
            "app_id": "wx-app-id",
            "mch_id": "wx-mch-id",
            "private_key": "wx-private-key",
            "webhook_url": wechatpay["callback_url"],
        },
    ]

    with legacy_order_app.app_context():
        orders = Order.query.order_by(Order.id.asc()).all()
        assert [order.payment_channel for order in orders] == ["alipay", "wechatpay"]
        assert [order.payment_integration_bid for order in orders] == [
            alipay["integration_bid"],
            wechatpay["integration_bid"],
        ]


def test_legacy_stripe_checkout_urls_are_derived_from_host_url(
    legacy_order_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HOST_URL", "https://learn.example.com")
    monkeypatch.setenv("PATH_PREFIX", "/api")
    monkeypatch.setenv(
        "ALIPAY_WEBHOOK_URL", "https://learn.example.com/api/callback/alipay-notify"
    )
    monkeypatch.setenv(
        "WECHATPAY_WEBHOOK_URL",
        "https://learn.example.com/api/callback/wechatpay-notify",
    )
    _reset_config_cache(
        "HOST_URL",
        "PATH_PREFIX",
        "ALIPAY_WEBHOOK_URL",
        "WECHATPAY_WEBHOOK_URL",
    )

    stripe_requests: list[dict] = []

    class FakeStripeProvider:
        def create_payment(self, *, request: object, app: object) -> object:
            _ = app
            stripe_requests.append(
                {
                    "order_bid": request.order_bid,
                    "channel": request.channel,
                    "extra": request.extra,
                }
            )
            return PaymentCreationResult(
                provider_reference="cs_legacy_test",
                raw_response={
                    "id": "cs_legacy_test",
                    "url": "https://stripe.test/checkout",
                },
                checkout_session_id="cs_legacy_test",
                extra={
                    "url": "https://stripe.test/checkout",
                    "payment_intent_id": "pi_legacy_test",
                    "latest_charge_id": "ch_legacy_test",
                    "payment_intent_object": {"id": "pi_legacy_test"},
                },
            )

    monkeypatch.setattr(
        order_funs,
        "get_payment_provider",
        lambda _provider_name: FakeStripeProvider(),
    )

    with legacy_order_app.app_context():
        order = Order(
            order_bid="order-stripe-url-1",
            user_bid="legacy-user-1",
            shifu_bid="legacy-course-1",
            payable_price=Decimal("99.00"),
            paid_price=Decimal("99.00"),
            status=ORDER_STATUS_TO_BE_PAID,
        )
        dao.db.session.add(order)
        dao.db.session.commit()

        result = order_funs._generate_stripe_charge(
            app=legacy_order_app,
            buy_record=order,
            course=SimpleNamespace(
                bid="legacy-course-1",
                title="Legacy course",
                description="Legacy checkout flow",
            ),
            channel="checkout_session",
            client_ip="127.0.0.1",
            amount=9900,
            subject="Legacy course",
            body="Legacy checkout flow",
            order_no="stripe-attempt-1",
        )

        raw_order = StripeOrder.query.filter_by(
            order_bid="order-stripe-url-1",
            biz_domain="order",
        ).one()

    assert result.payment_channel == "stripe"
    assert result.payment_payload["checkout_session_id"] == "cs_legacy_test"
    assert stripe_requests[0]["extra"]["success_url"] == (
        "https://learn.example.com/payment/stripe/result?order_id=order-stripe-url-1"
    )
    assert stripe_requests[0]["extra"]["cancel_url"] == (
        "https://learn.example.com/payment/stripe/result"
        "?canceled=1&order_id=order-stripe-url-1"
    )
    assert raw_order.checkout_session_id == "cs_legacy_test"


@pytest.mark.usefixtures("school_checkout")
def test_custom_wechatpay_only_blocks_unmatched_jsapi_and_unconfigured_alipay(
    legacy_order_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with legacy_order_app.app_context():
        wechatpay = customization.save_creator_integration(
            legacy_order_app,
            "school",
            "wechatpay",
            {
                "public_config": {
                    "app_id": "wx-creator-app",
                    "mch_id": "mch-test",
                    "merchant_serial_no": "SERIAL_TEST",
                    "public_key_id": "PUB_KEY_ID_0001",
                },
                "secret_config": {
                    "api_v3_key": "v3-key-test-padding-32-bytes-pad",
                    "private_key": "wx-private-key",
                    "public_key": "wx-public-key",
                },
            },
        )
        assert (
            customization.verify_creator_integration(
                legacy_order_app,
                "school",
                "wechatpay",
                wechatpay["integration_bid"],
            )["status"]
            == "verified"
        )

    provider_calls: list[dict[str, object]] = []

    class FakeWechatPayProvider:
        def create_payment(self, *, request: object, app: object) -> object:
            _ = app
            provider_calls.append(
                {
                    "channel": request.channel,
                    "open_id": request.extra.get("open_id"),
                }
            )
            return PaymentCreationResult(
                provider_reference=f"wx-{request.order_bid}",
                raw_response={"code_url": "weixin://wxpay/bizpayurl?pr=test"},
                extra={
                    "qr_url": "weixin://wxpay/bizpayurl?pr=test",
                    "credential": {"wx_pub_qr": "weixin://wxpay/bizpayurl?pr=test"},
                },
            )

    monkeypatch.setattr(
        order_funs,
        "get_payment_provider",
        lambda _provider_name: FakeWechatPayProvider(),
    )
    monkeypatch.setattr(
        order_funs,
        "load_user_aggregate",
        lambda _user_bid: SimpleNamespace(
            wechat_open_id_for_app=lambda app_id, *, strict=False: (
                f"openid-for-{app_id}" if strict and app_id else "platform-openid"
            )
        ),
    )

    # 1. Alipay is not configured for this creator -> blocked, never falls back.
    order_alipay = init_buy_record(legacy_order_app, "legacy-user-1", "legacy-course-1")
    with pytest.raises(AppError) as exc_alipay:
        generate_charge(
            legacy_order_app,
            order_alipay.order_id,
            "alipay_qr",
            "127.0.0.1",
            payment_channel="alipay",
        )
    assert exc_alipay.value.code == ERROR_CODE["server.pay.payChannelNotSupport"]

    # 2. JSAPI (wx_pub) without matching custom WeChat OAuth -> blocked, never uses platform openid.
    with pytest.raises(AppError) as exc_jsapi:
        generate_charge(
            legacy_order_app,
            order_alipay.order_id,
            "wx_pub",
            "127.0.0.1",
            payment_channel="wechatpay",
        )
    assert exc_jsapi.value.code == ERROR_CODE["server.pay.payChannelNotSupport"]
    assert provider_calls == []

    # 3. Native QR (wx_pub_qr) works through creator's own WeChat Pay account.
    native_charge = generate_charge(
        legacy_order_app,
        order_alipay.order_id,
        "wx_pub_qr",
        "127.0.0.1",
        payment_channel="wechatpay",
    )
    assert native_charge.payment_channel == "wechatpay"
    assert native_charge.channel == "wx_pub_qr"
    assert native_charge.qr_url == "weixin://wxpay/bizpayurl?pr=test"
    assert provider_calls == [{"channel": "wx_pub_qr", "open_id": None}]

    # 3b. Requesting ineligible wx_pub on an existing pending Native QR order
    # must fail before closing the active Native QR attempt.
    cancel_calls: list[str] = []
    original_cancel = order_funs.cancel_pending_payment_for_repricing

    def _spy_cancel(
        app: Flask, record_id: str, expected_user: str | None = None
    ) -> object:
        cancel_calls.append(record_id)
        return original_cancel(app, record_id, expected_user=expected_user)

    monkeypatch.setattr(order_funs, "cancel_pending_payment_for_repricing", _spy_cancel)
    with pytest.raises(AppError) as exc_switch_jsapi:
        generate_charge(
            legacy_order_app,
            order_alipay.order_id,
            "wx_pub",
            "127.0.0.1",
            payment_channel="wechatpay",
        )
    assert exc_switch_jsapi.value.code == ERROR_CODE["server.pay.payChannelNotSupport"]
    assert cancel_calls == []
    resumed_native = generate_charge(
        legacy_order_app,
        order_alipay.order_id,
        "wx_pub_qr",
        "127.0.0.1",
        payment_channel="wechatpay",
    )
    assert resumed_native.qr_url == "weixin://wxpay/bizpayurl?pr=test"
    assert len(provider_calls) == 1

    # 4. Mismatched custom WeChat OAuth app_id still blocks JSAPI.
    monkeypatch.setattr(
        order_funs,
        "_resolve_charge_wechat_app_id",
        lambda _app, _creator_bid: "wx-different-app",
    )
    order_mismatch = init_buy_record(
        legacy_order_app, "legacy-user-2", "legacy-course-1"
    )
    with pytest.raises(AppError) as exc_mismatch:
        generate_charge(
            legacy_order_app,
            order_mismatch.order_id,
            "wx_pub",
            "127.0.0.1",
            payment_channel="wechatpay",
        )
    assert exc_mismatch.value.code == ERROR_CODE["server.pay.payChannelNotSupport"]

    # 5. Matching custom WeChat OAuth app_id allows JSAPI with creator-scoped openid.
    monkeypatch.setattr(
        order_funs,
        "_resolve_charge_wechat_app_id",
        lambda _app, _creator_bid: "wx-creator-app",
    )
    jsapi_charge = generate_charge(
        legacy_order_app,
        order_mismatch.order_id,
        "wx_pub",
        "127.0.0.1",
        payment_channel="wechatpay",
    )
    assert jsapi_charge.channel == "wx_pub"
    assert provider_calls[-1] == {
        "channel": "wx_pub",
        "open_id": "openid-for-wx-creator-app",
    }

    # 6. Switching a live pending attempt to JSAPI without a target-app OpenID
    # must fail before cancelling the existing attempt.
    order_missing_openid = init_buy_record(
        legacy_order_app, "legacy-user-3", "legacy-course-1"
    )
    native_before = generate_charge(
        legacy_order_app,
        order_missing_openid.order_id,
        "wx_pub_qr",
        "127.0.0.1",
        payment_channel="wechatpay",
    )
    assert native_before.channel == "wx_pub_qr"
    seen_strict: list[tuple[str, bool]] = []

    def _missing_open_id(app_id: str, *, strict: bool = False) -> str:
        seen_strict.append((app_id, strict))
        return ""

    monkeypatch.setattr(
        order_funs,
        "load_user_aggregate",
        lambda _user_bid: SimpleNamespace(wechat_open_id_for_app=_missing_open_id),
    )
    cancel_calls.clear()
    with pytest.raises(AppError) as exc_missing_openid:
        generate_charge(
            legacy_order_app,
            order_missing_openid.order_id,
            "wx_pub",
            "127.0.0.1",
            payment_channel="wechatpay",
        )
    assert (
        exc_missing_openid.value.code == ERROR_CODE["server.pay.wechatOpenIdRequired"]
    )
    assert seen_strict == [("wx-creator-app", True)]
    assert cancel_calls == []
    with legacy_order_app.app_context():
        assert (
            Order.query.filter_by(order_bid=order_missing_openid.order_id).one().status
            == ORDER_STATUS_TO_BE_PAID
        )
