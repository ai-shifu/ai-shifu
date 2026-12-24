"""Expose config HTTP routes."""

from flask import Flask, Response, request

from flaskr.api.llm.learner_images import learner_image_storage_prefixes
from flaskr.common.config import ENV_VARS, get_course_upload_max_bytes
from flaskr.common.public_urls import build_google_oauth_callback_url
from flaskr.common.shifu_context import (
    get_shifu_context_snapshot,
    get_shifu_creator_bid,
    with_shifu_context,
)
from flaskr.service.billing.customization import (
    build_customization_capabilities,
    is_creator_customization_enabled,
    resolve_creator_public_integrations,
)
from flaskr.service.billing.dtos import (
    RuntimeConfigDTO,
    RuntimeLegalUrlsDTO,
    RuntimeLocalizedUrlDTO,
)
from flaskr.service.billing.primitives import (
    get_billing_credit_precision,
    is_billing_enabled,
)
from flaskr.service.billing.runtime_config import (
    build_default_runtime_billing_context,
    build_runtime_billing_context,
)
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.service.common.payment_channels import (
    enabled_payment_provider_list,
)
from flaskr.service.config.funcs import get_config

from .common import bypass_token_validation, make_common_response


def _to_bool(value: object, default: object = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    value_str = str(value).strip().lower()
    if value_str in {"true", "1", "yes", "y", "on"}:
        return True
    if value_str in {"false", "0", "no", "n", "off"}:
        return False
    return default


def _to_list(value: object, default: object = None) -> list[str]:
    default = default or []
    if value is None:
        return default
    if isinstance(value, (list, tuple)):
        return list(value)
    if isinstance(value, str):
        items = [item.strip() for item in value.split(",") if item.strip()]
        return items or default
    return default


def _to_int(value: object, default: int = 0) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _extract_request_host() -> str:
    forwarded_host = str(request.headers.get("X-Forwarded-Host", "") or "").strip()
    if forwarded_host:
        return forwarded_host.split(",", 1)[0].strip()
    return str(request.host or "").strip()


def register_config_handler(app: Flask, path_prefix: str) -> Flask:
    """Register the config routes on the Flask application."""

    @app.route(path_prefix + "/runtime-config", methods=["GET"])
    @bypass_token_validation
    @with_shifu_context()
    def get_runtime_config() -> Response:
        # Course/account context selects commercial capabilities. Site branding
        # is selected independently from the effective request domain.
        explicit_creator_bid = str(request.args.get("creator_bid", "") or "").strip()
        # A validated course/domain owner cannot be overridden by a caller's
        # legacy account selector. Authoritative order ownership is unchanged.
        context_creator_bid = str(get_shifu_creator_bid() or "").strip()
        shifu_bid = str(get_shifu_context_snapshot().get("shifu_bid") or "")
        course_creator_bid = context_creator_bid if shifu_bid else ""
        creator_bid = context_creator_bid or explicit_creator_bid
        request_host = _extract_request_host()
        legal_urls = RuntimeLegalUrlsDTO(
            agreement=RuntimeLocalizedUrlDTO(
                **{
                    "zh-CN": get_config("LEGAL_AGREEMENT_URL_ZH_CN", "") or "",
                    "en-US": get_config("LEGAL_AGREEMENT_URL_EN_US", "") or "",
                    "de-DE": get_config("LEGAL_AGREEMENT_URL_DE_DE", "") or "",
                    "es-ES": get_config("LEGAL_AGREEMENT_URL_ES_ES", "") or "",
                    "fr-FR": get_config("LEGAL_AGREEMENT_URL_FR_FR", "") or "",
                    "ar-SA": get_config("LEGAL_AGREEMENT_URL_AR_SA", "") or "",
                    "th-TH": get_config("LEGAL_AGREEMENT_URL_TH_TH", "") or "",
                    "ur-PK": get_config("LEGAL_AGREEMENT_URL_UR_PK", "") or "",
                }
            ),
            privacy=RuntimeLocalizedUrlDTO(
                **{
                    "zh-CN": get_config("LEGAL_PRIVACY_URL_ZH_CN", "") or "",
                    "en-US": get_config("LEGAL_PRIVACY_URL_EN_US", "") or "",
                    "de-DE": get_config("LEGAL_PRIVACY_URL_DE_DE", "") or "",
                    "es-ES": get_config("LEGAL_PRIVACY_URL_ES_ES", "") or "",
                    "fr-FR": get_config("LEGAL_PRIVACY_URL_FR_FR", "") or "",
                    "ar-SA": get_config("LEGAL_PRIVACY_URL_AR_SA", "") or "",
                    "th-TH": get_config("LEGAL_PRIVACY_URL_TH_TH", "") or "",
                    "ur-PK": get_config("LEGAL_PRIVACY_URL_UR_PK", "") or "",
                }
            ),
        )
        runtime_billing = None
        billing_enabled = is_billing_enabled()
        if billing_enabled:
            try:
                runtime_billing = build_runtime_billing_context(
                    app,
                    creator_bid=creator_bid,
                    request_host=request_host,
                    course_creator_bid=course_creator_bid,
                    shifu_bid=shifu_bid,
                )
            except Exception as exc:
                if (
                    isinstance(exc, AppError)
                    and exc.code == ERROR_CODE["server.shifu.shifuNotFound"]
                ):
                    raise
                # Runtime config is a shared bootstrap dependency. Fall back
                # to a stable empty billing payload instead of failing the
                # whole endpoint when billing data is unavailable.
                app.logger.exception(
                    "Failed to build billing runtime config; using default payload "
                    "creator_bid=%s request_host=%s",
                    creator_bid or "-",
                    request_host or "-",
                )

        if runtime_billing is None:
            runtime_billing = build_default_runtime_billing_context(
                creator_bid=creator_bid,
                request_host=request_host,
            )

        domain_owner_bid = str(
            getattr(runtime_billing.domain, "creator_bid", None) or ""
        ).strip()
        is_custom_domain = bool(
            getattr(runtime_billing.domain, "is_custom_domain", False)
        )

        branding = runtime_billing.branding
        logo_wide_url = branding.logo_wide_url or get_config("LOGO_WIDE_URL", "")
        logo_square_url = branding.logo_square_url or get_config("LOGO_SQUARE_URL", "")
        favicon_url = branding.favicon_url or get_config("FAVICON_URL", "")
        home_url = branding.home_url or get_config(
            "HOME_URL", ENV_VARS["HOME_URL"].default
        )
        contact_us_url = branding.contact_us_url or get_config("CONTACT_US_URL", "")
        official_site_url = get_config("OFFICIAL_SITE_URL", "")

        resolved_creator_bid = course_creator_bid or domain_owner_bid or creator_bid
        customization_capabilities = build_customization_capabilities(
            runtime_billing.entitlements
        )
        public_integrations = {}
        if resolved_creator_bid and is_creator_customization_enabled():
            try:
                public_integrations = resolve_creator_public_integrations(
                    resolved_creator_bid
                )
            except Exception:
                app.logger.exception(
                    "Failed to resolve creator public integrations; creator_bid=%s",
                    resolved_creator_bid,
                )

        custom_wechat_enabled = customization_capabilities.get("custom_wechat", False)
        custom_payment_enabled = customization_capabilities.get("custom_payment", False)
        custom_wechat = (
            public_integrations.get("wechat_oauth", {}) if custom_wechat_enabled else {}
        )
        custom_payment_channels = (
            [
                provider
                for provider in ("stripe", "alipay", "wechatpay")
                if provider in public_integrations
            ]
            if custom_payment_enabled
            else []
        )
        # Custom domains are not registered in the WeChat Official Account
        # console, so the OAuth redirect would fail with error 10003. Likewise,
        # a creator using custom WeChat Pay without a matching custom WeChat
        # OAuth app cannot use platform-issued openids for JSAPI charges.
        # Disable the WeChat code flow (and hide the app id) in both cases;
        # phone login works without an openid.
        custom_wechat_app_id = str(custom_wechat.get("app_id") or "").strip()
        custom_wechatpay_app_id = (
            str(public_integrations.get("wechatpay", {}).get("app_id") or "").strip()
            if custom_payment_enabled
            else ""
        )
        custom_wechatpay_without_matching_oauth = (
            custom_payment_enabled
            and "wechatpay" in custom_payment_channels
            and (
                not custom_wechat_app_id
                or (
                    bool(custom_wechatpay_app_id)
                    and custom_wechat_app_id != custom_wechatpay_app_id
                )
            )
        )
        if is_custom_domain or custom_wechatpay_without_matching_oauth:
            wechat_app_id = ""
        else:
            wechat_app_id = custom_wechat_app_id or get_config("WECHAT_APP_ID", "")
        payment_channels = (
            custom_payment_channels
            if custom_payment_enabled
            else enabled_payment_provider_list()
        )
        stripe_publishable_key = (
            str(public_integrations.get("stripe", {}).get("publishable_key") or "")
            if custom_payment_enabled
            else ""
        ) or get_config("STRIPE_PUBLISHABLE_KEY", "")

        config = RuntimeConfigDTO(
            wechat_app_id=wechat_app_id,
            course_upload_max_bytes=get_course_upload_max_bytes(app),
            learner_image_storage_prefixes=learner_image_storage_prefixes(),
            enable_wechat_code=bool(wechat_app_id),
            billing_enabled=billing_enabled,
            billing_credit_precision=get_billing_credit_precision(),
            stripe_publishable_key=stripe_publishable_key,
            stripe_enabled=(
                "stripe" in custom_payment_channels
                if custom_payment_enabled
                else _to_bool(
                    get_config("STRIPE_ENABLED", default=False), default=False
                )
            ),
            payment_channels=payment_channels,
            pay_order_expire_seconds=_to_int(
                get_config("PAY_ORDER_EXPIRE_TIME", 600),
                600,
            ),
            always_show_lesson_tree=_to_bool(
                get_config("UI_ALWAYS_SHOW_LESSON_TREE", default=False),
                default=False,
            ),
            logo_wide_url=logo_wide_url,
            logo_square_url=logo_square_url,
            favicon_url=favicon_url,
            umami_script_src=get_config(
                "ANALYTICS_UMAMI_SCRIPT",
                "",
            ),
            umami_website_id=get_config(
                "ANALYTICS_UMAMI_SITE_ID",
                "",
            ),
            enable_eruda=_to_bool(
                get_config("DEBUG_ERUDA_ENABLED", default=False),
                default=False,
            ),
            login_methods_enabled=_to_list(
                get_config("LOGIN_METHODS_ENABLED", "phone"),
                ["phone"],
            ),
            default_login_method=get_config("DEFAULT_LOGIN_METHOD", "phone"),
            google_oauth_redirect=build_google_oauth_callback_url(),
            home_url=home_url,
            contact_us_url=contact_us_url,
            official_site_url=official_site_url,
            currency_symbol=get_config("CURRENCY_SYMBOL", "¥"),
            default_course_price=float(get_config("DEFAULT_SHIFU_PRICE", 0.5)),
            minimum_paid_course_price=float(get_config("MIN_SHIFU_PRICE", 0.5)),
            legal_urls=legal_urls,
            entitlements=runtime_billing.entitlements,
            branding=runtime_billing.branding,
            domain=runtime_billing.domain,
            customization_capabilities=customization_capabilities,
            payment_configuration_ready=(
                custom_payment_enabled and bool(custom_payment_channels)
            ),
        )
        return make_common_response(config)

    return app
