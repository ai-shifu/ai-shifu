"""Course-owner customization backed by the SaaS unified config table."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
from dataclasses import dataclass
from importlib import import_module
from io import BytesIO
from typing import TYPE_CHECKING, Any, ClassVar, Protocol
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from flask import Flask, current_app, has_app_context
from flaskr.service.common.contact_identifiers import (
    CONTACT_TYPE_EMAIL,
    normalize_contact_identifier,
    resolve_contact_type,
)
from flaskr.service.common.models import AppError, raise_error, raise_param_error
from flaskr.service.common.oss_utils import OSS_PROFILE_COURSES
from flaskr.service.common.storage import upload_to_storage
from flaskr.service.config.funcs import get_config
from flaskr.util.datetime import now_utc, to_utc_iso
from flaskr.util.uuid import generate_id
from PIL import Image, ImageOps, UnidentifiedImageError

from .domains import build_creator_domain_bindings
from .entitlements import (
    grant_creator_manual_entitlement,
    resolve_creator_entitlement_state,
    serialize_creator_entitlements,
)
from .payment_policy import (
    ALIPAY_PROVIDER,
    NATIVE_PAYMENT_PROVIDERS,
    STRIPE_PROVIDER,
    WECHATPAY_PROVIDER,
)
from .primitives import normalize_bid, parse_json_object

if TYPE_CHECKING:
    from werkzeug.datastructures import FileStorage


class _SaasUserConfigModel(Protocol):
    query: ClassVar[Any]
    user_bid: ClassVar[Any]
    key: ClassVar[Any]
    config_bid: ClassVar[Any]
    deleted: ClassVar[Any]
    created_at: ClassVar[Any]
    id: ClassVar[Any]


BRANDING_KEY = "CUSTOMIZATION.BRANDING"
ADMIN_DRAFT_KEY = "CUSTOMIZATION.ADMIN_DRAFT"
INTEGRATION_ACTIVE_KEY = "CUSTOMIZATION.INTEGRATION.{provider}.ACTIVE"
INTEGRATION_VERSION_KEY = "CUSTOMIZATION.INTEGRATION.{provider}.VERSION"
INTEGRATION_PROVIDERS = (
    "wechat_oauth",
    STRIPE_PROVIDER,
    ALIPAY_PROVIDER,
    WECHATPAY_PROVIDER,
)
PAYMENT_PROVIDERS = set(INTEGRATION_PROVIDERS) - {"wechat_oauth"}

_PROVIDER_CONFIG_KEYS = {
    "wechat_oauth": {
        "public": {"app_id": "WECHAT_APP_ID"},
        "secret": {"app_secret": "WECHAT_APP_SECRET"},
    },
    STRIPE_PROVIDER: {
        "public": {
            "publishable_key": "STRIPE_PUBLISHABLE_KEY",
            "api_version": "STRIPE_API_VERSION",
            "currency": "STRIPE_DEFAULT_CURRENCY",
            "alipay_enabled": "STRIPE_ALIPAY_ENABLED",
            "wechatpay_enabled": "STRIPE_WECHAT_PAY_ENABLED",
        },
        "secret": {
            "secret_key": "STRIPE_SECRET_KEY",
            "webhook_secret": "STRIPE_WEBHOOK_SECRET",
        },
    },
    ALIPAY_PROVIDER: {
        "public": {"app_id": "ALIPAY_APP_ID", "gateway_url": "ALIPAY_GATEWAY_URL"},
        "secret": {
            "app_private_key": "ALIPAY_APP_PRIVATE_KEY",
            "alipay_public_key": "ALIPAY_PUBLIC_KEY",
        },
    },
    WECHATPAY_PROVIDER: {
        "public": {
            "app_id": "WECHATPAY_APP_ID",
            "mch_id": "WECHATPAY_MCH_ID",
            "merchant_serial_no": "WECHATPAY_MERCHANT_SERIAL_NO",
            "public_key_id": "WECHATPAY_PUBLIC_KEY_ID",
            "base_url": "WECHATPAY_BASE_URL",
        },
        "secret": {
            "api_v3_key": "WECHATPAY_API_V3_KEY",
            "private_key": "WECHATPAY_PRIVATE_KEY",
            "platform_cert": "WECHATPAY_PLATFORM_CERT",
            "public_key": "WECHATPAY_PUBLIC_KEY",
        },
    },
}

_PROVIDER_FIELDS = {
    "wechat_oauth": ({"app_id"}, {"app_secret"}),
    STRIPE_PROVIDER: ({"publishable_key"}, {"secret_key", "webhook_secret"}),
    ALIPAY_PROVIDER: ({"app_id"}, {"app_private_key", "alipay_public_key"}),
    WECHATPAY_PROVIDER: (
        {"app_id", "mch_id", "merchant_serial_no"},
        {"api_v3_key", "private_key"},
    ),
}
_OPTIONAL_PUBLIC_FIELDS = {
    STRIPE_PROVIDER: {"api_version", "currency", "alipay_enabled", "wechatpay_enabled"},
    ALIPAY_PROVIDER: {"gateway_url"},
    WECHATPAY_PROVIDER: {"base_url", "public_key_id"},
}
_OPTIONAL_SECRET_FIELDS = {
    WECHATPAY_PROVIDER: {"platform_cert", "public_key"},
}
_PROVIDER_DEFAULT_OVERRIDES: dict[str, dict[str, str]] = {
    ALIPAY_PROVIDER: {
        "ALIPAY_APP_PRIVATE_KEY_PATH": "",
        "ALIPAY_PUBLIC_KEY_PATH": "",
    },
    WECHATPAY_PROVIDER: {
        "WECHATPAY_PRIVATE_KEY_PATH": "",
        "WECHATPAY_PLATFORM_CERT": "",
        "WECHATPAY_PLATFORM_CERT_PATH": "",
        "WECHATPAY_PUBLIC_KEY_ID": "",
        "WECHATPAY_PUBLIC_KEY": "",
        "WECHATPAY_PUBLIC_KEY_PATH": "",
    },
}
_WECHATPAY_PUBLIC_KEY_ID_PREFIX = "PUB_KEY_ID_"
_LOGO_CONTENT_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
_LOGO_MAX_BYTES = 2 * 1024 * 1024
_LOGO_MAX_PIXELS = 12_000_000
_LOGO_VARIANTS = {"wide", "square", "favicon"}
_FAVICON_CONTENT_TYPES = {**_LOGO_CONTENT_TYPES, ".ico": "image/x-icon"}
_FAVICON_SIZES = [(16, 16), (32, 32), (48, 48)]
_FAVICON_CANVAS_SIZE = 48
_LOGO_WIDE_CSS_SIZE = (220, 32)
_LOGO_SQUARE_CSS_SIZE = (32, 32)
_LOGO_MAX_DEVICE_SCALE = 3
_LOGO_WIDE_MAX_SIZE = (
    _LOGO_WIDE_CSS_SIZE[0] * _LOGO_MAX_DEVICE_SCALE,
    _LOGO_WIDE_CSS_SIZE[1] * _LOGO_MAX_DEVICE_SCALE,
)
_LOGO_SQUARE_MAX_SIZE = (
    _LOGO_SQUARE_CSS_SIZE[0] * _LOGO_MAX_DEVICE_SCALE,
    _LOGO_SQUARE_CSS_SIZE[1] * _LOGO_MAX_DEVICE_SCALE,
)
_HOME_URL_MAX_LENGTH = 512


@dataclass(slots=True, frozen=True)
class ProviderCredentialContext:
    """Carry context for provider credential."""

    integration_bid: str
    creator_bid: str
    provider: str
    public_config: dict[str, Any]
    secret_config: dict[str, Any]
    callback_token: str


def is_creator_customization_enabled() -> bool:
    """Return whether creator customization enabled."""
    return _to_bool(get_config("CREATOR_CUSTOMIZATION_ENABLED", default=False))


def build_creator_customization(
    app: Flask,
    creator_bid: str,
    *,
    force_enabled: bool = False,
) -> dict[str, object]:
    """Build creator customization."""
    creator_bid = normalize_bid(creator_bid)
    with app.app_context():
        entitlement = resolve_creator_entitlement_state(creator_bid)
        return {
            "enabled": force_enabled or is_creator_customization_enabled(),
            "creator_bid": creator_bid,
            "capabilities": build_customization_capabilities(
                entitlement,
                force_enabled=force_enabled,
            ),
            "entitlements": serialize_creator_entitlements(entitlement).__json__(),
            "branding": resolve_creator_branding(creator_bid),
            "domains": build_creator_domain_bindings(app, creator_bid).__json__(),
            "integrations": [
                _serialize_latest_management_integration(app, creator_bid, provider)
                for provider in INTEGRATION_PROVIDERS
            ],
        }


def build_admin_creator_customization_draft(
    app: Flask,
    *,
    creator_bid: str = "",
    creator_mobile: str = "",
) -> dict[str, object]:
    """Build admin creator customization draft."""
    owner_bid, draft_key = _admin_draft_storage_identity(
        creator_bid=creator_bid,
        creator_mobile=creator_mobile,
    )
    with app.app_context():
        value = _saas_funcs(required=False)
        if value is None:
            return _empty_admin_creator_customization_draft(
                creator_mobile=creator_mobile
            )
        payload = parse_json_object(
            value.get_sass_config(owner_bid, draft_key, default="{}")
        )
        return _normalize_admin_creator_customization_draft(
            payload,
            creator_mobile=creator_mobile,
        )


def save_admin_creator_customization_draft(
    app: Flask,
    *,
    creator_bid: str = "",
    creator_mobile: str = "",
    payload: dict[str, object],
) -> dict[str, object]:
    """Persist admin creator customization draft."""
    owner_bid, draft_key = _admin_draft_storage_identity(
        creator_bid=creator_bid,
        creator_mobile=creator_mobile,
    )
    normalized = _normalize_admin_creator_customization_draft(
        payload,
        creator_mobile=creator_mobile,
    )
    with app.app_context():
        funcs = _saas_funcs(required=False)
        if funcs is None:
            return normalized
        funcs.create_or_update_saas_user_config(
            app,
            funcs.SaasUserConfigCreateDTO(
                user_bid=owner_bid,
                key=draft_key,
                value=_dump_json(normalized),
                is_encrypted=1,
                remark="Admin billing customization draft",
            ),
        )
    return normalized


def clear_admin_creator_customization_draft(
    app: Flask,
    *,
    creator_bid: str = "",
    creator_mobile: str = "",
) -> None:
    """Clear admin creator customization draft."""
    if not normalize_bid(creator_bid) and not str(creator_mobile or "").strip():
        return
    owner_bid, draft_key = _admin_draft_storage_identity(
        creator_bid=creator_bid,
        creator_mobile=creator_mobile,
    )
    funcs = _saas_funcs(required=False)
    if funcs is None:
        return
    with app.app_context():
        funcs.soft_delete_saas_user_config(
            app,
            user_bid=owner_bid,
            key=draft_key,
        )


def upload_admin_creator_draft_logo(
    app: Flask,
    *,
    creator_bid: str = "",
    creator_mobile: str = "",
    file: FileStorage,
    target: str = "wide",
) -> str:
    """Upload admin creator draft logo."""
    owner_bid = _admin_draft_owner_bid(
        creator_bid=creator_bid,
        creator_mobile=creator_mobile,
    )
    normalized_target = _normalize_logo_target(target)
    normalized_content, suffix, content_type = _read_validated_brand_image(
        file, normalized_target
    )
    result = upload_to_storage(
        app,
        file_content=BytesIO(normalized_content),
        object_key=f"creator-branding-drafts/{owner_bid}/{generate_id(app)}{suffix}",
        content_type=content_type,
        profile=OSS_PROFILE_COURSES,
        warm_up=False,
    )
    return result.url


def build_customization_capabilities(
    entitlement: object,
    *,
    force_enabled: bool = False,
) -> dict[str, bool]:
    """Build customization capabilities."""
    enabled = force_enabled or is_creator_customization_enabled()
    return {
        "branding": enabled and bool(entitlement.branding_enabled),
        "custom_domain": enabled and bool(entitlement.custom_domain_enabled),
        "custom_wechat": enabled and bool(entitlement.custom_wechat_enabled),
        "custom_payment": enabled and bool(entitlement.custom_payment_enabled),
    }


def upload_creator_brand_logo(
    app: Flask,
    creator_bid: str,
    file: FileStorage,
    target: str = "wide",
    *,
    allow_when_customization_disabled: bool = False,
) -> str:
    """Validate and upload a course-owner logo through managed storage."""
    creator_bid = normalize_bid(creator_bid)
    normalized_target = _normalize_logo_target(target)
    with app.app_context():
        entitlement = resolve_creator_entitlement_state(creator_bid)
        _require_capability(
            entitlement.branding_enabled,
            allow_when_customization_disabled=allow_when_customization_disabled,
        )

        normalized_content, suffix, content_type = _read_validated_brand_image(
            file, normalized_target
        )

        result = upload_to_storage(
            app,
            file_content=BytesIO(normalized_content),
            object_key=(f"creator-branding/{creator_bid}/{generate_id(app)}{suffix}"),
            content_type=content_type,
            profile=OSS_PROFILE_COURSES,
            warm_up=False,
        )
        return result.url


def save_creator_branding(
    app: Flask,
    creator_bid: str,
    payload: dict[str, object],
    *,
    allow_when_customization_disabled: bool = False,
) -> dict[str, str]:
    """Persist creator branding."""
    creator_bid = normalize_bid(creator_bid)
    with app.app_context():
        entitlement = resolve_creator_entitlement_state(creator_bid)
        _require_capability(
            entitlement.branding_enabled,
            allow_when_customization_disabled=allow_when_customization_disabled,
        )
        value = {
            "logo_wide_url": _normalize_logo_url(
                payload.get("logo_wide_url"), "logo_wide_url"
            ),
            "logo_square_url": _normalize_logo_url(
                payload.get("logo_square_url"), "logo_square_url"
            ),
            "favicon_url": _normalize_logo_url(
                payload.get("favicon_url"), "favicon_url"
            ),
        }
        # Only touch home_url when the caller sends the key: absent means
        # "keep as is", empty string means "clear".
        home_url_update = (
            _normalize_home_url(payload.get("home_url"))
            if "home_url" in payload
            else None
        )
        funcs = _saas_funcs(required=False)
        if funcs is None:
            state = grant_creator_manual_entitlement(
                app,
                creator_bid,
                branding_enabled=entitlement.branding_enabled,
                custom_domain_enabled=entitlement.custom_domain_enabled,
                custom_wechat_enabled=entitlement.custom_wechat_enabled,
                custom_payment_enabled=entitlement.custom_payment_enabled,
                branding=value,
                home_url=home_url_update,
            )
            return {**value, "home_url": _entitlement_home_url(state)}

        funcs.create_or_update_saas_user_config(
            app,
            funcs.SaasUserConfigCreateDTO(
                user_bid=creator_bid,
                key=BRANDING_KEY,
                value=_dump_json(value),
                is_encrypted=0,
                remark="Course-owner brand profile",
            ),
        )
        state = grant_creator_manual_entitlement(
            app,
            creator_bid,
            branding_enabled=entitlement.branding_enabled,
            custom_domain_enabled=entitlement.custom_domain_enabled,
            custom_wechat_enabled=entitlement.custom_wechat_enabled,
            custom_payment_enabled=entitlement.custom_payment_enabled,
            branding=value,
            home_url=home_url_update,
        )
        return {**value, "home_url": _entitlement_home_url(state)}


def save_creator_integration(
    app: Flask,
    creator_bid: str,
    provider: str,
    payload: dict[str, object],
    *,
    allow_when_customization_disabled: bool = False,
) -> dict[str, object]:
    """Persist creator integration."""
    creator_bid = normalize_bid(creator_bid)
    provider = _normalize_provider(provider)
    with app.app_context():
        entitlement = resolve_creator_entitlement_state(creator_bid)
        _require_capability(
            entitlement.custom_wechat_enabled
            if provider == "wechat_oauth"
            else entitlement.custom_payment_enabled,
            allow_when_customization_disabled=allow_when_customization_disabled,
        )
        public_config = _normalize_config(
            provider, payload.get("public_config"), secret=False
        )
        incoming_secret_config = _normalize_config(
            provider, payload.get("secret_config"), secret=True
        )
        cleared_secret_fields = _normalize_cleared_secret_fields(
            provider, payload.get("clear_secret_fields")
        )
        secret_config = dict(incoming_secret_config)
        previous_record = _load_latest_record_or_active(app, creator_bid, provider)
        if previous_record:
            previous_secret_config = dict(previous_record.get("secret_config") or {})
            for field in cleared_secret_fields:
                previous_secret_config.pop(field, None)
            if (
                provider == WECHATPAY_PROVIDER
                and not public_config.get("public_key_id")
                and "public_key" not in incoming_secret_config
            ):
                previous_secret_config.pop("public_key", None)
            if previous_secret_config:
                secret_config = {**previous_secret_config, **incoming_secret_config}
        integration_bid = generate_id(app)
        record = {
            "integration_bid": integration_bid,
            "provider": provider,
            "status": "draft",
            "public_config": public_config,
            "secret_config": secret_config,
            "callback_token": _build_callback_token(app, integration_bid),
            "verified_at": None,
            "last_error_code": "",
            "last_error_message": "",
        }
        _saas_funcs().create_versioned_saas_user_config(
            app,
            user_bid=creator_bid,
            key=INTEGRATION_VERSION_KEY.format(provider=provider),
            value=_dump_json(record),
            is_encrypted=True,
            remark=f"Course-owner {provider} integration version",
            updated_by=creator_bid,
            config_bid=integration_bid,
        )
        return _serialize_integration(
            record,
            has_active_integration=bool(_active_version_bid(creator_bid, provider)),
        )


def verify_creator_integration(
    app: Flask, creator_bid: str, provider: str, integration_bid: str = ""
) -> dict[str, object]:
    """Verify creator integration."""
    creator_bid = normalize_bid(creator_bid)
    provider = _normalize_provider(provider)
    with app.app_context():
        record = _load_integration_record(
            app,
            integration_bid or _latest_version_bid(creator_bid, provider),
            expected_creator_bid=creator_bid,
            expected_provider=provider,
        )
        public_config = dict(record.get("public_config") or {})
        secret_config = dict(record.get("secret_config") or {})
        try:
            _validate_required_config(provider, public_config, secret_config)
            _probe_provider_credentials(app, provider, public_config, secret_config)
        except ValueError as exc:
            record.update(
                status="failed",
                last_error_code="invalid_config",
                last_error_message=str(exc)[:255],
            )
            _save_integration_record(app, record)
            return _serialize_integration(
                record,
                has_active_integration=bool(_active_version_bid(creator_bid, provider)),
            )

        record.update(
            status="verified",
            verified_at=to_utc_iso(now_utc()),
            last_error_code="",
            last_error_message="",
        )
        _save_integration_record(app, record)
        funcs = _saas_funcs()
        funcs.create_or_update_saas_user_config(
            app,
            funcs.SaasUserConfigCreateDTO(
                user_bid=creator_bid,
                key=INTEGRATION_ACTIVE_KEY.format(provider=provider),
                value=record["integration_bid"],
                is_encrypted=0,
                remark=f"Active course-owner {provider} integration",
            ),
        )
        _activate_provider_config(app, creator_bid, provider, record)
        return _serialize_integration(record, has_active_integration=True)


def disable_creator_integration(
    app: Flask, creator_bid: str, provider: str
) -> dict[str, object]:
    """Disable creator integration."""
    creator_bid = normalize_bid(creator_bid)
    provider = _normalize_provider(provider)
    with app.app_context():
        active_bid = _active_version_bid(creator_bid, provider)
        if not active_bid:
            raise_param_error("provider")
        record = _load_integration_record(
            app,
            active_bid,
            expected_creator_bid=creator_bid,
            expected_provider=provider,
        )
        record["status"] = "disabled"
        _save_integration_record(app, record)
        _saas_funcs().soft_delete_saas_user_config(
            app,
            creator_bid,
            INTEGRATION_ACTIVE_KEY.format(provider=provider),
        )
        return _serialize_integration(record, has_active_integration=False)


def resolve_creator_branding(creator_bid: str) -> dict[str, str]:
    """Resolve creator branding."""
    funcs = _saas_funcs(required=False)
    if funcs is None:
        return _resolve_entitlement_branding(creator_bid)
    value = funcs.get_sass_config(
        normalize_bid(creator_bid), BRANDING_KEY, default="{}"
    )
    payload = parse_json_object(value)
    resolved = {
        "logo_wide_url": str(payload.get("logo_wide_url") or ""),
        "logo_square_url": str(payload.get("logo_square_url") or ""),
        "favicon_url": str(payload.get("favicon_url") or ""),
    }
    if any(resolved.values()):
        entitlement = resolve_creator_entitlement_state(creator_bid)
        resolved["home_url"] = _entitlement_home_url(entitlement)
        if not resolved["favicon_url"]:
            # Favicons configured before the unified store existed live only
            # in the entitlement branding payload.
            resolved["favicon_url"] = str(
                _entitlement_branding_dict(entitlement).get("favicon_url") or ""
            )
        return resolved
    return _resolve_entitlement_branding(creator_bid)


def _entitlement_branding_dict(entitlement: object) -> dict[str, object]:
    feature_payload = entitlement.feature_payload.to_metadata_json()
    branding_payload = feature_payload.get("branding")
    return branding_payload if isinstance(branding_payload, dict) else {}


def _resolve_entitlement_branding(creator_bid: str) -> dict[str, str]:
    entitlement = resolve_creator_entitlement_state(creator_bid)
    branding = _entitlement_branding_dict(entitlement)
    return {
        "logo_wide_url": str(branding.get("logo_wide_url") or ""),
        "logo_square_url": str(branding.get("logo_square_url") or ""),
        "favicon_url": str(branding.get("favicon_url") or ""),
        "home_url": _entitlement_home_url(entitlement),
    }


def resolve_creator_public_integrations(
    creator_bid: str,
) -> dict[str, dict[str, object]]:
    """Resolve creator public integrations."""
    result = {}
    for provider in INTEGRATION_PROVIDERS:
        record = _load_active_record(creator_bid, provider)
        if record and record.get("status") == "verified":
            result[provider] = dict(record.get("public_config") or {})
    return result


def resolve_creator_wechat_oauth_app_id(creator_bid: str) -> str:
    """Resolve the WeChat OAuth app id a creator signs their learners in with.

    Returns an empty string when the creator has no verified WeChat OAuth
    integration of their own, meaning learners are signed in through the
    platform app.
    """
    normalized = normalize_bid(creator_bid)
    if not normalized:
        return ""
    custom_wechat = resolve_creator_public_integrations(normalized).get("wechat_oauth")
    if not custom_wechat:
        return ""
    app_id = str(custom_wechat.get("app_id") or "").strip()
    if not app_id:
        message = "Custom WeChat OAuth integration is missing app_id"
        raise RuntimeError(message)
    return app_id


def resolve_provider_credential_context(
    app: Flask,
    *,
    creator_bid: str = "",
    provider: str = "",
    integration_bid: str = "",
    callback_token: str = "",
) -> ProviderCredentialContext | None:
    """Resolve provider credential context."""
    with app.app_context():
        if callback_token:
            integration_bid = _verify_callback_token(app, callback_token)
        selecting_active = not integration_bid
        if selecting_active:
            integration_bid = _active_version_bid(
                normalize_bid(creator_bid), _normalize_provider(provider)
            )
        if not integration_bid:
            return None
        record = _load_integration_record(app, integration_bid)
        # Reverification can fail while the active pointer still exists.
        # Explicit versions remain readable for callbacks, sync and refunds.
        if selecting_active and record.get("status") != "verified":
            return None
        if provider and record.get("provider") != _normalize_provider(provider):
            return None
        if creator_bid and record.get("creator_bid") not in {None, "", creator_bid}:
            return None
        owner_bid = _config_owner_bid(integration_bid)
        if creator_bid and owner_bid != normalize_bid(creator_bid):
            return None
        return ProviderCredentialContext(
            integration_bid=integration_bid,
            creator_bid=owner_bid,
            provider=str(record["provider"]),
            public_config=dict(record.get("public_config") or {}),
            secret_config=dict(record.get("secret_config") or {}),
            callback_token=str(record.get("callback_token") or ""),
        )


def resolve_payment_integration_for_new_order(
    app: Flask, creator_bid: str, provider: str
) -> ProviderCredentialContext | None:
    """Resolve an eligible active merchant config or preserve global behavior."""
    creator_bid = normalize_bid(creator_bid)
    provider = _normalize_provider(provider)
    if provider not in PAYMENT_PROVIDERS:
        raise_param_error("provider")
    if not creator_bid:
        # The official site always uses platform credentials.
        return None
    entitlement = resolve_creator_entitlement_state(creator_bid)
    customization_enabled = is_creator_customization_enabled()
    if not customization_enabled or not entitlement.custom_payment_enabled:
        if has_any_active_payment_integration(creator_bid):
            raise_error("server.pay.payChannelNotSupport")
        return None
    context = resolve_provider_credential_context(
        app, creator_bid=creator_bid, provider=provider
    )
    if context is None:
        raise_error("server.pay.payChannelNotSupport")
    return context


def has_any_active_payment_integration(creator_bid: str) -> bool:
    """Identify merchant settings that prevent fallback to platform payments."""
    return any(
        _active_version_bid(creator_bid, provider) for provider in PAYMENT_PROVIDERS
    )


def build_provider_config_overrides(
    context: ProviderCredentialContext,
) -> dict[str, object]:
    """Build provider config overrides."""
    mapping = _PROVIDER_CONFIG_KEYS[context.provider]
    values: dict[str, Any] = dict(_PROVIDER_DEFAULT_OVERRIDES.get(context.provider, {}))
    for section, source in (
        ("public", context.public_config),
        ("secret", context.secret_config),
    ):
        for source_key, config_key in mapping[section].items():
            if source_key in source:
                values[config_key] = _coerce_provider_config_value(
                    context.provider, source_key, source[source_key]
                )
    if context.provider in NATIVE_PAYMENT_PROVIDERS:
        callback_url = _build_scoped_webhook_url(
            context.provider, context.callback_token
        )
        if callback_url:
            callback_key = (
                "ALIPAY_WEBHOOK_URL"
                if context.provider == ALIPAY_PROVIDER
                else "WECHATPAY_WEBHOOK_URL"
            )
            values[callback_key] = callback_url
    return values


def _build_scoped_webhook_url(provider: str, callback_token: str) -> str:
    origin = str(get_config("HOST_URL", "") or "").rstrip("/")
    token = str(callback_token or "").strip()
    if not origin or not token:
        return ""
    return f"{origin}/api/order/webhooks/{provider}/{token}"


def _serialize_active_integration(creator_bid: str, provider: str) -> dict[str, object]:
    record = _load_active_record(creator_bid, provider)
    if record is None:
        return {
            "provider": provider,
            "status": "unconfigured",
            "has_active_integration": False,
            "public_config": {},
            "secret_configured": False,
            "secret_configured_fields": [],
            "callback_url": "",
        }
    return _serialize_integration(record, has_active_integration=True)


def _serialize_latest_management_integration(
    app: Flask, creator_bid: str, provider: str
) -> dict[str, object]:
    if _saas_funcs(required=False) is None:
        return _serialize_active_integration(creator_bid, provider)
    try:
        integration_bid = _latest_version_bid(creator_bid, provider)
    except AppError:
        return _serialize_active_integration(creator_bid, provider)
    record = _load_integration_record(
        app,
        integration_bid,
        expected_creator_bid=creator_bid,
        expected_provider=provider,
    )
    active_bid = _active_version_bid(creator_bid, provider)
    return _serialize_integration(record, has_active_integration=bool(active_bid))


def _serialize_integration(
    record: dict[str, object],
    *,
    has_active_integration: bool | None = None,
) -> dict[str, object]:
    callback_url = ""
    if record.get("provider") in PAYMENT_PROVIDERS:
        callback_url = _build_scoped_webhook_url(
            str(record.get("provider") or ""),
            str(record.get("callback_token") or ""),
        )
    status = record.get("status", "draft")
    return {
        "integration_bid": record.get("integration_bid", ""),
        "provider": record.get("provider", ""),
        "status": status,
        "has_active_integration": (
            status == "verified"
            if has_active_integration is None
            else has_active_integration
        ),
        "public_config": dict(record.get("public_config") or {}),
        "secret_configured": bool(record.get("secret_config")),
        "secret_configured_fields": sorted(
            key
            for key, value in dict(record.get("secret_config") or {}).items()
            if str(value or "").strip()
        ),
        "callback_url": callback_url,
        "verified_at": record.get("verified_at"),
        "last_error_code": record.get("last_error_code", ""),
        "last_error_message": record.get("last_error_message", ""),
    }


def _load_active_record(creator_bid: str, provider: str) -> dict[str, object] | None:
    from flask import current_app

    integration_bid = _active_version_bid(creator_bid, provider)
    if not integration_bid:
        return None
    return _load_integration_record(
        current_app,
        integration_bid,
        expected_creator_bid=creator_bid,
        expected_provider=provider,
    )


def _load_latest_record_or_active(
    app: Flask, creator_bid: str, provider: str
) -> dict[str, object] | None:
    if _saas_funcs(required=False) is None:
        return None
    try:
        integration_bid = _latest_version_bid(creator_bid, provider)
    except AppError:
        return _load_active_record(creator_bid, provider)
    return _load_integration_record(
        app,
        integration_bid,
        expected_creator_bid=creator_bid,
        expected_provider=provider,
    )


def _active_version_bid(creator_bid: str, provider: str) -> str:
    funcs = _saas_funcs(required=False)
    if funcs is None:
        return ""
    return str(
        funcs.get_sass_config(
            creator_bid,
            INTEGRATION_ACTIVE_KEY.format(provider=provider),
            default="",
        )
        or ""
    ).strip()


def _latest_version_bid(creator_bid: str, provider: str) -> str:
    model = _saas_model()
    row = (
        model.query.filter(
            model.user_bid == creator_bid,
            model.key == INTEGRATION_VERSION_KEY.format(provider=provider),
            model.deleted == 0,
        )
        .order_by(model.created_at.desc(), model.id.desc())
        .first()
    )
    if row is None:
        raise_param_error("provider")
    return str(row.config_bid)


def _load_integration_record(
    app: Flask,
    integration_bid: str,
    *,
    expected_creator_bid: str = "",
    expected_provider: str = "",
) -> dict[str, object]:
    value = _saas_funcs().get_saas_user_config_value_by_bid(app, integration_bid)
    if value is None:
        raise_param_error("integration_bid")
    record = parse_json_object(value)
    if expected_provider and record.get("provider") != expected_provider:
        raise_param_error("provider")
    if (
        expected_creator_bid
        and _config_owner_bid(integration_bid) != expected_creator_bid
    ):
        raise_error("server.shifu.noPermission")
    return record


def _save_integration_record(app: Flask, record: dict[str, object]) -> None:
    _saas_funcs().update_saas_user_config_version(
        app,
        config_bid=str(record["integration_bid"]),
        value=_dump_json(record),
        is_encrypted=True,
    )


def _activate_provider_config(
    app: Flask, creator_bid: str, provider: str, record: dict[str, object]
) -> None:
    funcs = _saas_funcs()
    for section, encrypted in (("public", 0), ("secret", 1)):
        source = dict(record.get(f"{section}_config") or {})
        for source_key, config_key in _PROVIDER_CONFIG_KEYS[provider][section].items():
            if source_key not in source:
                funcs.soft_delete_saas_user_config(app, creator_bid, config_key)
                continue
            value = _coerce_provider_config_value(
                provider, source_key, source[source_key]
            )
            if isinstance(value, bool):
                value = "true" if value else "false"
            funcs.create_or_update_saas_user_config(
                app,
                funcs.SaasUserConfigCreateDTO(
                    user_bid=creator_bid,
                    key=config_key,
                    value=str(value),
                    is_encrypted=encrypted,
                    remark=f"Active {provider} course-owner config",
                ),
            )
    if provider in NATIVE_PAYMENT_PROVIDERS:
        callback_url = _build_scoped_webhook_url(
            provider, str(record.get("callback_token") or "")
        )
        if callback_url:
            callback_key = (
                "ALIPAY_WEBHOOK_URL"
                if provider == ALIPAY_PROVIDER
                else "WECHATPAY_WEBHOOK_URL"
            )
            funcs.create_or_update_saas_user_config(
                app,
                funcs.SaasUserConfigCreateDTO(
                    user_bid=creator_bid,
                    key=callback_key,
                    value=callback_url,
                    is_encrypted=0,
                    remark=f"Active {provider} webhook URL",
                ),
            )


def _probe_provider_credentials(
    app: Flask,
    provider: str,
    public_config: dict[str, object],
    secret_config: dict[str, object],
) -> None:
    """Validate credentials before promoting an integration to active use."""
    if provider == STRIPE_PROVIDER:
        _probe_stripe_credentials(app, public_config, secret_config)
        return
    if provider == ALIPAY_PROVIDER:
        private_key = _parse_pem_private_key(secret_config.get("app_private_key"))
        if not isinstance(private_key, rsa.RSAPrivateKey):
            error_message = "Alipay private key must be an RSA private key"
            raise ValueError(error_message)
        public_key = _parse_pem_public_key(secret_config.get("alipay_public_key"))
        if not isinstance(public_key, rsa.RSAPublicKey):
            error_message = "Alipay public key must be an RSA public key"
            raise ValueError(error_message)
        return
    if provider == WECHATPAY_PROVIDER:
        api_v3_key = str(secret_config.get("api_v3_key") or "").strip()
        if len(api_v3_key.encode("utf-8")) != 32:
            error_message = "WeChat Pay API v3 key must be 32 bytes"
            raise ValueError(error_message)
        merchant_private_key = _parse_pem_private_key(secret_config.get("private_key"))
        if not isinstance(merchant_private_key, rsa.RSAPrivateKey):
            error_message = "WeChat Pay private key must be an RSA private key"
            raise ValueError(error_message)
        platform_cert = str(secret_config.get("platform_cert") or "").strip()
        public_key_id = str(public_config.get("public_key_id") or "").strip()
        public_key = str(secret_config.get("public_key") or "").strip()
        if not platform_cert and not (public_key_id and public_key):
            error_message = (
                "WeChat Pay requires either platform_cert or both "
                "public_key_id and public_key"
            )
            raise ValueError(error_message)
        if bool(public_key_id) != bool(public_key):
            error_message = (
                "WeChat Pay public_key_id and public_key must be configured together"
            )
            raise ValueError(error_message)
        if public_key_id and not public_key_id.startswith(
            _WECHATPAY_PUBLIC_KEY_ID_PREFIX
        ):
            error_message = (
                f"WeChat Pay public_key_id must start with "
                f"{_WECHATPAY_PUBLIC_KEY_ID_PREFIX}"
            )
            raise ValueError(error_message)
        if platform_cert:
            cert = _parse_x509_certificate(platform_cert)
            if not isinstance(cert.public_key(), rsa.RSAPublicKey):
                error_message = (
                    "WeChat Pay platform certificate must use an RSA public key"
                )
                raise ValueError(error_message)
        if public_key:
            verification_key = _parse_pem_public_key(public_key)
            if not isinstance(verification_key, rsa.RSAPublicKey):
                error_message = "WeChat Pay public key must be an RSA public key"
                raise ValueError(error_message)
        return
    if provider == "wechat_oauth":
        return
    message = f"Unsupported integration provider: {provider}"
    raise ValueError(message)


def _probe_stripe_credentials(
    app: Flask,
    public_config: dict[str, object],
    secret_config: dict[str, object],
) -> None:
    publishable_key = str(public_config.get("publishable_key") or "").strip()
    secret_key = str(secret_config.get("secret_key") or "").strip()
    webhook_secret = str(secret_config.get("webhook_secret") or "").strip()
    if not publishable_key.startswith(("pk_live_", "pk_test_")):
        message = "Stripe publishable key must start with pk_live_ or pk_test_"
        raise ValueError(message)
    if not secret_key.startswith(("sk_live_", "sk_test_")):
        message = "Stripe secret key must start with sk_live_ or sk_test_"
        raise ValueError(message)
    if not webhook_secret.startswith("whsec_"):
        message = "Stripe webhook secret must start with whsec_"
        raise ValueError(message)
    if app.config.get("TESTING"):
        return
    try:
        import stripe  # type: ignore[import-untyped]

        request_options: dict[str, Any] = {"api_key": secret_key}
        api_version = str(public_config.get("api_version") or "").strip()
        if api_version:
            request_options["stripe_version"] = api_version
        stripe.Account.retrieve(**request_options)
    except Exception as exc:
        message = "Stripe credentials could not be verified"
        raise ValueError(message) from exc


def _parse_pem_private_key(value: object) -> object:
    text = _normalize_escaped_newlines(value)
    if "-----BEGIN" in text:
        try:
            return serialization.load_pem_private_key(
                text.encode("utf-8"), password=None
            )
        except (TypeError, ValueError) as exc:
            message = "Private key is not a valid PEM key"
            raise ValueError(message) from exc

    last_error: Exception | None = None
    for label in ("PRIVATE KEY", "RSA PRIVATE KEY"):
        pem = _normalize_pem(text, label)
        try:
            return serialization.load_pem_private_key(pem, password=None)
        except (TypeError, ValueError) as exc:
            last_error = exc
    message = "Private key is not a valid PEM key"
    raise ValueError(message) from last_error


def _parse_pem_public_key(value: object) -> object:
    pem = _normalize_pem(value, "PUBLIC KEY")
    try:
        return serialization.load_pem_public_key(pem)
    except (TypeError, ValueError) as exc:
        message = "Public key is not a valid PEM key"
        raise ValueError(message) from exc


def _parse_x509_certificate(value: object) -> x509.Certificate:
    pem = _normalize_pem(value, "CERTIFICATE")
    try:
        return x509.load_pem_x509_certificate(pem)
    except ValueError as exc:
        message = "Certificate is not a valid PEM certificate"
        raise ValueError(message) from exc


def _normalize_escaped_newlines(value: object) -> str:
    text = str(value or "").strip()
    if "\\n" in text and "\n" not in text:
        return text.replace("\\n", "\n")
    return text


def _normalize_pem(value: object, label: str) -> bytes:
    text = _normalize_escaped_newlines(value)
    if not text:
        message = f"{label.title()} is required"
        raise ValueError(message)
    if "-----BEGIN" in text:
        return text.encode("utf-8")
    compact = "".join(text.split())
    try:
        base64.b64decode(compact, validate=True)
    except binascii.Error as exc:
        message = f"{label.title()} is not valid PEM or base64"
        raise ValueError(message) from exc
    lines = "\n".join(compact[i : i + 64] for i in range(0, len(compact), 64))
    return f"-----BEGIN {label}-----\n{lines}\n-----END {label}-----\n".encode("ascii")


def _strip_pem_headers(pem_text: str) -> str:
    return "".join(
        line.strip()
        for line in pem_text.splitlines()
        if line.strip() and not line.strip().startswith("-----")
    )


def _coerce_provider_config_value(
    provider: str, source_key: str, value: object
) -> object:
    if provider == ALIPAY_PROVIDER and source_key == "app_private_key":
        try:
            key = _parse_pem_private_key(value)
        except ValueError:
            return value
        if not isinstance(key, rsa.RSAPrivateKey):
            return value
        pkcs1_pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        ).decode("ascii")
        return _strip_pem_headers(pkcs1_pem)

    if provider == ALIPAY_PROVIDER and source_key == "alipay_public_key":
        try:
            key = _parse_pem_public_key(value)
        except ValueError:
            return value
        if not isinstance(key, rsa.RSAPublicKey):
            return value
        spki_pem = key.public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode("ascii")
        return _strip_pem_headers(spki_pem)

    if provider == WECHATPAY_PROVIDER and source_key in {
        "private_key",
        "platform_cert",
        "public_key",
    }:
        try:
            if source_key == "private_key":
                key = _parse_pem_private_key(value)
                return key.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                ).decode("ascii")
            if source_key == "platform_cert":
                cert = _parse_x509_certificate(value)
                return cert.public_bytes(serialization.Encoding.PEM).decode("ascii")
            key = _parse_pem_public_key(value)
            return key.public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            ).decode("ascii")
        except ValueError:
            return value

    return value


def _config_owner_bid(integration_bid: str) -> str:
    model = _saas_model()
    row = model.query.filter(
        model.config_bid == integration_bid,
        model.deleted == 0,
    ).first()
    return str(getattr(row, "user_bid", "") or "")


def _build_callback_token(app: Flask, integration_bid: str) -> str:
    key = _require_creator_integration_secret_key(app)
    digest = hmac.new(
        key.encode(), integration_bid.encode(), hashlib.sha256
    ).hexdigest()
    return f"{integration_bid}.{digest}"


def _require_creator_integration_secret_key(app: Flask) -> str:
    key = str(app.config.get("CREATOR_INTEGRATION_ENCRYPTION_KEY") or "").strip()
    if not key:
        message = "CREATOR_INTEGRATION_ENCRYPTION_KEY must be configured"
        raise RuntimeError(message)
    try:
        Fernet(key.encode("ascii"))
    except (ValueError, TypeError) as exc:
        message = "CREATOR_INTEGRATION_ENCRYPTION_KEY is invalid"
        raise RuntimeError(message) from exc
    return key


def _verify_callback_token(app: Flask, token: str) -> str:
    integration_bid, separator, _signature = str(token or "").partition(".")
    if (
        not separator
        or not integration_bid
        or not hmac.compare_digest(_build_callback_token(app, integration_bid), token)
    ):
        raise_error("server.shifu.noPermission")
    return integration_bid


def _normalize_provider(value: object) -> str:
    provider = normalize_bid(value).lower()
    if provider not in INTEGRATION_PROVIDERS:
        raise_param_error("provider")
    return provider


def _normalize_config(provider: str, value: object, secret: bool) -> dict[str, object]:
    if not isinstance(value, dict):
        raise_param_error("secret_config" if secret else "public_config")
    public_fields, secret_fields = _PROVIDER_FIELDS[provider]
    allowed = (
        secret_fields | _OPTIONAL_SECRET_FIELDS.get(provider, set())
        if secret
        else public_fields | _OPTIONAL_PUBLIC_FIELDS.get(provider, set())
    )
    if set(value) - allowed:
        raise_param_error("secret_config" if secret else "public_config")
    return {
        str(key): item.strip() if isinstance(item, str) else item
        for key, item in value.items()
        if item is not None and item != ""
    }


def _normalize_cleared_secret_fields(provider: str, value: object) -> set[str]:
    if value is None:
        return set()
    if not isinstance(value, list):
        raise_param_error("clear_secret_fields")
    allowed = _OPTIONAL_SECRET_FIELDS.get(provider, set())
    cleared: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            raise_param_error("clear_secret_fields")
        key = item.strip()
        if not key:
            continue
        if key not in allowed:
            raise_param_error("clear_secret_fields")
        cleared.add(key)
    return cleared


def _validate_required_config(
    provider: str, public_config: dict[str, object], secret_config: dict[str, object]
) -> None:
    public_fields, secret_fields = _PROVIDER_FIELDS[provider]
    missing = sorted(
        {key for key in public_fields if not public_config.get(key)}
        | {key for key in secret_fields if not secret_config.get(key)}
    )
    if provider == WECHATPAY_PROVIDER:
        has_platform_cert = bool(secret_config.get("platform_cert"))
        has_public_key_id = bool(public_config.get("public_key_id"))
        has_public_key = bool(secret_config.get("public_key"))
        if has_public_key_id and not has_public_key:
            missing = sorted({*missing, "public_key"})
        elif has_public_key and not has_public_key_id:
            missing = sorted({*missing, "public_key_id"})
        elif not has_platform_cert and not (has_public_key_id and has_public_key):
            missing = sorted({*missing, "platform_cert"})
    if missing:
        raise ValueError("Missing required configuration: " + ", ".join(missing))


def _require_capability(
    granted: bool,
    *,
    allow_when_customization_disabled: bool = False,
) -> None:
    if (
        not allow_when_customization_disabled and not is_creator_customization_enabled()
    ) or not granted:
        raise_error("server.shifu.noPermission")


def _normalize_logo_url(value: object, field: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    parsed = urlsplit(raw)
    path = parsed.path
    suffix = "." + path.rsplit(".", 1)[-1].lower() if "." in path else ""
    storage_hosts = {
        parsed_config.hostname.lower()
        for config_key in (
            "ALIBABA_CLOUD_OSS_BASE_URL",
            "ALIBABA_CLOUD_OSS_COURSES_URL",
        )
        if (parsed_config := urlsplit(str(get_config(config_key, "") or ""))).hostname
    }
    is_managed_host = bool(parsed.hostname and parsed.hostname.lower() in storage_hosts)
    is_local_storage = not parsed.netloc and path.startswith(
        ("/storage/", "/api/storage/")
    )
    allowed_suffixes = (
        _FAVICON_CONTENT_TYPES if field == "favicon_url" else _LOGO_CONTENT_TYPES
    )
    if suffix not in allowed_suffixes or not (is_managed_host or is_local_storage):
        raise_param_error(field)
    return raw


def _normalize_home_url(value: object) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    if len(raw) > _HOME_URL_MAX_LENGTH:
        raise_param_error("home_url")
    parsed = urlsplit(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise_param_error("home_url")
    return raw


def _normalize_home_url_lenient(value: object) -> str:
    """Draft-side variant: drop invalid values instead of raising, so the admin draft autosave never fails on a partially typed URL."""
    try:
        return _normalize_home_url(value)
    except AppError:
        return ""


def _entitlement_home_url(entitlement_state: object) -> str:
    feature_values = entitlement_state.feature_payload.to_metadata_json()
    branding_payload = feature_values.get("branding")
    if not isinstance(branding_payload, dict):
        branding_payload = {}
    return str(feature_values.get("home_url") or branding_payload.get("home_url") or "")


def _detect_logo_content_type(content: bytes) -> str:
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    if content.startswith(b"\x00\x00\x01\x00"):
        return "image/x-icon"
    return ""


def _build_favicon_bytes(content: bytes) -> bytes:
    """Convert an uploaded raster logo into a multi-size ICO favicon."""
    try:
        with Image.open(BytesIO(content)) as image:
            if image.width * image.height > _LOGO_MAX_PIXELS:
                raise_param_error("file")
            normalized_image = ImageOps.exif_transpose(image).convert("RGBA")
            side = max(normalized_image.size)
            canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
            canvas.paste(
                normalized_image,
                (
                    (side - normalized_image.width) // 2,
                    (side - normalized_image.height) // 2,
                ),
            )
            canvas = canvas.resize(
                (_FAVICON_CANVAS_SIZE, _FAVICON_CANVAS_SIZE),
                Image.LANCZOS,
            )
            output = BytesIO()
            canvas.save(output, format="ICO", sizes=_FAVICON_SIZES)
            return output.getvalue()
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError):
        raise_param_error("file")


def _validate_ico_bytes(content: bytes) -> None:
    """Ensure an uploaded .ico actually decodes as an ICO before storing it."""
    try:
        with Image.open(BytesIO(content), formats=["ICO"]) as image:
            if image.width * image.height > _LOGO_MAX_PIXELS:
                raise_param_error("file")
            image.load()
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError):
        raise_param_error("file")


def _read_validated_brand_image(
    file: FileStorage, target: str
) -> tuple[bytes, str, str]:
    """Validate an uploaded brand asset and return (bytes, suffix, content type).

    Favicon uploads accept the regular raster formats plus .ico; raster input
    is converted into a real multi-size ICO so operators can upload a PNG.
    """
    filename = str(file.filename or "").strip()
    suffix = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    content_types = (
        _FAVICON_CONTENT_TYPES if target == "favicon" else _LOGO_CONTENT_TYPES
    )
    expected_content_type = content_types.get(suffix)
    content = file.stream.read(_LOGO_MAX_BYTES + 1)
    if (
        expected_content_type is None
        or not content
        or len(content) > _LOGO_MAX_BYTES
        or _detect_logo_content_type(content) != expected_content_type
    ):
        raise_param_error("file")
    if target == "favicon":
        if suffix != ".ico":
            content = _build_favicon_bytes(content)
        else:
            _validate_ico_bytes(content)
        return content, ".ico", "image/x-icon"
    return (
        _normalize_logo_image(content, suffix=suffix, target=target),
        suffix,
        expected_content_type,
    )


def _normalize_logo_target(value: object) -> str:
    normalized = str(value or "wide").strip().lower()
    if normalized not in _LOGO_VARIANTS:
        raise_param_error("target")
    return normalized


def _normalize_logo_image(content: bytes, *, suffix: str, target: str) -> bytes:
    try:
        with Image.open(BytesIO(content)) as image:
            if image.width * image.height > _LOGO_MAX_PIXELS:
                raise_param_error("file")
            normalized_image = ImageOps.exif_transpose(image)
            if target == "square":
                rendered = _contain_logo_without_upscale(
                    normalized_image,
                    _LOGO_SQUARE_MAX_SIZE,
                )
                canvas_size = (
                    min(_LOGO_SQUARE_MAX_SIZE[0], max(rendered.width, rendered.height)),
                    min(_LOGO_SQUARE_MAX_SIZE[1], max(rendered.width, rendered.height)),
                )
                canvas = _create_logo_canvas(
                    size=canvas_size,
                    suffix=suffix,
                    source_mode=rendered.mode,
                )
                offset = (
                    (canvas_size[0] - rendered.width) // 2,
                    (canvas_size[1] - rendered.height) // 2,
                )
                _paste_logo(canvas, rendered, offset)
                return _save_logo_image(canvas, suffix=suffix)

            rendered = _contain_logo_without_upscale(
                normalized_image,
                _LOGO_WIDE_MAX_SIZE,
            )
            return _save_logo_image(rendered, suffix=suffix)
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError):
        raise_param_error("file")


def _contain_logo_without_upscale(
    image: Image.Image,
    size: tuple[int, int],
) -> Image.Image:
    rendered = image.copy()
    if rendered.width > size[0] or rendered.height > size[1]:
        rendered.thumbnail(size, Image.Resampling.LANCZOS)
    return rendered


def _create_logo_canvas(
    *,
    size: tuple[int, int],
    suffix: str,
    source_mode: str,
) -> Image.Image:
    if suffix in {".jpg", ".jpeg"}:
        return Image.new("RGB", size, (255, 255, 255))
    if "A" in source_mode:
        return Image.new("RGBA", size, (255, 255, 255, 0))
    return Image.new("RGB", size, (255, 255, 255))


def _paste_logo(
    canvas: Image.Image,
    rendered: Image.Image,
    offset: tuple[int, int],
) -> None:
    if "A" in rendered.getbands():
        canvas.paste(rendered, offset, rendered)
        return
    canvas.paste(rendered, offset)


def _save_logo_image(image: Image.Image, *, suffix: str) -> bytes:
    output = BytesIO()
    save_kwargs: dict[str, Any] = {}
    if suffix == ".webp":
        save_format = "WEBP"
    elif suffix in {".jpg", ".jpeg"}:
        save_format = "JPEG"
        if image.mode not in {"RGB", "L"}:
            image = image.convert("RGB")
        save_kwargs["quality"] = 95
    else:
        save_format = "PNG"
        if image.mode not in {"RGB", "RGBA", "L"}:
            image = image.convert("RGBA")
    image.save(output, format=save_format, **save_kwargs)
    return output.getvalue()


def _saas_funcs(*, required: bool = True) -> object | None:
    try:
        module = import_module(
            "flaskr.plugins.ai_shifu_saas_plugin.src.service.config.funcs"
        )
    except ModuleNotFoundError as exc:
        if not str(exc.name or "").startswith("flaskr.plugins.ai_shifu_saas_plugin"):
            raise
        if required:
            message = "SaaS config plugin is not installed"
            raise RuntimeError(message) from exc
        return None
    # The plugin ships with the image even on deployments that never
    # configure its dedicated database. Plugin initialization then leaves
    # SAAS_PLUGIN_ENABLED false and its DB bind points at an unreachable
    # default host, so treat "installed but not enabled" the same as "not
    # installed" and let callers fall back to entitlement-backed storage.
    if has_app_context() and not current_app.config.get("SAAS_PLUGIN_ENABLED"):
        if required:
            message = "SaaS config plugin is not enabled"
            raise RuntimeError(message)
        return None
    return module


def _saas_model() -> type[_SaasUserConfigModel]:
    return import_module(
        "flaskr.plugins.ai_shifu_saas_plugin.src.service.config.models"
    ).SaasUserConfig


def _dump_json(value: dict[str, object]) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _to_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _admin_draft_contact_digest(creator_mobile: str) -> str:
    """Digest the contact identifier an unsaved draft is keyed by.

    Emails are lowercased first so a draft stored as ``A@x.com`` is still found
    when the dialog is reopened with ``a@x.com``. Phone numbers keep their raw
    trimmed form so drafts written before email support remain reachable.
    """
    normalized_creator_contact = str(creator_mobile or "").strip()
    if not normalized_creator_contact:
        raise_param_error("creator_mobile")
    contact_type = resolve_contact_type(normalized_creator_contact)
    if contact_type == CONTACT_TYPE_EMAIL:
        normalized_creator_contact = normalize_contact_identifier(
            normalized_creator_contact, contact_type
        )
    return hashlib.sha256(normalized_creator_contact.encode("utf-8")).hexdigest()


def _admin_draft_owner_bid(*, creator_bid: str = "", creator_mobile: str = "") -> str:
    normalized_creator_bid = normalize_bid(creator_bid)
    if normalized_creator_bid:
        return f"billing-admin-draft:creator:{normalized_creator_bid}"

    contact_digest = _admin_draft_contact_digest(creator_mobile)
    return f"billing-admin-draft:mobile:{contact_digest}"


def _admin_draft_storage_identity(
    *, creator_bid: str = "", creator_mobile: str = ""
) -> tuple[str, str]:
    normalized_creator_bid = normalize_bid(creator_bid)
    if normalized_creator_bid:
        return normalized_creator_bid, f"{ADMIN_DRAFT_KEY}.CREATOR"

    contact_digest = _admin_draft_contact_digest(creator_mobile)
    return contact_digest[:36], f"{ADMIN_DRAFT_KEY}.MOBILE"


def _empty_admin_creator_customization_draft(
    *, creator_mobile: str = ""
) -> dict[str, object]:
    return {
        "creator_mobile": str(creator_mobile or "").strip(),
        "branding_enabled": False,
        "custom_domain_enabled": False,
        "custom_wechat_enabled": False,
        "custom_payment_enabled": False,
        "config_status": "pending",
        "note": "",
        "branding": {
            "logo_wide_url": "",
            "logo_square_url": "",
            "favicon_url": "",
            "home_url": "",
        },
        "domain": {
            "host": "",
        },
        "integrations": {
            provider: {"public_config": {}, "secret_config": {}}
            for provider in INTEGRATION_PROVIDERS
        },
    }


def _normalize_admin_creator_customization_draft(
    payload: dict[str, object],
    *,
    creator_mobile: str = "",
) -> dict[str, object]:
    base = _empty_admin_creator_customization_draft(creator_mobile=creator_mobile)
    result = dict(base)
    result["creator_mobile"] = str(
        payload.get("creator_mobile") or creator_mobile or ""
    ).strip()
    for key in (
        "branding_enabled",
        "custom_domain_enabled",
        "custom_wechat_enabled",
        "custom_payment_enabled",
    ):
        result[key] = _to_bool(payload.get(key))

    config_status = str(payload.get("config_status") or "pending").strip().lower()
    result["config_status"] = (
        config_status
        if config_status in {"pending", "in_progress", "completed", "exception"}
        else "pending"
    )
    result["note"] = str(payload.get("note") or "")[:500]

    branding_payload = payload.get("branding")
    if isinstance(branding_payload, dict):
        result["branding"] = {
            "logo_wide_url": _normalize_logo_url(
                branding_payload.get("logo_wide_url"), "logo_wide_url"
            )
            if branding_payload.get("logo_wide_url")
            else "",
            "logo_square_url": _normalize_logo_url(
                branding_payload.get("logo_square_url"), "logo_square_url"
            )
            if branding_payload.get("logo_square_url")
            else "",
            "favicon_url": _normalize_logo_url(
                branding_payload.get("favicon_url"), "favicon_url"
            )
            if branding_payload.get("favicon_url")
            else "",
            "home_url": _normalize_home_url_lenient(branding_payload.get("home_url")),
        }

    domain_payload = payload.get("domain")
    if isinstance(domain_payload, dict):
        result["domain"] = {"host": str(domain_payload.get("host") or "").strip()}

    integrations_payload = payload.get("integrations")
    if isinstance(integrations_payload, dict):
        normalized_integrations = {}
        for provider in INTEGRATION_PROVIDERS:
            provider_payload = integrations_payload.get(provider)
            if isinstance(provider_payload, dict):
                cleared_secret_fields = sorted(
                    _normalize_cleared_secret_fields(
                        provider, provider_payload.get("cleared_secret_fields")
                    )
                )
                normalized_entry: dict[str, object] = {
                    "public_config": _normalize_config(
                        provider, provider_payload.get("public_config"), secret=False
                    ),
                    "secret_config": _normalize_config(
                        provider, provider_payload.get("secret_config"), secret=True
                    ),
                }
                if cleared_secret_fields:
                    normalized_entry["cleared_secret_fields"] = cleared_secret_fields
                normalized_integrations[provider] = normalized_entry
            else:
                normalized_integrations[provider] = {
                    "public_config": {},
                    "secret_config": {},
                }
        result["integrations"] = normalized_integrations

    return result
