"""Exercise customization drafts and credential validation without SaaS storage."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import stripe
from cryptography import x509
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from flask import Flask
from flaskr.service.billing import customization
from flaskr.service.common import contact_identifiers
from flaskr.service.common.models import AppError


@pytest.fixture(scope="module")
def credential_material() -> tuple[str, str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    public = (
        key.public_key()
        .public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        .decode()
    )
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "customization.test")])
    start = datetime(2025, 1, 1, tzinfo=UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(start)
        .not_valid_after(start + timedelta(days=3650))
        .sign(key, hashes.SHA256())
    )
    return (
        private,
        public,
        certificate.public_bytes(serialization.Encoding.PEM).decode(),
    )


@pytest.mark.parametrize("provider", ["alipay", "wechatpay", "wechat_oauth"])
@pytest.mark.parametrize("bare_base64", [False, True])
def test_provider_credentials_accept_valid_pem_and_bare_base64(
    provider: str, bare_base64: bool, credential_material: tuple[str, str, str]
) -> None:
    private, public, certificate = credential_material
    if bare_base64:
        private, public, certificate = (
            "".join(value.splitlines()[1:-1]) for value in credential_material
        )
    secret = {
        "private_key": private,
        "webhook_public_key": public,
        "app_private_key": private,
        "alipay_public_key": public,
        "platform_cert": certificate,
        "api_v3_key": "a" * 32,
    }
    customization._probe_provider_credentials(Flask(__name__), provider, {}, secret)


def test_retired_pingxx_is_not_an_integration_provider() -> None:
    assert "pingxx" not in customization.INTEGRATION_PROVIDERS


@pytest.mark.parametrize("provider", ["alipay", "wechatpay"])
def test_invalid_private_keys_fail_before_activation(provider: str) -> None:
    with pytest.raises(ValueError, match="Private key is not a valid PEM key"):
        customization._probe_provider_credentials(
            Flask(__name__),
            provider,
            {},
            {"api_v3_key": "a" * 32, "private_key": "eA==", "app_private_key": "eA=="},
        )


@pytest.mark.parametrize(
    ("parser_name", "expected"),
    [
        ("_parse_pem_public_key", "Public key is not a valid PEM key"),
        ("_parse_x509_certificate", "Certificate is not a valid PEM certificate"),
    ],
)
def test_invalid_public_credential_material_is_rejected(
    parser_name: str, expected: str
) -> None:
    with pytest.raises(ValueError, match=expected):
        getattr(customization, parser_name)("eA==")


@pytest.mark.parametrize(
    ("value", "error"),
    [("", "Private Key is required"), ("not base64!", "not valid PEM or base64")],
)
def test_invalid_pem_encoding_reports_a_configuration_error(
    value: str, error: str
) -> None:
    with pytest.raises(ValueError, match=error):
        customization._normalize_pem(value, "PRIVATE KEY")


@pytest.mark.parametrize("key", ["a" * 31, "a" * 33, "中" * 32])
def test_wechat_api_key_length_is_measured_in_bytes(key: str) -> None:
    with pytest.raises(ValueError, match="must be 32 bytes"):
        customization._probe_provider_credentials(
            Flask(__name__), "wechatpay", {}, {"api_v3_key": key}
        )


def test_unknown_provider_cannot_be_verified() -> None:
    with pytest.raises(ValueError, match="Unsupported integration provider"):
        customization._probe_provider_credentials(Flask(__name__), "unknown", {}, {})


@pytest.mark.parametrize("api_version", ["", "2025-01-27.acacia"])
def test_stripe_probe_scopes_credentials_to_the_account_request(
    api_version: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    retrieve = Mock(return_value={"id": "account-test"})
    monkeypatch.setattr(stripe.Account, "retrieve", retrieve)
    customization._probe_provider_credentials(
        Flask(__name__),
        "stripe",
        {"publishable_key": "pk_test_custom", "api_version": api_version},
        {"secret_key": "sk_test_custom", "webhook_secret": "whsec_custom"},
    )
    expected = {"api_key": "sk_test_custom"}
    if api_version:
        expected["stripe_version"] = api_version
    retrieve.assert_called_once_with(**expected)


def test_stripe_probe_wraps_provider_error_without_exposing_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failure = RuntimeError("authentication failed")
    monkeypatch.setattr(stripe.Account, "retrieve", Mock(side_effect=failure))
    with pytest.raises(
        ValueError, match="Stripe credentials could not be verified"
    ) as raised:
        customization._probe_stripe_credentials(
            Flask(__name__),
            {"publishable_key": "pk_live_custom"},
            {"secret_key": "sk_live_custom", "webhook_secret": "whsec_custom"},
        )
    assert raised.value.__cause__ is failure
    assert "sk_live_custom" not in str(raised.value)


def test_callback_tokens_are_bound_to_the_integration_and_server_key() -> None:
    app = Flask(__name__)
    app.config["CREATOR_INTEGRATION_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    token = customization._build_callback_token(app, "integration-test")
    assert customization._verify_callback_token(app, token) == "integration-test"
    for invalid in [
        "",
        ".signature",
        "integration-test",
        token.replace("integration-test", "another-integration"),
        token + "x",
    ]:
        with pytest.raises(AppError):
            customization._verify_callback_token(app, invalid)
    app.config["CREATOR_INTEGRATION_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    with pytest.raises(AppError):
        customization._verify_callback_token(app, token)


@pytest.fixture
def draft_storage(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    funcs = SimpleNamespace(
        SaasUserConfigCreateDTO=SimpleNamespace,
        create_or_update_saas_user_config=Mock(),
        get_sass_config=Mock(return_value="{}"),
        soft_delete_saas_user_config=Mock(),
    )
    monkeypatch.setattr(customization, "_saas_funcs", lambda **_kwargs: funcs)
    return funcs


def test_admin_draft_round_trip_normalizes_supported_fields_and_encrypts_storage(
    draft_storage: SimpleNamespace,
) -> None:
    app = Flask(__name__)
    payload = {
        "branding_enabled": "yes",
        "custom_domain_enabled": True,
        "custom_wechat_enabled": "off",
        "custom_payment_enabled": "1",
        "config_status": " IN_PROGRESS ",
        "note": "x" * 600,
        "branding": {
            "logo_wide_url": "/storage/logo.png",
            "logo_square_url": "/api/storage/square.webp",
            "favicon_url": "/storage/favicon.ico",
            "home_url": "https://course.example.test",
        },
        "domain": {"host": " course.example.test "},
        "integrations": {
            "stripe": {
                "public_config": {
                    "publishable_key": " pk_test_customer ",
                    "currency": "usd",
                },
                "secret_config": {
                    "secret_key": " sk_test_customer ",
                    "webhook_secret": "whsec_customer",
                },
            }
        },
    }
    saved = customization.save_admin_creator_customization_draft(
        app,
        creator_bid=" creator-test ",
        creator_mobile=" admin@example.test ",
        payload=payload,
    )
    dto = draft_storage.create_or_update_saas_user_config.call_args.args[1]
    assert dto.user_bid == "creator-test"
    assert dto.key == "CUSTOMIZATION.ADMIN_DRAFT.CREATOR"
    assert dto.is_encrypted == 1
    assert saved["creator_mobile"] == "admin@example.test"
    assert saved["branding_enabled"] is True
    assert saved["custom_payment_enabled"] is True
    assert saved["custom_wechat_enabled"] is False
    assert saved["config_status"] == "in_progress"
    assert saved["note"] == "x" * 500
    assert saved["domain"] == {"host": "course.example.test"}
    assert (
        saved["integrations"]["stripe"]["secret_config"]["secret_key"]
        == "sk_test_customer"
    )
    assert saved["integrations"]["wechatpay"] == {
        "public_config": {},
        "secret_config": {},
    }
    draft_storage.get_sass_config.return_value = dto.value
    assert (
        customization.build_admin_creator_customization_draft(
            app, creator_bid="creator-test"
        )
        == saved
    )
    assert json.loads(dto.value) == saved
    customization.clear_admin_creator_customization_draft(
        app, creator_bid="creator-test"
    )
    draft_storage.soft_delete_saas_user_config.assert_called_once_with(
        app, user_bid="creator-test", key="CUSTOMIZATION.ADMIN_DRAFT.CREATOR"
    )


def test_contact_drafts_use_case_normalized_opaque_storage_identity(
    draft_storage: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        contact_identifiers, "get_config", lambda _key, _default="": "google,email"
    )
    app = Flask(__name__)
    for contact in [" Teacher@Example.Test ", "teacher@example.test"]:
        customization.save_admin_creator_customization_draft(
            app, creator_mobile=contact, payload={}
        )
    dtos = [
        call.args[1]
        for call in draft_storage.create_or_update_saas_user_config.call_args_list
    ]
    assert dtos[0].user_bid == dtos[1].user_bid
    assert len(dtos[0].user_bid) == 36
    assert dtos[0].key == "CUSTOMIZATION.ADMIN_DRAFT.MOBILE"
    assert "teacher" not in dtos[0].user_bid
    assert (
        customization._admin_draft_owner_bid(creator_bid=" creator-test ")
        == "billing-admin-draft:creator:creator-test"
    )
    assert "teacher" not in customization._admin_draft_owner_bid(
        creator_mobile="teacher@example.test"
    )


def test_draft_autosave_tolerates_partial_home_url_and_unknown_status(
    draft_storage: SimpleNamespace,
) -> None:
    del draft_storage
    saved = customization.save_admin_creator_customization_draft(
        Flask(__name__),
        creator_bid="creator-test",
        payload={"config_status": "unknown", "branding": {"home_url": "https://"}},
    )
    assert saved["config_status"] == "pending"
    assert saved["branding"]["home_url"] == ""


def test_optional_saas_storage_does_not_block_draft_editing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(customization, "_saas_funcs", lambda **_kwargs: None)
    app = Flask(__name__)
    result = customization.build_admin_creator_customization_draft(
        app, creator_bid="creator-test", creator_mobile="contact@example.test"
    )
    assert result["creator_mobile"] == "contact@example.test"
    assert result["config_status"] == "pending"
    saved = customization.save_admin_creator_customization_draft(
        app, creator_bid="creator-test", payload={"note": "unsaved locally"}
    )
    assert saved["note"] == "unsaved locally"
    customization.clear_admin_creator_customization_draft(app)
    customization.clear_admin_creator_customization_draft(
        app, creator_bid="creator-test"
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("public_config", []),
        ("secret_config", None),
        ("public_config", {"secret_key": "should-not-be-public"}),
        ("secret_config", {"unknown": "disallowed"}),
    ],
)
def test_draft_rejects_fields_outside_provider_allowlist(
    field: str, value: object, draft_storage: SimpleNamespace
) -> None:
    payload = {
        "integrations": {
            "stripe": {"public_config": {}, "secret_config": {}, field: value}
        }
    }
    with pytest.raises(AppError):
        customization.save_admin_creator_customization_draft(
            Flask(__name__), creator_bid="creator-test", payload=payload
        )
    draft_storage.create_or_update_saas_user_config.assert_not_called()


@pytest.mark.parametrize(
    "value",
    [
        "https://untrusted.example.test/logo.png",
        "/storage/logo.svg",
        "/storage/logo.exe",
    ],
)
def test_draft_rejects_unmanaged_logo_sources(
    value: str, draft_storage: SimpleNamespace
) -> None:
    with pytest.raises(AppError):
        customization.save_admin_creator_customization_draft(
            Flask(__name__),
            creator_bid="creator-test",
            payload={"branding": {"logo_wide_url": value}},
        )
    draft_storage.create_or_update_saas_user_config.assert_not_called()


@pytest.mark.parametrize("bare_base64", [False, True])
def test_wechatpay_public_key_mode_passes_without_platform_cert(
    bare_base64: bool, credential_material: tuple[str, str, str]
) -> None:
    private, public, _certificate = credential_material
    if bare_base64:
        private = "".join(private.splitlines()[1:-1])
        public = "".join(public.splitlines()[1:-1])
    public_config = {
        "app_id": "wx-app-test",
        "mch_id": "mch-test",
        "merchant_serial_no": "SERIAL_TEST",
        "public_key_id": "PUB_KEY_ID_0001",
    }
    secret_config = {
        "api_v3_key": "a" * 32,
        "private_key": private,
        "public_key": public,
    }
    customization._validate_required_config("wechatpay", public_config, secret_config)
    customization._probe_provider_credentials(
        Flask(__name__), "wechatpay", public_config, secret_config
    )


def test_wechatpay_rejects_incomplete_or_invalid_verification_credentials(
    credential_material: tuple[str, str, str],
) -> None:
    private, public, _certificate = credential_material
    base_public = {
        "app_id": "wx-app-test",
        "mch_id": "mch-test",
        "merchant_serial_no": "SERIAL_TEST",
    }
    base_secret = {"api_v3_key": "a" * 32, "private_key": private}

    with pytest.raises(ValueError, match="platform_cert"):
        customization._validate_required_config("wechatpay", base_public, base_secret)

    with pytest.raises(ValueError, match="public_key"):
        customization._validate_required_config(
            "wechatpay",
            {**base_public, "public_key_id": "PUB_KEY_ID_1"},
            base_secret,
        )

    with pytest.raises(ValueError, match="public_key_id"):
        customization._validate_required_config(
            "wechatpay",
            base_public,
            {**base_secret, "public_key": public},
        )

    for invalid_key_id in ("INVALID_PREFIX", "pub_key_id_0001"):
        with pytest.raises(ValueError, match="PUB_KEY_ID_"):
            customization._probe_provider_credentials(
                Flask(__name__),
                "wechatpay",
                {**base_public, "public_key_id": invalid_key_id},
                {**base_secret, "public_key": public},
            )


def test_alipay_accepts_pkcs1_and_pkcs8_and_normalizes_for_sdk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from alipay.aop.api.util.SignatureUtils import sign_with_rsa2, verify_with_rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pkcs1_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    ).decode()
    pkcs1_raw = "".join(pkcs1_pem.splitlines()[1:-1])
    pkcs8_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    pub_pem = (
        key.public_key()
        .public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode()
    )
    pub_raw = "".join(pub_pem.splitlines()[1:-1])

    for raw_private in (
        pkcs1_pem,
        pkcs1_raw,
        pkcs8_pem,
        pkcs8_pem.replace("\n", "\\n"),
    ):
        customization._probe_provider_credentials(
            Flask(__name__),
            "alipay",
            {"app_id": "alipay-app-test"},
            {"app_private_key": raw_private, "alipay_public_key": pub_raw},
        )

    monkeypatch.setattr(
        customization,
        "get_config",
        lambda key_name, default="": (
            "https://app.example.test" if key_name == "HOST_URL" else default
        ),
    )
    context = customization.ProviderCredentialContext(
        integration_bid="int-ali-1",
        creator_bid="creator-1",
        provider="alipay",
        public_config={"app_id": "alipay-app-test"},
        secret_config={"app_private_key": pkcs8_pem, "alipay_public_key": pub_pem},
        callback_token="int-ali-1.token",
    )
    overrides = customization.build_provider_config_overrides(context)
    assert (
        overrides["ALIPAY_WEBHOOK_URL"]
        == "https://app.example.test/api/order/webhooks/alipay/int-ali-1.token"
    )
    assert overrides["ALIPAY_APP_PRIVATE_KEY_PATH"] == ""
    assert overrides["ALIPAY_PUBLIC_KEY_PATH"] == ""
    sample_message = "order=test"
    normalized_private = str(overrides["ALIPAY_APP_PRIVATE_KEY"])
    normalized_public = str(overrides["ALIPAY_PUBLIC_KEY"])
    signature = sign_with_rsa2(normalized_private, sample_message, "utf-8")
    assert verify_with_rsa(normalized_public, sample_message.encode("utf-8"), signature)


def test_wechatpay_overrides_include_scoped_webhook_and_clear_platform_fallbacks(
    credential_material: tuple[str, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    private, public, _certificate = credential_material
    bare_private = "".join(private.splitlines()[1:-1])
    bare_public = "".join(public.splitlines()[1:-1])
    monkeypatch.setattr(
        customization,
        "get_config",
        lambda key_name, default="": (
            "https://app.example.test" if key_name == "HOST_URL" else default
        ),
    )
    context = customization.ProviderCredentialContext(
        integration_bid="int-wx-1",
        creator_bid="creator-1",
        provider="wechatpay",
        public_config={
            "app_id": "wx-app-test",
            "mch_id": "mch-test",
            "merchant_serial_no": "SERIAL_TEST",
            "public_key_id": "PUB_KEY_ID_0001",
        },
        secret_config={
            "api_v3_key": "a" * 32,
            "private_key": bare_private,
            "public_key": bare_public,
        },
        callback_token="int-wx-1.token",
    )
    overrides = customization.build_provider_config_overrides(context)
    assert (
        overrides["WECHATPAY_WEBHOOK_URL"]
        == "https://app.example.test/api/order/webhooks/wechatpay/int-wx-1.token"
    )
    assert overrides["WECHATPAY_PLATFORM_CERT"] == ""
    assert overrides["WECHATPAY_PLATFORM_CERT_PATH"] == ""
    assert overrides["WECHATPAY_PRIVATE_KEY_PATH"] == ""
    assert overrides["WECHATPAY_PUBLIC_KEY_PATH"] == ""
    assert overrides["WECHATPAY_PUBLIC_KEY_ID"] == "PUB_KEY_ID_0001"
    assert str(overrides["WECHATPAY_PRIVATE_KEY"]).startswith(
        "-----BEGIN PRIVATE KEY-----"
    )
    assert str(overrides["WECHATPAY_PUBLIC_KEY"]).startswith(
        "-----BEGIN PUBLIC KEY-----"
    )


def test_wechatpay_rejects_non_rsa_keys_and_certificates(
    credential_material: tuple[str, str, str],
) -> None:
    from cryptography.hazmat.primitives.asymmetric import ec

    rsa_private, _rsa_public, rsa_cert = credential_material
    ec_key = ec.generate_private_key(ec.SECP256R1())
    ec_private = ec_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    ec_public = (
        ec_key.public_key()
        .public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode()
    )
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ec.example.test")])
    start = datetime(2025, 1, 1, tzinfo=UTC)
    ec_cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(ec_key.public_key())
        .serial_number(2)
        .not_valid_before(start)
        .not_valid_after(start + timedelta(days=365))
        .sign(ec_key, hashes.SHA256())
        .public_bytes(serialization.Encoding.PEM)
        .decode()
    )

    with pytest.raises(ValueError, match="RSA private key"):
        customization._probe_provider_credentials(
            Flask(__name__),
            "wechatpay",
            {},
            {
                "api_v3_key": "a" * 32,
                "private_key": ec_private,
                "platform_cert": rsa_cert,
            },
        )

    with pytest.raises(ValueError, match="RSA public key"):
        customization._probe_provider_credentials(
            Flask(__name__),
            "wechatpay",
            {"public_key_id": "PUB_KEY_ID_0001"},
            {
                "api_v3_key": "a" * 32,
                "private_key": rsa_private,
                "public_key": ec_public,
            },
        )

    with pytest.raises(ValueError, match="RSA public key"):
        customization._probe_provider_credentials(
            Flask(__name__),
            "wechatpay",
            {},
            {
                "api_v3_key": "a" * 32,
                "private_key": rsa_private,
                "platform_cert": ec_cert,
            },
        )


def test_wechatpay_mode_switching_and_clearing_optional_verification_secrets(
    credential_material: tuple[str, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    private, public, certificate = credential_material
    versions: dict[str, dict[str, object]] = {}
    active_configs: dict[tuple[str, str], str] = {}
    order: list[str] = []

    class _Query:
        def __init__(self, bid: str = "") -> None:
            self._bid = bid

        def filter(self, *args: object) -> _Query:
            bid = self._bid
            for expr in args:
                if isinstance(expr, tuple) and expr[0] == "config_bid":
                    bid = str(expr[1])
            return _Query(bid=bid)

        def order_by(self, *_args: object) -> _Query:
            return self

        def first(self) -> object:
            if self._bid:
                item = versions.get(self._bid)
                return SimpleNamespace(**item) if item else None
            if not order:
                return None
            return SimpleNamespace(**versions[order[-1]])

    class _Field:
        __hash__ = None

        def __init__(self, name: str) -> None:
            self.name = name

        def __eq__(self, other: object) -> tuple[str, object]:
            return (self.name, other)

        def desc(self) -> str:
            return self.name

    class _FakeModel:
        user_bid = _Field("user_bid")
        key = _Field("key")
        config_bid = _Field("config_bid")
        deleted = _Field("deleted")
        created_at = _Field("created_at")
        id = _Field("id")
        query = _Query()

    def _create_version(_app: object, **kwargs: object) -> None:
        bid = str(kwargs["config_bid"])
        versions[bid] = {
            "config_bid": bid,
            "user_bid": str(kwargs["user_bid"]),
            "value": str(kwargs["value"]),
        }
        order.append(bid)

    def _update_version(_app: object, **kwargs: object) -> None:
        versions[str(kwargs["config_bid"])]["value"] = str(kwargs["value"])

    fake_funcs = SimpleNamespace(
        SaasUserConfigCreateDTO=SimpleNamespace,
        create_versioned_saas_user_config=_create_version,
        update_saas_user_config_version=_update_version,
        get_saas_user_config_value_by_bid=lambda _app, bid: (
            versions[bid]["value"] if bid in versions else None
        ),
        create_or_update_saas_user_config=lambda _app, dto: active_configs.__setitem__(
            (dto.user_bid, dto.key), dto.value
        ),
        get_sass_config=lambda user_bid, key, default="": active_configs.get(
            (user_bid, key), default
        ),
        soft_delete_saas_user_config=lambda _app, user_bid, key: active_configs.pop(
            (user_bid, key), None
        ),
    )

    app = Flask(__name__)
    app.config["CREATOR_INTEGRATION_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    monkeypatch.setattr(customization, "_saas_funcs", lambda **_kwargs: fake_funcs)
    monkeypatch.setattr(customization, "_saas_model", lambda: _FakeModel)
    monkeypatch.setattr(customization, "is_creator_customization_enabled", lambda: True)
    monkeypatch.setattr(
        customization,
        "resolve_creator_entitlement_state",
        lambda _bid: SimpleNamespace(custom_payment_enabled=True),
    )
    monkeypatch.setattr(
        customization,
        "get_config",
        lambda key_name, default="": (
            "https://app.example.test" if key_name == "HOST_URL" else default
        ),
    )

    # 1. Activate public-key-only mode.
    saved_pub = customization.save_creator_integration(
        app,
        "creator-wx-1",
        "wechatpay",
        {
            "public_config": {
                "app_id": "wx-app-test",
                "mch_id": "mch-test",
                "merchant_serial_no": "SERIAL_TEST",
                "public_key_id": "PUB_KEY_ID_0001",
            },
            "secret_config": {
                "api_v3_key": "a" * 32,
                "private_key": private,
                "public_key": public,
            },
        },
    )
    verified_pub = customization.verify_creator_integration(
        app, "creator-wx-1", "wechatpay", str(saved_pub["integration_bid"])
    )
    assert verified_pub["status"] == "verified"
    assert ("creator-wx-1", "WECHATPAY_PUBLIC_KEY") in active_configs
    assert ("creator-wx-1", "WECHATPAY_PLATFORM_CERT") not in active_configs

    # 2. Switch back to platform-certificate-only mode by clearing public_key_id.
    saved_cert = customization.save_creator_integration(
        app,
        "creator-wx-1",
        "wechatpay",
        {
            "public_config": {
                "app_id": "wx-app-test",
                "mch_id": "mch-test",
                "merchant_serial_no": "SERIAL_TEST",
                "public_key_id": "",
            },
            "secret_config": {
                "platform_cert": certificate,
            },
        },
    )
    verified_cert = customization.verify_creator_integration(
        app, "creator-wx-1", "wechatpay", str(saved_cert["integration_bid"])
    )
    assert verified_cert["status"] == "verified"
    assert ("creator-wx-1", "WECHATPAY_PLATFORM_CERT") in active_configs
    assert ("creator-wx-1", "WECHATPAY_PUBLIC_KEY") not in active_configs
    assert ("creator-wx-1", "WECHATPAY_PUBLIC_KEY_ID") not in active_configs

    # 3. Intentional dual-mode retains certificate alongside newly added public key.
    saved_dual = customization.save_creator_integration(
        app,
        "creator-wx-1",
        "wechatpay",
        {
            "public_config": {
                "app_id": "wx-app-test",
                "mch_id": "mch-test",
                "merchant_serial_no": "SERIAL_TEST",
                "public_key_id": "PUB_KEY_ID_0001",
            },
            "secret_config": {
                "public_key": public,
            },
        },
    )
    verified_dual = customization.verify_creator_integration(
        app, "creator-wx-1", "wechatpay", str(saved_dual["integration_bid"])
    )
    assert verified_dual["status"] == "verified"
    assert ("creator-wx-1", "WECHATPAY_PLATFORM_CERT") in active_configs
    assert ("creator-wx-1", "WECHATPAY_PUBLIC_KEY") in active_configs

    # 4. Explicitly clear platform_cert to return to public-key-only mode.
    saved_pub_only = customization.save_creator_integration(
        app,
        "creator-wx-1",
        "wechatpay",
        {
            "public_config": {
                "app_id": "wx-app-test",
                "mch_id": "mch-test",
                "merchant_serial_no": "SERIAL_TEST",
                "public_key_id": "PUB_KEY_ID_0001",
            },
            "secret_config": {},
            "clear_secret_fields": ["platform_cert"],
        },
    )
    verified_pub_only = customization.verify_creator_integration(
        app, "creator-wx-1", "wechatpay", str(saved_pub_only["integration_bid"])
    )
    assert verified_pub_only["status"] == "verified"
    assert ("creator-wx-1", "WECHATPAY_PLATFORM_CERT") not in active_configs
    assert ("creator-wx-1", "WECHATPAY_PUBLIC_KEY") in active_configs

    # 5. A newer failed version keeps has_active_integration True until disabled.
    saved_bad = customization.save_creator_integration(
        app,
        "creator-wx-1",
        "wechatpay",
        {
            "public_config": {
                "app_id": "wx-app-test",
                "mch_id": "mch-test",
                "merchant_serial_no": "SERIAL_TEST",
                "public_key_id": "INVALID_KEY_ID",
            },
            "secret_config": {},
        },
    )
    failed_verify = customization.verify_creator_integration(
        app, "creator-wx-1", "wechatpay", str(saved_bad["integration_bid"])
    )
    assert failed_verify["status"] == "failed"
    assert saved_bad["has_active_integration"] is True
    assert failed_verify["has_active_integration"] is True
    latest_management = customization._serialize_latest_management_integration(
        app, "creator-wx-1", "wechatpay"
    )
    assert latest_management["integration_bid"] == saved_bad["integration_bid"]
    assert latest_management["status"] == "failed"
    assert latest_management["has_active_integration"] is True

    disabled = customization.disable_creator_integration(
        app, "creator-wx-1", "wechatpay"
    )
    assert disabled["has_active_integration"] is False
    after_disable = customization._serialize_latest_management_integration(
        app, "creator-wx-1", "wechatpay"
    )
    assert after_disable["integration_bid"] == saved_bad["integration_bid"]
    assert after_disable["status"] == "failed"
    assert after_disable["has_active_integration"] is False


def test_admin_draft_preserves_and_validates_cleared_secret_fields(
    draft_storage: SimpleNamespace,
) -> None:
    app = Flask(__name__)
    payload = {
        "custom_payment_enabled": True,
        "integrations": {
            "wechatpay": {
                "public_config": {
                    "app_id": "wx-app-test",
                    "mch_id": "mch-test",
                    "merchant_serial_no": "SERIAL_TEST",
                    "public_key_id": "PUB_KEY_ID_0001",
                },
                "secret_config": {},
                "cleared_secret_fields": ["platform_cert"],
            }
        },
    }
    saved = customization.save_admin_creator_customization_draft(
        app, creator_bid="creator-test", payload=payload
    )
    assert saved["integrations"]["wechatpay"]["cleared_secret_fields"] == [
        "platform_cert"
    ]
    dto = draft_storage.create_or_update_saas_user_config.call_args.args[1]
    draft_storage.get_sass_config.return_value = dto.value
    reloaded = customization.build_admin_creator_customization_draft(
        app, creator_bid="creator-test"
    )
    assert reloaded["integrations"]["wechatpay"]["cleared_secret_fields"] == [
        "platform_cert"
    ]

    with pytest.raises(AppError):
        customization.save_admin_creator_customization_draft(
            app,
            creator_bid="creator-test",
            payload={
                "integrations": {
                    "wechatpay": {
                        "public_config": {},
                        "secret_config": {},
                        "cleared_secret_fields": ["private_key"],
                    }
                }
            },
        )
