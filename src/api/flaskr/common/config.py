"""Load application configuration from defaults and the environment."""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING, Any

from flask import Config as FlaskConfig
from flask import Flask

from flaskr.common.client_ip import validate_trusted_proxy_cidrs

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence


class EnvironmentConfigError(Exception):
    """Exception raised for environment configuration errors."""


MAX_COURSE_PRICE = Decimal("99999999.99")


def parse_nonnegative_cent_amount(value: object) -> Decimal:
    """Parse an amount that fits the course-price DECIMAL(10, 2) columns."""
    try:
        amount = Decimal(str(value))
        cent_amount = amount.quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError) as exc:
        message = "must be a finite nonnegative amount with at most two decimals"
        raise ValueError(message) from exc
    if (
        not amount.is_finite()
        or amount < 0
        or amount > MAX_COURSE_PRICE
        or amount != cent_amount
    ):
        message = "must be a finite nonnegative amount with at most two decimals"
        raise ValueError(message)
    return cent_amount


def _is_valid_nonnegative_cent_amount(value: object) -> bool:
    try:
        parse_nonnegative_cent_amount(value)
    except ValueError:
        return False
    return True


@dataclass
class EnvVar:
    """Environment variable definition with metadata."""

    name: str
    required: bool = False  # Whether variable must be explicitly set in environment
    default: Any = None  # Default value if not set (only if required=False)
    example: Any = None  # Optional value to emit in generated example files
    type: type = str  # Using Type annotation to avoid conflict
    description: str = ""
    validator: Callable[[Any], bool] | None = None
    secret: bool = False
    group: str = "general"
    depends_on: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        """Validate EnvVar configuration after initialization."""
        if self.required and self.default is not None:
            message = (
                f"Environment variable '{self.name}' is marked as required "
                "but has a default value. Required variables must not have defaults."
            )
            raise ValueError(message)

    def validate_value(self, value: object) -> bool:
        """Validate the environment variable value."""
        if self.validator:
            return self.validator(value)
        return True

    def convert_type(self, value: object) -> object:
        """Convert string value to the specified type."""
        # Trim whitespace from string values before conversion
        if isinstance(value, str):
            value = value.strip()
        if value is None or value == "":
            return self.default
        # If value is already the correct type, return it
        if isinstance(value, self.type):
            return value
        if self.type is bool:
            if isinstance(value, str):
                return value.lower() in ("true", "1", "yes", "on")
            return bool(value)
        if self.type is int:
            try:
                return int(value)
            except ValueError as exc:
                message = f"Invalid integer value for {self.name}: {value}"
                raise EnvironmentConfigError(message) from exc
        elif self.type is float:
            try:
                return float(value)
            except (TypeError, ValueError) as exc:
                message = f"Invalid float value for {self.name}: {value}"
                raise EnvironmentConfigError(message) from exc
        elif self.type is Decimal:
            try:
                return Decimal(str(value))
            except (InvalidOperation, TypeError, ValueError) as exc:
                message = f"Invalid decimal value for {self.name}: {value}"
                raise EnvironmentConfigError(message) from exc
        elif self.type is list:
            if isinstance(value, str):
                return [item.strip() for item in value.split(",") if item.strip()]
            return list(value)
        else:
            return str(value)


def _is_valid_rpm_limits_json(value: object) -> bool:
    """Validate the MINIMAX_TTS_RPM_LIMITS override map.

    Empty is allowed (no overrides). A non-empty value must be a JSON object
    whose values are integer-coercible RPM limits.
    """
    if not value:
        return True
    if isinstance(value, dict):
        candidate = value
    else:
        try:
            candidate = json.loads(value)
        except (TypeError, ValueError):
            return False
    if not isinstance(candidate, dict):
        return False
    for rpm in candidate.values():
        try:
            int(rpm)
        except (TypeError, ValueError):
            return False
    return True


def parse_llm_model_max_output_tokens(value: object) -> dict[str, int]:
    """Parse a routed model id -> maximum output token JSON map."""
    return _parse_llm_model_token_limits(value, "maximum output token")


def parse_llm_model_max_input_tokens(value: object) -> dict[str, int]:
    """Parse a routed model id -> maximum input token JSON map."""
    return _parse_llm_model_token_limits(value, "maximum input token")


def _parse_llm_model_token_limits(value: object, label: str) -> dict[str, int]:
    """Parse a routed model id -> positive token limit JSON map."""
    if value in (None, ""):
        return {}
    if isinstance(value, dict):
        candidate = value
    else:
        try:
            candidate = json.loads(value)
        except (TypeError, ValueError) as exc:
            message = "must be a JSON object"
            raise ValueError(message) from exc
    if not isinstance(candidate, dict):
        # ValueError is part of this parser's contract: callers only catch it.
        message = "must be a JSON object"
        raise ValueError(message)  # noqa: TRY004

    parsed: dict[str, int] = {}
    for model, limit in candidate.items():
        if not isinstance(model, str) or not model.strip():
            message = "model ids must be non-empty strings"
            raise ValueError(message)
        normalized_model = model.strip()
        if normalized_model in parsed:
            message = "model ids must be unique after trimming whitespace"
            raise ValueError(message)
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            message = f"{label} values must be positive integers"
            raise ValueError(message)
        parsed[normalized_model] = limit
    return parsed


def _is_valid_llm_model_max_output_tokens_json(value: object) -> bool:
    try:
        parse_llm_model_max_output_tokens(value)
    except ValueError:
        return False
    return True


def _is_valid_llm_model_max_input_tokens_json(value: object) -> bool:
    try:
        parse_llm_model_max_input_tokens(value)
    except ValueError:
        return False
    return True


# Environment variable registry
ENV_VARS: dict[str, EnvVar] = {
    # Application Configuration
    "LOGGING_PATH": EnvVar(
        name="LOGGING_PATH",
        default="logs/ai-shifu.log",
        description="Path of log file",
        group="app",
    ),
    # Storage Configuration
    "STORAGE_PROVIDER": EnvVar(
        name="STORAGE_PROVIDER",
        default="auto",
        description='Storage provider for uploaded/generated files. Values: "auto" | "oss" | "local".',
        group="storage",
    ),
    "LOCAL_STORAGE_ROOT": EnvVar(
        name="LOCAL_STORAGE_ROOT",
        default="storage",
        description="Filesystem directory used for local storage provider (relative to app working dir if not absolute).",
        group="storage",
    ),
    "COURSE_UPLOAD_MAX_BYTES": EnvVar(
        name="COURSE_UPLOAD_MAX_BYTES",
        default=10 * 1024 * 1024,
        type=int,
        description="Maximum bytes per course file uploaded via HTTP, MCP or URL import.",
        validator=lambda value: int(value) > 0,
        group="storage",
    ),
    "ASK_MAX_HISTORY_LEN": EnvVar(
        name="ASK_MAX_HISTORY_LEN",
        default=10,
        type=int,
        description="The count of history messages to append to LLM's context in ask",
        group="app",
    ),
    "MAX_PARALLEL_ASK_COUNT": EnvVar(
        name="MAX_PARALLEL_ASK_COUNT",
        default=3,
        type=int,
        description="Maximum concurrent Ask requests per (user, outline) that can run alongside the main lesson stream.",
        group="app",
    ),
    "SHIFU_PERMISSION_CACHE_EXPIRE": EnvVar(
        name="SHIFU_PERMISSION_CACHE_EXPIRE",
        default=300,
        type=int,
        description="Shifu permission cache expiration time in seconds",
        group="app",
    ),
    "SSE_HEARTBEAT_INTERVAL": EnvVar(
        name="SSE_HEARTBEAT_INTERVAL",
        default=0.5,
        type=float,
        description="Seconds between SSE heartbeats while a learner run is streaming; 0 disables them",
        group="app",
    ),
    "TZ": EnvVar(
        name="TZ",
        default="UTC",
        description="Timezone setting for the application",
        group="app",
    ),
    "SHARED_I18N_ROOT": EnvVar(
        name="SHARED_I18N_ROOT",
        default="",
        description=(
            "Override path of the shared i18n JSON root directory. "
            "When empty, the backend auto-detects the repository src/i18n layout."
        ),
        group="app",
    ),
    "SKIP_DEMO_SHIFU_IMPORT": EnvVar(
        name="SKIP_DEMO_SHIFU_IMPORT",
        default="",
        description=(
            "Skip the demo shifu import during startup migration when set to "
            "any non-empty value."
        ),
        group="app",
    ),
    # Frontend Configuration
    "PORT": EnvVar(
        name="PORT",
        default=5000,
        type=int,
        description="Frontend server port",
        group="frontend",
        validator=lambda x: 1 <= int(x) <= 65535,
    ),
    "CURRENCY_SYMBOL": EnvVar(
        name="CURRENCY_SYMBOL",
        default="\u00a5",
        description="Currency symbol used in the Web frontend (default: ¥)",
        group="frontend",
    ),
    "BILL_CREDIT_PRECISION": EnvVar(
        name="BILL_CREDIT_PRECISION",
        default=2,
        type=int,
        description="Fractional digits used for billing credit display and settlement rounding. Values: 0-10.",
        group="frontend",
        validator=lambda x: 0 <= int(x) <= 10,
    ),
    "BILL_ENABLED": EnvVar(
        name="BILL_ENABLED",
        default=False,
        type=bool,
        description="Enable the creator billing runtime surface (Web frontend /admin/billing and /api/billing/*). Leave off until billing is configured for the environment.",
        group="frontend",
    ),
    "HOME_URL": EnvVar(
        name="HOME_URL",
        default="/admin",
        description=(
            "Web frontend logo and entry redirect URL. Set /c/<shifu_bid> to use "
            "a course as the landing page (default: /admin)"
        ),
        group="frontend",
    ),
    "CONTACT_US_URL": EnvVar(
        name="CONTACT_US_URL",
        default="",
        description="Web frontend floating contact CTA URL (default: empty string to hide the CTA)",
        group="frontend",
    ),
    "OFFICIAL_SITE_URL": EnvVar(
        name="OFFICIAL_SITE_URL",
        default="",
        description="Official AI Shifu public website URL used by referral landing pages.",
        group="frontend",
    ),
    "HOST_URL": EnvVar(
        name="HOST_URL",
        default="",
        description=(
            "Canonical public web origin used to derive third-party callback "
            "and payment return URLs, e.g. https://your-domain.com. Required "
            "outside local/test environments."
        ),
        group="frontend",
    ),
    "LOGO_WIDE_URL": EnvVar(
        name="LOGO_WIDE_URL",
        default="",
        description="Custom wide logo URL override returned by /api/config",
        group="frontend",
    ),
    "LOGO_SQUARE_URL": EnvVar(
        name="LOGO_SQUARE_URL",
        default="",
        description="Custom square logo URL override returned by /api/config",
        group="frontend",
    ),
    "FAVICON_URL": EnvVar(
        name="FAVICON_URL",
        default="",
        description="Custom favicon URL override returned by /api/config",
        group="frontend",
    ),
    "CREATOR_CUSTOMIZATION_ENABLED": EnvVar(
        name="CREATOR_CUSTOMIZATION_ENABLED",
        default=False,
        type=bool,
        description="Enable entitled course-owner brand, domain, OAuth, and learner-payment configuration.",
        group="billing",
    ),
    "CREATOR_INTEGRATION_ENCRYPTION_KEY": EnvVar(
        name="CREATOR_INTEGRATION_ENCRYPTION_KEY",
        default="",
        description="Required when CREATOR_CUSTOMIZATION_ENABLED is true; Fernet key used for course-owner integration secrets and callback tokens.",
        secret=True,
        group="billing",
    ),
    "CUSTOM_DOMAIN_CNAME_TARGET": EnvVar(
        name="CUSTOM_DOMAIN_CNAME_TARGET",
        default="",
        description="Required CNAME target for course-owner custom domains",
        group="billing",
    ),
    "ANALYTICS_UMAMI_SCRIPT": EnvVar(
        name="ANALYTICS_UMAMI_SCRIPT",
        default="",
        description="Umami analytics script URL",
        group="frontend",
    ),
    "ANALYTICS_UMAMI_SITE_ID": EnvVar(
        name="ANALYTICS_UMAMI_SITE_ID",
        default="",
        description="Umami analytics site identifier",
        group="frontend",
    ),
    "ANALYTICS_EXCLUDED_USER_IDS": EnvVar(
        name="ANALYTICS_EXCLUDED_USER_IDS",
        default=[],
        type=list,
        description=(
            "Comma-separated user business identifiers (user_bid, exposed as "
            "user_id in APIs) excluded by the shared analytics tracking policy "
            "once identified. "
            "Empty means no users are excluded."
        ),
        group="analytics",
    ),
    "ANALYTICS_DATABASE_URI": EnvVar(
        name="ANALYTICS_DATABASE_URI",
        default="",
        description=(
            "Read-only replica DSN for creator-analytics DSL queries. "
            "Leave empty to fall back to the primary database (logs a warning)."
        ),
        secret=True,
        group="analytics",
    ),
    "ANALYTICS_DATABASE_POOL_SIZE": EnvVar(
        name="ANALYTICS_DATABASE_POOL_SIZE",
        default=5,
        type=int,
        description="Connection pool size for the creator-analytics read-only engine",
        group="analytics",
    ),
    "ANALYTICS_QUERY_TIMEOUT_SECONDS": EnvVar(
        name="ANALYTICS_QUERY_TIMEOUT_SECONDS",
        default=15,
        type=int,
        description="Per-query timeout in seconds for creator-analytics DSL execution",
        group="analytics",
    ),
    "ANALYTICS_QUERY_LIMIT_MAX": EnvVar(
        name="ANALYTICS_QUERY_LIMIT_MAX",
        default=1000,
        type=int,
        description="Upper bound for the DSL `limit` field accepted by creator-analytics",
        group="analytics",
    ),
    "BOOTSTRAP_ADMIN_PASSWORD": EnvVar(
        name="BOOTSTRAP_ADMIN_PASSWORD",
        required=False,
        secret=True,
        description=(
            "Password for the admin account that `flask console bootstrap_admin`\n"
            "creates when the installation has no administrator, for automated\n"
            "environments such as CI. Leave empty to generate a random password\n"
            "and print it. It has no effect after the first sign-in; removing it\n"
            "earlier replaces the password with a random one on the next start.\n"
            "It needs 8 or more characters with a letter and a digit."
        ),
        group="auth",
    ),
    "DEFAULT_LOGIN_METHOD": EnvVar(
        name="DEFAULT_LOGIN_METHOD",
        default="phone",
        # The installation template opens on password login so a fresh
        # install can sign in with its bootstrap admin account.
        example="password",
        description=(
            'Default login method tab. Values: "phone" | "email" | '
            '"google" | "password"'
        ),
        group="frontend",
    ),
    "DEBUG_ERUDA_ENABLED": EnvVar(
        name="DEBUG_ERUDA_ENABLED",
        default=False,
        type=bool,
        description="Enable Eruda debug console",
        group="frontend",
    ),
    "LOGIN_METHODS_ENABLED": EnvVar(
        name="LOGIN_METHODS_ENABLED",
        default="phone",
        # The installation template enables password login for the bootstrap
        # admin account; runtime defaults stay unchanged.
        example="phone,password",
        description="""Login methods exposed to users.
Values: "phone" | "email" | "google" | "password" combinations (comma-separated)
Default: "phone".""",
        group="frontend",
    ),
    "STRIPE_ENABLED": EnvVar(
        name="STRIPE_ENABLED",
        default=False,
        type=bool,
        description="Enable Stripe payment entry points on the Web frontend",
        group="frontend",
    ),
    "UI_ALWAYS_SHOW_LESSON_TREE": EnvVar(
        name="UI_ALWAYS_SHOW_LESSON_TREE",
        default=False,
        type=bool,
        description="Always show lesson tree in the Web frontend",
        group="frontend",
    ),
    "WECHAT_APP_ID": EnvVar(
        name="WECHAT_APP_ID",
        default="",
        description="WeChat App ID for OAuth / QR login",
        group="auth",
    ),
    "WECHAT_APP_SECRET": EnvVar(
        name="WECHAT_APP_SECRET",
        default="",
        description="WeChat App secret for server-side exchanges",
        group="auth",
        secret=True,
    ),
    # Legal Documents Configuration
    "LEGAL_AGREEMENT_URL_ZH_CN": EnvVar(
        name="LEGAL_AGREEMENT_URL_ZH_CN",
        default="",
        description="Service agreement URL for Chinese (zh-CN) users. Leave empty to disable the link.",
        group="legal",
    ),
    "LEGAL_AGREEMENT_URL_EN_US": EnvVar(
        name="LEGAL_AGREEMENT_URL_EN_US",
        default="",
        description="Service agreement URL for English (en-US) users. Leave empty to disable the link.",
        group="legal",
    ),
    "LEGAL_AGREEMENT_URL_DE_DE": EnvVar(
        name="LEGAL_AGREEMENT_URL_DE_DE",
        default="",
        description="Service agreement URL for German (de-DE) users. Leave empty to use the English reference.",
        group="legal",
    ),
    "LEGAL_AGREEMENT_URL_FR_FR": EnvVar(
        name="LEGAL_AGREEMENT_URL_FR_FR",
        default="",
        description="Service agreement URL for French (fr-FR) users. Leave empty to disable the link.",
        group="legal",
    ),
    "LEGAL_AGREEMENT_URL_ES_ES": EnvVar(
        name="LEGAL_AGREEMENT_URL_ES_ES",
        default="",
        description="Service agreement URL for Spanish (es-ES) users. Leave empty to use the English reference.",
        group="legal",
    ),
    "LEGAL_AGREEMENT_URL_AR_SA": EnvVar(
        name="LEGAL_AGREEMENT_URL_AR_SA",
        default="",
        description="Service agreement URL for Arabic (ar-SA) users. Leave empty to use the English reference.",
        group="legal",
    ),
    "LEGAL_AGREEMENT_URL_UR_PK": EnvVar(
        name="LEGAL_AGREEMENT_URL_UR_PK",
        default="",
        description="Service agreement URL for Urdu (ur-PK) users. Leave empty to use the English reference.",
        group="legal",
    ),
    "LEGAL_AGREEMENT_URL_TH_TH": EnvVar(
        name="LEGAL_AGREEMENT_URL_TH_TH",
        default="",
        description="Service agreement URL for Thai (th-TH) users. Leave empty to use the English reference.",
        group="legal",
    ),
    "LEGAL_PRIVACY_URL_ZH_CN": EnvVar(
        name="LEGAL_PRIVACY_URL_ZH_CN",
        default="",
        description="Privacy policy URL for Chinese (zh-CN) users. Leave empty to disable the link.",
        group="legal",
    ),
    "LEGAL_PRIVACY_URL_EN_US": EnvVar(
        name="LEGAL_PRIVACY_URL_EN_US",
        default="",
        description="Privacy policy URL for English (en-US) users. Leave empty to disable the link.",
        group="legal",
    ),
    "LEGAL_PRIVACY_URL_DE_DE": EnvVar(
        name="LEGAL_PRIVACY_URL_DE_DE",
        default="",
        description="Privacy policy URL for German (de-DE) users. Leave empty to use the English reference.",
        group="legal",
    ),
    "LEGAL_PRIVACY_URL_FR_FR": EnvVar(
        name="LEGAL_PRIVACY_URL_FR_FR",
        default="",
        description="Privacy policy URL for French (fr-FR) users. Leave empty to disable the link.",
        group="legal",
    ),
    "LEGAL_PRIVACY_URL_ES_ES": EnvVar(
        name="LEGAL_PRIVACY_URL_ES_ES",
        default="",
        description="Privacy policy URL for Spanish (es-ES) users. Leave empty to use the English reference.",
        group="legal",
    ),
    "LEGAL_PRIVACY_URL_AR_SA": EnvVar(
        name="LEGAL_PRIVACY_URL_AR_SA",
        default="",
        description="Privacy policy URL for Arabic (ar-SA) users. Leave empty to use the English reference.",
        group="legal",
    ),
    "LEGAL_PRIVACY_URL_UR_PK": EnvVar(
        name="LEGAL_PRIVACY_URL_UR_PK",
        default="",
        description="Privacy policy URL for Urdu (ur-PK) users. Leave empty to use the English reference.",
        group="legal",
    ),
    "LEGAL_PRIVACY_URL_TH_TH": EnvVar(
        name="LEGAL_PRIVACY_URL_TH_TH",
        default="",
        description="Privacy policy URL for Thai (th-TH) users. Leave empty to use the English reference.",
        group="legal",
    ),
    # LLM Configuration
    "MODEL_GATEWAY_CLIENT_ALLOWLIST": EnvVar(
        name="MODEL_GATEWAY_CLIENT_ALLOWLIST",
        default=[],
        type=list,
        description=(
            "Comma-separated client IDs allowed to list and invoke gateway models. "
            "Requests must send X-AI-Shifu-Client-ID and a user Bearer token. "
            "Empty denies all clients; IDs are case-sensitive with no wildcard matching."
        ),
        group="llm",
    ),
    "OPENAI_API_KEY": EnvVar(
        name="OPENAI_API_KEY",
        default="",
        description=("OpenAI API key (LiteLLM openai provider)."),
        secret=True,
        group="llm",
    ),
    "OPENAI_BASE_URL": EnvVar(
        name="OPENAI_BASE_URL",
        description=(
            "Optional OpenAI API base URL. A proxy must forward /responses for text "
            "generation."
        ),
        group="llm",
    ),
    "DASHSCOPE_API_KEY": EnvVar(
        name="DASHSCOPE_API_KEY",
        default="",
        description=(
            "Alibaba Cloud DashScope (Qwen) API key (LiteLLM dashscope provider, "
            "models dashscope/...)."
        ),
        secret=True,
        group="llm",
    ),
    "DASHSCOPE_API_BASE": EnvVar(
        name="DASHSCOPE_API_BASE",
        default="",
        description=(
            "Optional DashScope API base URL; blank uses "
            "https://dashscope.aliyuncs.com/compatible-mode/v1."
        ),
        group="llm",
    ),
    "VOLCENGINE_API_KEY": EnvVar(
        name="VOLCENGINE_API_KEY",
        default="",
        description=(
            "ByteDance Volcengine Ark API key (LiteLLM volcengine provider, "
            "models volcengine/<endpoint>)."
        ),
        secret=True,
        group="llm",
    ),
    "VOLCENGINE_API_BASE": EnvVar(
        name="VOLCENGINE_API_BASE",
        default="",
        description=(
            "Optional Volcengine Ark API base URL; blank uses "
            "https://ark.cn-beijing.volces.com/api/v3."
        ),
        group="llm",
    ),
    "QIANFAN_API_KEY": EnvVar(
        name="QIANFAN_API_KEY",
        default="",
        description=(
            "Baidu Qianfan (ERNIE) API key (models qianfan/...). AI-Shifu registers "
            "this OpenAI-compatible provider with LiteLLM."
        ),
        secret=True,
        group="llm",
    ),
    "QIANFAN_API_BASE": EnvVar(
        name="QIANFAN_API_BASE",
        default="",
        description=(
            "Optional Qianfan API base URL; blank uses https://qianfan.baidubce.com/v2."
        ),
        group="llm",
    ),
    "SILICONFLOW_API_KEY": EnvVar(
        name="SILICONFLOW_API_KEY",
        default="",
        description=(
            "SiliconFlow API key (models siliconflow/...). AI-Shifu registers this "
            "OpenAI-compatible provider with LiteLLM."
        ),
        secret=True,
        group="llm",
    ),
    "SILICONFLOW_API_BASE": EnvVar(
        name="SILICONFLOW_API_BASE",
        default="",
        description=(
            "Optional SiliconFlow API base URL; blank uses https://api.siliconflow.cn/v1."
        ),
        group="llm",
    ),
    "ARK_ACCESS_KEY_ID": EnvVar(
        name="ARK_ACCESS_KEY_ID",
        default="",
        description="ByteDance Volcengine Ark access key ID",
        secret=True,
        group="llm",
    ),
    "ARK_SECRET_ACCESS_KEY": EnvVar(
        name="ARK_SECRET_ACCESS_KEY",
        default="",
        description="ByteDance Volcengine Ark secret access key",
        secret=True,
        group="llm",
    ),
    "BIGMODEL_API_KEY": EnvVar(
        name="BIGMODEL_API_KEY",
        default="",
        description=(
            "Zhipu BigModel API key (LiteLLM bigmodel provider, models bigmodel/...)."
        ),
        secret=True,
        group="llm",
    ),
    "BIGMODEL_API_BASE": EnvVar(
        name="BIGMODEL_API_BASE",
        default="",
        description=(
            "Optional BigModel API base URL; blank uses https://open.bigmodel.cn."
        ),
        group="llm",
    ),
    "DEEPSEEK_API_KEY": EnvVar(
        name="DEEPSEEK_API_KEY",
        default="",
        description=(
            "DeepSeek API key (LiteLLM deepseek provider, models deepseek/...)."
        ),
        secret=True,
        group="llm",
    ),
    "DEEPSEEK_API_BASE": EnvVar(
        name="DEEPSEEK_API_BASE",
        default="",
        description=("Optional DeepSeek API base URL; blank uses LiteLLM's default."),
        group="llm",
    ),
    "GEMINI_API_KEY": EnvVar(
        name="GEMINI_API_KEY",
        default="",
        description=(
            "Google Gemini API key (LiteLLM gemini provider, models gemini/...). "
            "Gemini Live and Gemini TTS also use it."
        ),
        secret=True,
        group="llm",
    ),
    "GEMINI_API_BASE": EnvVar(
        name="GEMINI_API_BASE",
        default="",
        description=("Optional Gemini API base URL; blank uses the default endpoint."),
        group="llm",
    ),
    "GEMINI_LIVE_ENABLED": EnvVar(
        name="GEMINI_LIVE_ENABLED",
        default=False,
        type=bool,
        description=(
            "Expose the allowlisted Gemini Live model for voice conversations in Ask. "
            "Keep disabled until compatible workers and the Redis recovery gate "
            "are ready. Redis eviction can invalidate credential capacity "
            "accounting even when credential rotation is disabled."
        ),
        group="llm",
        required=False,
    ),
    "GEMINI_LIVE_ROTATION_ENABLED": EnvVar(
        name="GEMINI_LIVE_ROTATION_ENABLED",
        default=False,
        type=bool,
        description=(
            "Allow bounded Gemini Live credential rotation. Requires compatible "
            "workers, Redis and the credential-drain recovery gate. Eviction "
            "can invalidate credential capacity accounting."
        ),
        group="llm",
        required=False,
    ),
    "GEMINI_LIVE_GLOBAL_CREDENTIAL_LIMIT": EnvVar(
        name="GEMINI_LIVE_GLOBAL_CREDENTIAL_LIMIT",
        default=96,
        type=int,
        description="Maximum unexpired Gemini Live credentials across users when rotation is enabled.",
        group="llm",
        required=False,
    ),
    "GEMINI_LIVE_USER_CREDENTIAL_LIMIT": EnvVar(
        name="GEMINI_LIVE_USER_CREDENTIAL_LIMIT",
        default=8,
        type=int,
        description="Maximum unexpired Gemini Live credentials per user when rotation is enabled.",
        group="llm",
        required=False,
    ),
    "GEMINI_LIVE_ACTIVE_SESSION_LIMIT": EnvVar(
        name="GEMINI_LIVE_ACTIVE_SESSION_LIMIT",
        default=24,
        type=int,
        description="Maximum active Gemini Live session owners across users.",
        group="llm",
        required=False,
    ),
    "GEMINI_LIVE_USER_MINT_RATE_LIMIT": EnvVar(
        name="GEMINI_LIVE_USER_MINT_RATE_LIMIT",
        default=4,
        type=int,
        description="Maximum Gemini Live credential issuance attempts per user in a rolling minute.",
        group="llm",
        required=False,
    ),
    "GEMINI_LIVE_GLOBAL_MINT_RATE_LIMIT": EnvVar(
        name="GEMINI_LIVE_GLOBAL_MINT_RATE_LIMIT",
        default=24,
        type=int,
        description="Maximum Gemini Live credential issuance attempts across users in a rolling minute.",
        group="llm",
        required=False,
    ),
    "ASK_PROVIDER_TIMEOUT_SECONDS": EnvVar(
        name="ASK_PROVIDER_TIMEOUT_SECONDS",
        default=20,
        type=int,
        description="Timeout in seconds for external ask provider calls.",
        group="llm",
        required=False,
    ),
    "ASK_PROVIDER_TOTAL_TIMEOUT_SECONDS": EnvVar(
        name="ASK_PROVIDER_TOTAL_TIMEOUT_SECONDS",
        default=300,
        type=int,
        description=(
            "Maximum wall-clock seconds for one external ask provider request or "
            "stream. This must remain bounded even when response chunks continue "
            "arriving."
        ),
        group="llm",
        required=False,
    ),
    "ASK_PROVIDER_ALLOW_INSECURE_HTTP": EnvVar(
        name="ASK_PROVIDER_ALLOW_INSECURE_HTTP",
        default=False,
        type=bool,
        description=(
            "Allow credential-bearing Coze and Volcengine-compatible provider "
            "requests over plain HTTP. Leave disabled unless a trusted private "
            "deployment cannot provide HTTPS."
        ),
        group="llm",
        required=False,
    ),
    "DIFY_TRUSTED_ORIGINS": EnvVar(
        name="DIFY_TRUSTED_ORIGINS",
        default=[],
        type=list,
        description=(
            "Comma-separated exact Dify origins allowed to resolve to private "
            "addresses. Leave empty unless this deployment intentionally uses "
            "a self-hosted Dify service, for example "
            "http://host.docker.internal:5001."
        ),
        group="llm",
        required=False,
    ),
    "COZE_TRUSTED_ORIGINS": EnvVar(
        name="COZE_TRUSTED_ORIGINS",
        default=[],
        type=list,
        description=(
            "Comma-separated exact Coze chat origins allowed to resolve to private "
            "addresses. Leave empty unless this deployment intentionally uses a "
            "self-hosted compatible service."
        ),
        group="llm",
        required=False,
    ),
    "COZE_WORKFLOW_TRUSTED_ORIGINS": EnvVar(
        name="COZE_WORKFLOW_TRUSTED_ORIGINS",
        default=[],
        type=list,
        description=(
            "Comma-separated exact Coze workflow origins allowed to resolve to "
            "private addresses. Leave empty unless this deployment intentionally "
            "uses a self-hosted compatible service."
        ),
        group="llm",
        required=False,
    ),
    "VOLC_KNOWLEDGE_TRUSTED_ORIGINS": EnvVar(
        name="VOLC_KNOWLEDGE_TRUSTED_ORIGINS",
        default=[],
        type=list,
        description=(
            "Comma-separated exact Volcengine Knowledge origins allowed to resolve "
            "to private addresses. Leave empty unless this deployment intentionally "
            "uses a private compatible endpoint."
        ),
        group="llm",
        required=False,
    ),
    "LLM_MODEL_1_NAME": EnvVar(
        name="LLM_MODEL_1_NAME",
        description="Optional display name for course model 1. Uses LLM_MODEL_1_ID when unset or blank.",
        group="llm",
        required=False,
    ),
    "LLM_MODEL_1_ID": EnvVar(
        name="LLM_MODEL_1_ID",
        description=(
            "Routed text model ID for course model 1. Required to serve the API "
            "and Celery workers; no default. Migrations and other bootstrap "
            "commands can run without it."
        ),
        group="llm",
        required=True,
    ),
    "LLM_MODEL_2_NAME": EnvVar(
        name="LLM_MODEL_2_NAME",
        description="Optional display name for course model 2. Uses LLM_MODEL_2_ID when unset or blank.",
        group="llm",
        required=False,
    ),
    "LLM_MODEL_2_ID": EnvVar(
        name="LLM_MODEL_2_ID",
        description="Routed text model ID for course model 2. Configuring this ID enables the model; no default.",
        group="llm",
        required=False,
    ),
    "LLM_MODEL_3_NAME": EnvVar(
        name="LLM_MODEL_3_NAME",
        description="Optional display name for course model 3. Uses LLM_MODEL_3_ID when unset or blank.",
        group="llm",
        required=False,
    ),
    "LLM_MODEL_3_ID": EnvVar(
        name="LLM_MODEL_3_ID",
        description="Routed text model ID for course model 3. Configuring this ID enables the model; no default.",
        group="llm",
        required=False,
    ),
    "LLM_MODEL_4_NAME": EnvVar(
        name="LLM_MODEL_4_NAME",
        description="Optional display name for course model 4. Uses LLM_MODEL_4_ID when unset or blank.",
        group="llm",
        required=False,
    ),
    "LLM_MODEL_4_ID": EnvVar(
        name="LLM_MODEL_4_ID",
        description="Routed text model ID for course model 4. Configuring this ID enables the model; no default.",
        group="llm",
        required=False,
    ),
    "LLM_MODEL_5_NAME": EnvVar(
        name="LLM_MODEL_5_NAME",
        description="Optional display name for course model 5. Uses LLM_MODEL_5_ID when unset or blank.",
        group="llm",
        required=False,
    ),
    "LLM_MODEL_5_ID": EnvVar(
        name="LLM_MODEL_5_ID",
        description="Routed text model ID for course model 5. Configuring this ID enables the model; no default.",
        group="llm",
        required=False,
    ),
    "LLM_MODEL_6_NAME": EnvVar(
        name="LLM_MODEL_6_NAME",
        description="Optional display name for course model 6. Uses LLM_MODEL_6_ID when unset or blank.",
        group="llm",
        required=False,
    ),
    "LLM_MODEL_6_ID": EnvVar(
        name="LLM_MODEL_6_ID",
        description="Routed text model ID for course model 6. Configuring this ID enables the model; no default.",
        group="llm",
        required=False,
    ),
    "LLM_MODEL_7_NAME": EnvVar(
        name="LLM_MODEL_7_NAME",
        description="Optional display name for course model 7. Uses LLM_MODEL_7_ID when unset or blank.",
        group="llm",
        required=False,
    ),
    "LLM_MODEL_7_ID": EnvVar(
        name="LLM_MODEL_7_ID",
        description="Routed text model ID for course model 7. Configuring this ID enables the model; no default.",
        group="llm",
        required=False,
    ),
    "LLM_MODEL_8_NAME": EnvVar(
        name="LLM_MODEL_8_NAME",
        description="Optional display name for course model 8. Uses LLM_MODEL_8_ID when unset or blank.",
        group="llm",
        required=False,
    ),
    "LLM_MODEL_8_ID": EnvVar(
        name="LLM_MODEL_8_ID",
        description="Routed text model ID for course model 8. Configuring this ID enables the model; no default.",
        group="llm",
        required=False,
    ),
    "LLM_MODEL_9_NAME": EnvVar(
        name="LLM_MODEL_9_NAME",
        description="Optional display name for course model 9. Uses LLM_MODEL_9_ID when unset or blank.",
        group="llm",
        required=False,
    ),
    "LLM_MODEL_9_ID": EnvVar(
        name="LLM_MODEL_9_ID",
        description="Routed text model ID for course model 9. Configuring this ID enables the model; no default.",
        group="llm",
        required=False,
    ),
    "LLM_CREDIT_1X_PER_1000_OUTPUT_TOKENS": EnvVar(
        name="LLM_CREDIT_1X_PER_1000_OUTPUT_TOKENS",
        default="",
        example="0.066667",
        description=(
            "Fixed global 1x credit anchor for LLM output tokens, expressed as "
            "credits consumed per 1000 output tokens. This value is used for "
            "operator rate multiplier display, save conversion, and model-picker "
            "multiplier labels. It is independent of configured model prices."
        ),
        group="llm",
        required=False,
    ),
    "LLM_MODEL_MAX_OUTPUT_TOKENS": EnvVar(
        name="LLM_MODEL_MAX_OUTPUT_TOKENS",
        default="",
        type=str,
        description=(
            "Optional JSON object mapping full routed LLM model ids to positive "
            "maximum output token limits. Values extend LiteLLM model metadata "
            "and are sent as max_tokens for matching requests."
        ),
        group="llm",
        required=False,
        validator=_is_valid_llm_model_max_output_tokens_json,
    ),
    "LLM_MODEL_MAX_INPUT_TOKENS": EnvVar(
        name="LLM_MODEL_MAX_INPUT_TOKENS",
        default="",
        type=str,
        description=(
            "Optional JSON object mapping full routed LLM model ids to positive "
            "maximum input token limits, as published by the serving provider. "
            "Values take precedence over LiteLLM model metadata and size lesson "
            "model input budgets; unknown models keep the 256 KiB default."
        ),
        group="llm",
        required=False,
        validator=_is_valid_llm_model_max_input_tokens_json,
    ),
    "DEFAULT_LLM_TEMPERATURE": EnvVar(
        name="DEFAULT_LLM_TEMPERATURE",
        default=0.3,
        type=float,
        description="Default temperature for LLM generation",
        group="llm",
        validator=lambda x: 0.0 <= float(x) <= 2.0,
    ),
    # Database Configuration
    "SQLALCHEMY_DATABASE_URI": EnvVar(
        name="SQLALCHEMY_DATABASE_URI",
        required=True,
        example="mysql://root:ai-shifu@ai-shifu-mysql:3306/ai-shifu?charset=utf8mb4",
        description="""MySQL database connection URI
Example: mysql://username:password@hostname:3306/database_name?charset=utf8mb4""",
        secret=True,
        group="database",
    ),
    "SQLALCHEMY_POOL_SIZE": EnvVar(
        name="SQLALCHEMY_POOL_SIZE",
        default=20,
        type=int,
        description="SQLAlchemy connection pool size",
        group="database",
    ),
    "SQLALCHEMY_POOL_TIMEOUT": EnvVar(
        name="SQLALCHEMY_POOL_TIMEOUT",
        default=30,
        type=int,
        description="SQLAlchemy pool timeout in seconds",
        group="database",
    ),
    "SQLALCHEMY_POOL_RECYCLE": EnvVar(
        name="SQLALCHEMY_POOL_RECYCLE",
        default=3600,
        type=int,
        description="SQLAlchemy pool recycle time in seconds",
        group="database",
    ),
    "SQLALCHEMY_MAX_OVERFLOW": EnvVar(
        name="SQLALCHEMY_MAX_OVERFLOW",
        default=20,
        type=int,
        description="SQLAlchemy max overflow connections",
        group="database",
    ),
    # Redis Configuration
    "REDIS_HOST": EnvVar(
        name="REDIS_HOST",
        default="",
        description="Redis server host (optional). Leave empty to disable Redis.",
        group="redis",
    ),
    "REDIS_PORT": EnvVar(
        name="REDIS_PORT",
        default=6379,
        type=int,
        description="Redis server port",
        group="redis",
        validator=lambda x: 1 <= int(x) <= 65535,
    ),
    "REDIS_DB": EnvVar(
        name="REDIS_DB",
        default=0,
        type=int,
        description="Redis database number",
        group="redis",
    ),
    "REDIS_PASSWORD": EnvVar(
        name="REDIS_PASSWORD",
        default="",
        description="Redis password",
        secret=True,
        group="redis",
    ),
    "REDIS_USER": EnvVar(
        name="REDIS_USER", default="", description="Redis username", group="redis"
    ),
    "REDIS_KEY_PREFIX": EnvVar(
        name="REDIS_KEY_PREFIX",
        default="ai-shifu:",
        description="Redis key prefix",
        group="redis",
    ),
    "TRUSTED_PROXY_CIDRS": EnvVar(
        name="TRUSTED_PROXY_CIDRS",
        default=[],
        type=list,
        description=(
            "Comma-separated nginx/CDN proxy networks allowed to supply "
            "X-Forwarded-For and X-Forwarded-Host; empty trusts no proxy"
        ),
        group="network",
        validator=validate_trusted_proxy_cidrs,
    ),
    # Celery Configuration
    "CELERY_BROKER_URL": EnvVar(
        name="CELERY_BROKER_URL",
        default="redis://localhost:6379/0",
        description="Celery broker URL. Billing workers default to Redis.",
        group="celery",
    ),
    "CELERY_RESULT_BACKEND": EnvVar(
        name="CELERY_RESULT_BACKEND",
        default="redis://localhost:6379/1",
        description="Celery result backend URL. Defaults to Redis.",
        group="celery",
    ),
    "CELERY_TASK_ALWAYS_EAGER": EnvVar(
        name="CELERY_TASK_ALWAYS_EAGER",
        default=False,
        type=bool,
        description="Execute Celery tasks eagerly in-process for tests and local debugging.",
        group="celery",
    ),
    "BILLING_RENEWAL_CRON": EnvVar(
        name="BILLING_RENEWAL_CRON",
        default="* * * * *",
        description="Cron expression for dispatching due billing renewal events.",
        group="celery",
    ),
    "BILLING_PENDING_ORDER_EXPIRE_CRON": EnvVar(
        name="BILLING_PENDING_ORDER_EXPIRE_CRON",
        default="* * * * *",
        description="Cron expression for expiring pending billing package orders.",
        group="celery",
    ),
    "BILLING_BUCKET_EXPIRE_CRON": EnvVar(
        name="BILLING_BUCKET_EXPIRE_CRON",
        default="* * * * *",
        description="Cron expression for scanning expired billing wallet buckets.",
        group="celery",
    ),
    "BILLING_LOW_BALANCE_CRON": EnvVar(
        name="BILLING_LOW_BALANCE_CRON",
        default="0 * * * *",
        description="Cron expression for scanning billing low-balance alerts.",
        group="celery",
    ),
    "BILLING_CREDIT_EXPIRING_CRON": EnvVar(
        name="BILLING_CREDIT_EXPIRING_CRON",
        default="0 * * * *",
        description="Cron expression for scanning expiring credit notifications.",
        group="celery",
    ),
    "BILLING_DAILY_USAGE_METRICS_CRON": EnvVar(
        name="BILLING_DAILY_USAGE_METRICS_CRON",
        default="15 1 * * *",
        description=(
            "Cron expression for finalizing the previous day's billing usage metrics."
        ),
        group="celery",
    ),
    "BILLING_DAILY_LEDGER_SUMMARY_CRON": EnvVar(
        name="BILLING_DAILY_LEDGER_SUMMARY_CRON",
        default="30 1 * * *",
        description=(
            "Cron expression for finalizing the previous day's billing ledger summary."
        ),
        group="celery",
    ),
    # Authentication Configuration
    "SECRET_KEY": EnvVar(
        name="SECRET_KEY",
        required=True,
        description="""Secret key for authentication and encrypted configuration
- New installs: run python3 scripts/prepare_env.py from the repository root
- The installer generates and privately saves an independent random key
- Keep the existing key across restarts, upgrades, and all replicas
- Changing it invalidates sessions and can make encrypted data unreadable
- Back up the environment file securely; never commit it to version control""",
        secret=True,
        group="auth",
        validator=lambda value: bool(value and str(value).strip()),
    ),
    "TOKEN_EXPIRE_TIME": EnvVar(
        name="TOKEN_EXPIRE_TIME",
        default=604800,
        type=int,
        description="Token expiration time in seconds",
        group="auth",
    ),
    "PASSWORD_LOGIN_FAILURE_WINDOW_SECONDS": EnvVar(
        name="PASSWORD_LOGIN_FAILURE_WINDOW_SECONDS",
        default=900,
        type=int,
        description="Fixed window for counting failed password sign-in attempts",
        group="auth",
        validator=lambda value: int(value) > 0,
    ),
    "PASSWORD_LOGIN_MAX_FAILURES": EnvVar(
        name="PASSWORD_LOGIN_MAX_FAILURES",
        default=10,
        type=int,
        description="Failed password attempts before an account enters cooldown",
        group="auth",
        validator=lambda value: int(value) > 0,
    ),
    "PASSWORD_LOGIN_COOLDOWN_SECONDS": EnvVar(
        name="PASSWORD_LOGIN_COOLDOWN_SECONDS",
        default=600,
        type=int,
        description="Password sign-in cooldown after too many failed attempts",
        group="auth",
        validator=lambda value: int(value) > 0,
    ),
    "PASSWORD_LOGIN_LOCK_TIMEOUT_SECONDS": EnvVar(
        name="PASSWORD_LOGIN_LOCK_TIMEOUT_SECONDS",
        default=30,
        type=int,
        description="Renewable Redis lock lease for one account sign-in",
        group="auth",
        validator=lambda value: int(value) > 0,
    ),
    "PASSWORD_LOGIN_LOCK_WAIT_SECONDS": EnvVar(
        name="PASSWORD_LOGIN_LOCK_WAIT_SECONDS",
        default=5,
        type=int,
        description="Maximum wait to serialize one account sign-in",
        group="auth",
        validator=lambda value: int(value) > 0,
    ),
    "PASSWORD_LOGIN_REDIS_TIMEOUT_SECONDS": EnvVar(
        name="PASSWORD_LOGIN_REDIS_TIMEOUT_SECONDS",
        default=1,
        type=int,
        description="Redis connect and read timeout for password sign-in protection",
        group="auth",
        validator=lambda value: int(value) > 0,
    ),
    "MCP_ALLOWED_ORIGINS": EnvVar(
        name="MCP_ALLOWED_ORIGINS",
        default="",
        description="Exact HTTPS browser origins permitted to call the course MCP resource, comma separated. Native clients may omit Origin.",
        group="auth",
    ),
    "MCP_OAUTH_REDIRECT_URIS": EnvVar(
        name="MCP_OAUTH_REDIRECT_URIS",
        default="",
        description="Exact approved OAuth callback URIs for course MCP clients, comma separated. Supports HTTPS, HTTP loopback, and WorkBuddy desktop MCP deep links.",
        group="auth",
    ),
    "MCP_OAUTH_REDIRECT_HOSTS": EnvVar(
        name="MCP_OAUTH_REDIRECT_HOSTS",
        default="",
        description="Trusted callback hosts for all course MCP clients, comma separated. Use example.com or *.example.com for HTTPS, and 127.0.0.1 or [::1] for HTTP loopback with an explicit port. Trust all paths on each listed host.",
        group="auth",
    ),
    "MCP_PUBLIC_ORIGIN": EnvVar(
        name="MCP_PUBLIC_ORIGIN",
        default="",
        description="Canonical HTTPS origin serving both MCP and its consent page. Falls back to HOST_URL.",
        group="auth",
    ),
    "DEVICE_AUTH_EXPIRE_TIME": EnvVar(
        name="DEVICE_AUTH_EXPIRE_TIME",
        default=600,
        type=int,
        description="Lifetime in seconds of a pending device authorization request",
        group="auth",
    ),
    "DEVICE_AUTH_POLL_INTERVAL": EnvVar(
        name="DEVICE_AUTH_POLL_INTERVAL",
        default=5,
        type=int,
        description="Seconds a device client should wait between polls",
        group="auth",
    ),
    "DEVICE_AUTH_MAX_LOOKUP_ATTEMPTS": EnvVar(
        name="DEVICE_AUTH_MAX_LOOKUP_ATTEMPTS",
        default=10,
        type=int,
        description="Failed pairing-code lookups allowed per IP before refusing",
        group="auth",
    ),
    "DEVICE_AUTH_MAX_REQUESTS": EnvVar(
        name="DEVICE_AUTH_MAX_REQUESTS",
        default=20,
        type=int,
        description="Device authorization requests allowed per IP per window",
        group="auth",
    ),
    "DEVICE_AUTH_ISSUE_WINDOW": EnvVar(
        name="DEVICE_AUTH_ISSUE_WINDOW",
        default=600,
        type=int,
        description="Window in seconds for counting device authorization requests",
        group="auth",
    ),
    "DEVICE_AUTH_LOOKUP_WINDOW": EnvVar(
        name="DEVICE_AUTH_LOOKUP_WINDOW",
        default=600,
        type=int,
        description="Window in seconds for counting failed pairing-code lookups",
        group="auth",
    ),
    "PHONE_CODE_EXPIRE_TIME": EnvVar(
        name="PHONE_CODE_EXPIRE_TIME",
        default=300,
        type=int,
        description="Expire time for phone verification code in seconds",
        group="auth",
    ),
    "CAPTCHA_EXPIRE_TIME": EnvVar(
        name="CAPTCHA_EXPIRE_TIME",
        default=300,
        type=int,
        description="Expire time for image captcha challenges in seconds",
        group="auth",
    ),
    "CAPTCHA_TICKET_EXPIRE_TIME": EnvVar(
        name="CAPTCHA_TICKET_EXPIRE_TIME",
        default=300,
        type=int,
        description="Expire time for one-time captcha tickets in seconds",
        group="auth",
    ),
    "CAPTCHA_MAX_VERIFY_ATTEMPTS": EnvVar(
        name="CAPTCHA_MAX_VERIFY_ATTEMPTS",
        default=5,
        type=int,
        description="Maximum attempts allowed for a single image captcha challenge",
        group="auth",
    ),
    "CAPTCHA_CODE_OVERRIDE": EnvVar(
        name="CAPTCHA_CODE_OVERRIDE",
        default="",
        description=(
            "Fixed image captcha code for local development and automated tests.\n"
            "It takes effect only when ENV is a development or test value such as\n"
            "development; any other value, including the default production,\n"
            "ignores it."
        ),
        group="auth",
    ),
    "GOOGLE_OAUTH_CLIENT_ID": EnvVar(
        name="GOOGLE_OAUTH_CLIENT_ID",
        default="",
        description="OAuth client ID issued by Google",
        group="auth",
    ),
    "GOOGLE_OAUTH_CLIENT_SECRET": EnvVar(
        name="GOOGLE_OAUTH_CLIENT_SECRET",
        default="",
        description="OAuth client secret issued by Google",
        secret=True,
        group="auth",
    ),
    "GOOGLE_OAUTH_REDIRECT_URI": EnvVar(
        name="GOOGLE_OAUTH_REDIRECT_URI",
        default="",
        description=(
            "Shared Google OAuth callback URL for every domain this deployment "
            "serves. Google does not accept wildcards in a client's authorized "
            "redirect URIs, so pinning one callback here keeps white-label "
            "domains from each needing their own entry; the browser is handed "
            "back to the domain it started from afterwards. Leave empty to "
            "derive the callback from the requested origin."
        ),
        group="auth",
    ),
    "GOOGLE_OAUTH_TOKEN_ENDPOINT": EnvVar(
        name="GOOGLE_OAUTH_TOKEN_ENDPOINT",
        default="https://oauth2.googleapis.com/token",
        description=(
            "Google OAuth token endpoint URL used by the backend to exchange auth codes."
        ),
        group="auth",
    ),
    "GOOGLE_OAUTH_USERINFO_ENDPOINT": EnvVar(
        name="GOOGLE_OAUTH_USERINFO_ENDPOINT",
        default="https://openidconnect.googleapis.com/v1/userinfo",
        description="Google OpenID Connect userinfo endpoint URL used by the backend.",
        group="auth",
    ),
    "MAIL_CODE_EXPIRE_TIME": EnvVar(
        name="MAIL_CODE_EXPIRE_TIME",
        default=300,
        type=int,
        description="The expiration time of the email verification code (seconds)",
        group="auth",
    ),
    "MAIL_CODE_INTERVAL": EnvVar(
        name="MAIL_CODE_INTERVAL",
        default=60,
        type=int,
        description="The interval time for sending emails",
        group="auth",
    ),
    "SMS_CODE_INTERVAL": EnvVar(
        name="SMS_CODE_INTERVAL",
        default=60,
        type=int,
        description="The minimum interval time for sending text messages to the same mobile phone number",
        group="auth",
    ),
    "IP_MAIL_LIMIT_COUNT": EnvVar(
        name="IP_MAIL_LIMIT_COUNT",
        default=10,
        type=int,
        description="The maximum number of allowed sends",
        group="auth",
    ),
    "IP_MAIL_LIMIT_TIME": EnvVar(
        name="IP_MAIL_LIMIT_TIME",
        default=3600,
        type=int,
        description="The time window for statistics of the number of sends by IP (seconds)",
        group="auth",
    ),
    "IP_SMS_LIMIT_COUNT": EnvVar(
        name="IP_SMS_LIMIT_COUNT",
        default=10,
        type=int,
        description="The maximum number of times IP can send text messages",
        group="auth",
    ),
    "IP_SMS_LIMIT_TIME": EnvVar(
        name="IP_SMS_LIMIT_TIME",
        default=3600,
        type=int,
        description="The time window for statistics of the number of text messages sent by IP (seconds)",
        group="auth",
    ),
    "IP_BAN_TIME": EnvVar(
        name="IP_BAN_TIME",
        default=86400,
        type=int,
        description="IP ban time (seconds)",
        group="auth",
    ),
    "UNIVERSAL_VERIFICATION_CODE": EnvVar(
        name="UNIVERSAL_VERIFICATION_CODE",
        required=False,
        description=(
            "Universal verification code for local development and testing.\n"
            "**SECURITY WARNING:** While active, anyone who knows it can pass\n"
            "verification for any account. It takes effect only when ENV is a\n"
            "development or test value such as development; any other value,\n"
            "including the default production, ignores it. Never enable it on\n"
            "a publicly reachable instance."
        ),
        group="auth",
    ),
    "ADMIN_LOGIN_GRANT_CREATOR_WITH_DEMO": EnvVar(
        name="ADMIN_LOGIN_GRANT_CREATOR_WITH_DEMO",
        default=True,
        type=bool,
        description=(
            "When enabled, users logging in from the admin interface are "
            "automatically marked as creators and granted demo course "
            "permissions (DEMO_SHIFU_BID / DEMO_EN_SHIFU_BID if configured). "
            "Intended for demo and staging environments only."
        ),
        group="auth",
    ),
    # Payment Providers
    "ALIPAY_APP_ID": EnvVar(
        name="ALIPAY_APP_ID",
        default="",
        description="Alipay Open Platform application identifier",
        group="payment",
    ),
    "ALIPAY_APP_PRIVATE_KEY_PATH": EnvVar(
        name="ALIPAY_APP_PRIVATE_KEY_PATH",
        default="",
        description="Filesystem path to the Alipay application private key",
        secret=True,
        group="payment",
    ),
    "ALIPAY_APP_PRIVATE_KEY": EnvVar(
        name="ALIPAY_APP_PRIVATE_KEY",
        default="",
        description="Inline Alipay application private key for per-owner SaaS configuration",
        secret=True,
        group="payment",
    ),
    "ALIPAY_PUBLIC_KEY_PATH": EnvVar(
        name="ALIPAY_PUBLIC_KEY_PATH",
        default="",
        description="Filesystem path to the Alipay platform public key",
        group="payment",
    ),
    "ALIPAY_PUBLIC_KEY": EnvVar(
        name="ALIPAY_PUBLIC_KEY",
        default="",
        description="Inline Alipay public key for per-owner SaaS configuration",
        secret=True,
        group="payment",
    ),
    "ALIPAY_GATEWAY_URL": EnvVar(
        name="ALIPAY_GATEWAY_URL",
        default="https://openapi.alipay.com/gateway.do",
        description="Alipay OpenAPI gateway URL",
        group="payment",
    ),
    "ALIPAY_WEBHOOK_URL": EnvVar(
        name="ALIPAY_WEBHOOK_URL",
        default="",
        description="Per-owner Alipay notification URL override",
        group="payment",
    ),
    "WECHATPAY_APP_ID": EnvVar(
        name="WECHATPAY_APP_ID",
        default="",
        description="WeChat Pay app identifier, defaults to WECHAT_APP_ID if empty",
        group="payment",
    ),
    "WECHATPAY_MCH_ID": EnvVar(
        name="WECHATPAY_MCH_ID",
        default="",
        description="WeChat Pay merchant identifier",
        group="payment",
    ),
    "WECHATPAY_BASE_URL": EnvVar(
        name="WECHATPAY_BASE_URL",
        default="https://api.mch.weixin.qq.com",
        description="WeChat Pay API base URL",
        group="payment",
    ),
    "WECHATPAY_WEBHOOK_URL": EnvVar(
        name="WECHATPAY_WEBHOOK_URL",
        default="",
        description="Per-owner WeChat Pay notification URL override",
        group="payment",
    ),
    "WECHATPAY_API_V3_KEY": EnvVar(
        name="WECHATPAY_API_V3_KEY",
        default="",
        description="WeChat Pay API v3 key used to decrypt notifications",
        secret=True,
        group="payment",
    ),
    "WECHATPAY_MERCHANT_SERIAL_NO": EnvVar(
        name="WECHATPAY_MERCHANT_SERIAL_NO",
        default="",
        description="WeChat Pay merchant certificate serial number",
        group="payment",
    ),
    "WECHATPAY_PRIVATE_KEY_PATH": EnvVar(
        name="WECHATPAY_PRIVATE_KEY_PATH",
        default="",
        description="Filesystem path to the WeChat Pay merchant private key",
        secret=True,
        group="payment",
    ),
    "WECHATPAY_PRIVATE_KEY": EnvVar(
        name="WECHATPAY_PRIVATE_KEY",
        default="",
        description="Inline WeChat Pay merchant private key for per-owner SaaS configuration",
        secret=True,
        group="payment",
    ),
    "WECHATPAY_PLATFORM_CERT_PATH": EnvVar(
        name="WECHATPAY_PLATFORM_CERT_PATH",
        default="",
        description="Filesystem path to the WeChat Pay platform certificate for notification verification",
        group="payment",
    ),
    "WECHATPAY_PLATFORM_CERT": EnvVar(
        name="WECHATPAY_PLATFORM_CERT",
        default="",
        description="Inline WeChat Pay platform certificate for per-owner SaaS configuration",
        secret=True,
        group="payment",
    ),
    "WECHATPAY_PUBLIC_KEY_ID": EnvVar(
        name="WECHATPAY_PUBLIC_KEY_ID",
        default="",
        description="WeChat Pay public key ID (PUB_KEY_ID_...) for merchants using public key verification",
        group="payment",
    ),
    "WECHATPAY_PUBLIC_KEY_PATH": EnvVar(
        name="WECHATPAY_PUBLIC_KEY_PATH",
        default="",
        description="Filesystem path to the WeChat Pay public key for notification verification",
        group="payment",
    ),
    "WECHATPAY_PUBLIC_KEY": EnvVar(
        name="WECHATPAY_PUBLIC_KEY",
        default="",
        description="Inline WeChat Pay public key for notification verification",
        secret=True,
        group="payment",
    ),
    "STRIPE_SECRET_KEY": EnvVar(
        name="STRIPE_SECRET_KEY",
        default="",
        description="Stripe secret API key for server-side requests",
        secret=True,
        group="payment",
    ),
    "STRIPE_PUBLISHABLE_KEY": EnvVar(
        name="STRIPE_PUBLISHABLE_KEY",
        default="",
        description="Stripe publishable key shared with client applications",
        group="payment",
    ),
    "STRIPE_WEBHOOK_SECRET": EnvVar(
        name="STRIPE_WEBHOOK_SECRET",
        default="",
        description="Stripe webhook signing secret",
        secret=True,
        group="payment",
    ),
    "STRIPE_API_VERSION": EnvVar(
        name="STRIPE_API_VERSION",
        default="",
        description="Stripe API version to lock requests against",
        group="payment",
    ),
    "STRIPE_DEFAULT_CURRENCY": EnvVar(
        name="STRIPE_DEFAULT_CURRENCY",
        default="usd",
        description="Default currency code used for Stripe payments",
        group="payment",
    ),
    "STRIPE_WECHAT_PAY_ENABLED": EnvVar(
        name="STRIPE_WECHAT_PAY_ENABLED",
        default=False,
        type=bool,
        description="Enable WeChat Pay",
        group="payment",
    ),
    "STRIPE_ALIPAY_ENABLED": EnvVar(
        name="STRIPE_ALIPAY_ENABLED",
        default=False,
        type=bool,
        description="Enable Alipay for Stripe",
        group="payment",
    ),
    "PAYMENT_CHANNELS_ENABLED": EnvVar(
        name="PAYMENT_CHANNELS_ENABLED",
        default="",
        description=(
            "Comma-separated list of enabled payment providers: alipay, "
            "wechatpay, stripe. Empty enables every provider whose complete "
            "credentials are configured."
        ),
        group="payment",
    ),
    "PAY_ORDER_EXPIRE_TIME": EnvVar(
        name="PAY_ORDER_EXPIRE_TIME",
        default=600,
        type=int,
        description="Order expiration time in seconds before a new order is created",
        group="payment",
    ),
    # Alibaba Cloud Configuration
    "ALIBABA_CLOUD_SMS_ACCESS_KEY_ID": EnvVar(
        name="ALIBABA_CLOUD_SMS_ACCESS_KEY_ID",
        default="",
        description="Alibaba Cloud settings for sending SMS and uploading files",
        secret=True,
        group="alibaba_cloud",
    ),
    "ALIBABA_CLOUD_SMS_ACCESS_KEY_SECRET": EnvVar(
        name="ALIBABA_CLOUD_SMS_ACCESS_KEY_SECRET",
        default="",
        description="Alibaba Cloud SMS Access Key Secret",
        secret=True,
        group="alibaba_cloud",
    ),
    "ALIBABA_CLOUD_SMS_SIGN_NAME": EnvVar(
        name="ALIBABA_CLOUD_SMS_SIGN_NAME",
        default="",
        description="Alibaba Cloud SMS sign name",
        group="alibaba_cloud",
    ),
    "ALIBABA_CLOUD_SMS_TEMPLATE_CODE": EnvVar(
        name="ALIBABA_CLOUD_SMS_TEMPLATE_CODE",
        default="",
        description="Alibaba Cloud SMS template code",
        group="alibaba_cloud",
    ),
    "ALIBABA_CLOUD_SMS_SUBSCRIPTION_SUCCESS_TEMPLATE_CODE": EnvVar(
        name="ALIBABA_CLOUD_SMS_SUBSCRIPTION_SUCCESS_TEMPLATE_CODE",
        default="",
        description="Alibaba Cloud SMS template code for billing subscription success notifications",
        group="alibaba_cloud",
    ),
    "ALIBABA_CLOUD_OSS_ACCESS_KEY_ID": EnvVar(
        name="ALIBABA_CLOUD_OSS_ACCESS_KEY_ID",
        default="",
        description="Alibaba Cloud OSS Access Key ID",
        secret=True,
        group="alibaba_cloud",
    ),
    "ALIBABA_CLOUD_OSS_ACCESS_KEY_SECRET": EnvVar(
        name="ALIBABA_CLOUD_OSS_ACCESS_KEY_SECRET",
        default="",
        description="Alibaba Cloud OSS Access Key Secret",
        secret=True,
        group="alibaba_cloud",
    ),
    "ALIBABA_CLOUD_OSS_ENDPOINT": EnvVar(
        name="ALIBABA_CLOUD_OSS_ENDPOINT",
        default="oss-cn-beijing.aliyuncs.com",
        description="Alibaba Cloud OSS endpoint",
        group="alibaba_cloud",
    ),
    "ALIBABA_CLOUD_OSS_BUCKET": EnvVar(
        name="ALIBABA_CLOUD_OSS_BUCKET",
        default="",
        description="Alibaba Cloud OSS bucket name",
        group="alibaba_cloud",
    ),
    "ALIBABA_CLOUD_OSS_BASE_URL": EnvVar(
        name="ALIBABA_CLOUD_OSS_BASE_URL",
        default="",
        description="Alibaba Cloud OSS base URL",
        group="alibaba_cloud",
    ),
    "ALIBABA_CLOUD_OSS_COURSES_ACCESS_KEY_ID": EnvVar(
        name="ALIBABA_CLOUD_OSS_COURSES_ACCESS_KEY_ID",
        default="",
        description="Alibaba Cloud OSS Courses Access Key ID",
        secret=True,
        group="alibaba_cloud",
    ),
    "ALIBABA_CLOUD_OSS_COURSES_ACCESS_KEY_SECRET": EnvVar(
        name="ALIBABA_CLOUD_OSS_COURSES_ACCESS_KEY_SECRET",
        default="",
        description="Alibaba Cloud OSS Courses Access Key Secret",
        secret=True,
        group="alibaba_cloud",
    ),
    "ALIBABA_CLOUD_OSS_COURSES_ENDPOINT": EnvVar(
        name="ALIBABA_CLOUD_OSS_COURSES_ENDPOINT",
        default="oss-cn-beijing.aliyuncs.com",
        description="Alibaba Cloud OSS Courses endpoint",
        group="alibaba_cloud",
    ),
    "ALIBABA_CLOUD_OSS_COURSES_BUCKET": EnvVar(
        name="ALIBABA_CLOUD_OSS_COURSES_BUCKET",
        default="",
        description="Alibaba Cloud OSS Courses bucket name",
        group="alibaba_cloud",
    ),
    "ALIBABA_CLOUD_OSS_COURSES_URL": EnvVar(
        name="ALIBABA_CLOUD_OSS_COURSES_URL",
        default="",
        description="Alibaba Cloud OSS Courses URL",
        group="alibaba_cloud",
    ),
    # Monitoring and Tracking
    "LANGFUSE_PUBLIC_KEY": EnvVar(
        name="LANGFUSE_PUBLIC_KEY",
        default="",
        description="Langfuse settings for tracking LLM",
        secret=True,
        group="monitoring",
    ),
    "LANGFUSE_SECRET_KEY": EnvVar(
        name="LANGFUSE_SECRET_KEY",
        default="",
        description="Langfuse secret key for LLM tracking",
        secret=True,
        group="monitoring",
    ),
    "LANGFUSE_HOST": EnvVar(
        name="LANGFUSE_HOST",
        default="",
        description="Langfuse host URL",
        group="monitoring",
    ),
    "OBSERVABILITY_TRACES_ENABLED": EnvVar(
        name="OBSERVABILITY_TRACES_ENABLED",
        default=False,
        type=bool,
        description="Enable runtime HTTP traces exported through OTLP.",
        group="monitoring",
    ),
    "OTEL_EXPORTER_OTLP_ENDPOINT": EnvVar(
        name="OTEL_EXPORTER_OTLP_ENDPOINT",
        default="",
        description="OTLP HTTP endpoint for runtime traces (for example the local OTEL collector).",
        group="monitoring",
    ),
    "OTEL_SERVICE_NAME": EnvVar(
        name="OTEL_SERVICE_NAME",
        default="ai-shifu-api",
        description="Service name reported to the local runtime observability stack.",
        group="monitoring",
    ),
    "OTEL_TRACE_SAMPLE_RATE": EnvVar(
        name="OTEL_TRACE_SAMPLE_RATE",
        default=1.0,
        type=float,
        description="Sampling rate for runtime HTTP traces (0.0 to 1.0).",
        group="monitoring",
    ),
    "INTERNAL_OBSERVABILITY_HEALTH_PATH": EnvVar(
        name="INTERNAL_OBSERVABILITY_HEALTH_PATH",
        default="/internal/observability/health",
        description="Local observability health endpoint path for the dev harness.",
        group="monitoring",
    ),
    "VERSION": EnvVar(
        name="VERSION",
        default="dev",
        description="Service version reported in the OpenTelemetry resource",
        group="monitoring",
    ),
    # Content Detection
    "CHECK_PROVIDER": EnvVar(
        name="CHECK_PROVIDER",
        default="ilivedata",
        description="Content detection provider",
        group="content_detection",
    ),
    "ILIVEDATA_PID": EnvVar(
        name="ILIVEDATA_PID",
        default="",
        description="ILIVEDATA project ID",
        group="content_detection",
    ),
    "ILIVEDATA_SECRET_KEY": EnvVar(
        name="ILIVEDATA_SECRET_KEY",
        default="",
        description="ILIVEDATA secret key",
        secret=True,
        group="content_detection",
    ),
    "ILIVEDATA_TIMEOUT_SECONDS": EnvVar(
        name="ILIVEDATA_TIMEOUT_SECONDS",
        default=5,
        type=int,
        description="Timeout in seconds for ILIVEDATA text moderation requests",
        group="content_detection",
    ),
    "NETEASE_YIDUN_SECRET_ID": EnvVar(
        name="NETEASE_YIDUN_SECRET_ID",
        default="",
        description="Netease Yidun secret ID",
        secret=True,
        group="content_detection",
    ),
    "NETEASE_YIDUN_SECRET_KEY": EnvVar(
        name="NETEASE_YIDUN_SECRET_KEY",
        default="",
        description="Netease Yidun secret key",
        secret=True,
        group="content_detection",
    ),
    "NETEASE_YIDUN_BUSINESS_ID": EnvVar(
        name="NETEASE_YIDUN_BUSINESS_ID",
        default="",
        description="Netease Yidun business ID",
        group="content_detection",
    ),
    "NETEASE_YIDUN_TIMEOUT_SECONDS": EnvVar(
        name="NETEASE_YIDUN_TIMEOUT_SECONDS",
        default=5,
        type=int,
        description="Timeout in seconds for Netease Yidun text moderation requests",
        group="content_detection",
    ),
    # Feishu Integration
    "FEISHU_LOG_WEBHOOK_URL": EnvVar(
        name="FEISHU_LOG_WEBHOOK_URL",
        default="",
        description="Feishu bot webhook that receives application error logs",
        secret=True,
        group="integrations",
    ),
    "FEISHU_NOTIFY_URL": EnvVar(
        name="FEISHU_NOTIFY_URL",
        default="",
        description="Feishu bot webhook for operational notifications",
        secret=True,
        group="integrations",
    ),
    # Email Configuration
    "SMTP_PORT": EnvVar(
        name="SMTP_PORT",
        default=25,
        type=int,
        description="SMTP server port",
        group="email",
        validator=lambda x: 1 <= int(x) <= 65535,
    ),
    "SMTP_USERNAME": EnvVar(
        name="SMTP_USERNAME", default="", description="SMTP username", group="email"
    ),
    "SMTP_SERVER": EnvVar(
        name="SMTP_SERVER", default="", description="SMTP server address", group="email"
    ),
    "SMTP_PASSWORD": EnvVar(
        name="SMTP_PASSWORD",
        default="",
        description="SMTP password",
        secret=True,
        group="email",
    ),
    "SMTP_SENDER": EnvVar(
        name="SMTP_SENDER",
        default="",
        description="SMTP sender email address",
        group="email",
    ),
    "SMTP_SENDER_NAME": EnvVar(
        name="SMTP_SENDER_NAME",
        default="",
        description="Optional SMTP sender display name",
        group="email",
    ),
    # Flask Configuration
    "FLASK_APP": EnvVar(
        name="FLASK_APP",
        default="app.py",
        description="Flask application entry point",
        group="flask",
    ),
    "SERVER_SOFTWARE": EnvVar(
        name="SERVER_SOFTWARE",
        default="",
        description="Server software identification (e.g., gunicorn)",
        group="flask",
    ),
    "PATH_PREFIX": EnvVar(
        name="PATH_PREFIX", default="/api", description="API path prefix", group="flask"
    ),
    "SWAGGER_ENABLED": EnvVar(
        name="SWAGGER_ENABLED",
        default=False,
        type=bool,
        description="Enable Swagger API documentation",
        group="flask",
    ),
    "MODE": EnvVar(
        name="MODE", default="api", description="Application mode", group="flask"
    ),
    "ENV": EnvVar(
        name="ENV",
        default="production",
        description="Environment (development/production)",
        group="flask",
    ),
    # Testing Configuration
    # Minimum Shifu Price
    "MIN_SHIFU_PRICE": EnvVar(
        name="MIN_SHIFU_PRICE",
        default=Decimal("0.5"),
        type=Decimal,
        validator=_is_valid_nonnegative_cent_amount,
        description="Minimum positive price of shifu; zero is free",
        group="shifu",
    ),
    "DEFAULT_SHIFU_PRICE": EnvVar(
        name="DEFAULT_SHIFU_PRICE",
        default=Decimal("0.5"),
        type=Decimal,
        validator=_is_valid_nonnegative_cent_amount,
        description="Default price assigned to a new shifu",
        group="shifu",
    ),
    "LESSON_RESET_LIMIT": EnvVar(
        name="LESSON_RESET_LIMIT",
        default=0,
        type=int,
        validator=lambda value: int(value) >= 0,
        description=(
            "Maximum effective resets a learner may perform on one lesson of a "
            "course. 0 disables the limit. Course owners and active collaborators "
            "are exempt; preview resets are never counted. Usage is persisted in "
            "learn_lesson_reset_records."
        ),
        group="shifu",
    ),
    # TTS Configuration
    "MINIMAX_API_KEY": EnvVar(
        name="MINIMAX_API_KEY",
        default="",
        description="Minimax API key for TTS synthesis",
        secret=True,
        group="tts",
    ),
    "MINIMAX_GROUP_ID": EnvVar(
        name="MINIMAX_GROUP_ID",
        default="",
        description="Minimax group ID for API access",
        group="tts",
    ),
    "ELEVENLABS_API_KEY": EnvVar(
        name="ELEVENLABS_API_KEY",
        default="",
        description="ElevenLabs API key for TTS synthesis",
        secret=True,
        group="tts",
    ),
    "ELEVENLABS_TTS_VOICES_JSON": EnvVar(
        name="ELEVENLABS_TTS_VOICES_JSON",
        default="",
        description=(
            "JSON array of approved ElevenLabs voices. Each item must contain "
            'non-empty value and label fields, e.g. [{"value":"voice_id",'
            '"label":"Display name"}].'
        ),
        group="tts",
        required=False,
    ),
    "GEMINI_TTS_ENABLED": EnvVar(
        name="GEMINI_TTS_ENABLED",
        default=False,
        type=bool,
        description=(
            "Expose Google Gemini as a TTS provider. Synthesis reuses "
            "GEMINI_API_KEY, so this explicit switch keeps deployments that "
            "only use Gemini for LLM calls from listing it as a voice option."
        ),
        group="tts",
    ),
    "GEMINI_TTS_API_URL": EnvVar(
        name="GEMINI_TTS_API_URL",
        default="https://generativelanguage.googleapis.com/v1beta",
        description=(
            "Base URL of the Gemini generateContent API used for speech "
            "synthesis. Independent of GEMINI_API_BASE, which configures the "
            "LiteLLM chat endpoint."
        ),
        group="tts",
    ),
    "GEMINI_TTS_VOICES_JSON": EnvVar(
        name="GEMINI_TTS_VOICES_JSON",
        default="",
        description=(
            "Optional JSON array narrowing or relabeling the built-in Gemini "
            "prebuilt voices. Each item must contain non-empty value and label "
            'fields, e.g. [{"value":"Kore","label":"Kore (Firm)"}]. The value '
            "must be a prebuilt voice name; empty exposes every built-in voice."
        ),
        group="tts",
        required=False,
    ),
    "TTS_MAX_SEGMENT_CHARS": EnvVar(
        name="TTS_MAX_SEGMENT_CHARS",
        default=300,
        type=int,
        description="Maximum characters per TTS segment",
        group="tts",
    ),
    "TTS_ALLOWED_MODELS": EnvVar(
        name="TTS_ALLOWED_MODELS",
        default=[],
        type=list,
        description=(
            "Comma separated list of allowed TTS models to expose in UI. "
            "Use provider/model format, e.g. minimax/speech-01-turbo. "
            "Use provider/default for providers without model selection. "
            "When empty, all detected TTS models are shown."
        ),
        group="tts",
        required=False,
    ),
    "TTS_DEFAULT_MODEL": EnvVar(
        name="TTS_DEFAULT_MODEL",
        default="",
        description=(
            "Default TTS model preselected by editor UI and CLI when the "
            "creator has not explicitly chosen one. Use provider/model format, "
            "e.g. tencent_texttovoice/large-model; use provider/default for "
            "providers without model selection. Must be one of the exposed "
            "model options (TTS_ALLOWED_MODELS when set); empty or invalid "
            "values fall back to the first option. Only marks is_default in "
            "the TTS config payload; it does not relax strict runtime TTS "
            "validation."
        ),
        group="tts",
        required=False,
    ),
    "TTS_ALLOWED_MODEL_DISPLAY_NAMES_JSON": EnvVar(
        name="TTS_ALLOWED_MODEL_DISPLAY_NAMES_JSON",
        default="",
        description=(
            "Optional JSON object for localized TTS model display names. "
            "Keys must match TTS_ALLOWED_MODELS provider/model values; values "
            'may be locale maps like {"zh-CN":"名称","en-US":"Name"}.'
        ),
        group="tts",
        required=False,
    ),
    "TTS_CHARS_PER_LLM_TOKEN": EnvVar(
        name="TTS_CHARS_PER_LLM_TOKEN",
        default=0.216,
        type=float,
        description=(
            "TTS characters synthesized per LLM output token in a task, used to "
            "put TTS (billed per character) and LLM (billed per token) on one "
            "shared 1x anchor. Default 0.216 = omega(13.5%) x 1.6 chars/token. "
            "The picker multiplier is TTS char cost x this factor / the fixed "
            "LLM_CREDIT_1X_PER_1000_OUTPUT_TOKENS anchor, so TTS tiers stay on "
            "the same scale as LLM model multipliers without depending on any "
            "configured model price."
        ),
        group="tts",
    ),
    "MINIMAX_TTS_SAMPLE_RATE": EnvVar(
        name="MINIMAX_TTS_SAMPLE_RATE",
        default=24000,
        type=int,
        description="TTS audio sample rate (8000-44100)",
        group="tts",
    ),
    "MINIMAX_TTS_BITRATE": EnvVar(
        name="MINIMAX_TTS_BITRATE",
        default=128000,
        type=int,
        description="TTS audio bitrate (32000-256000)",
        group="tts",
    ),
    "MINIMAX_TTS_RPM_LIMIT": EnvVar(
        name="MINIMAX_TTS_RPM_LIMIT",
        default=0,
        type=int,
        description=(
            "Fallback MiniMax TTS RPM queue limit for models without a known "
            "tier or explicit override; 0 disables queue gating"
        ),
        group="tts",
    ),
    "MINIMAX_TTS_RPM_LIMITS": EnvVar(
        name="MINIMAX_TTS_RPM_LIMITS",
        default="",
        type=str,
        description=(
            "Optional JSON map of MiniMax TTS model -> RPM limit that overrides "
            'the per-tier defaults (e.g. {"speech-2.8-hd": 20})'
        ),
        group="tts",
        validator=_is_valid_rpm_limits_json,
    ),
    "MINIMAX_TTS_QUEUE_MAX_WAIT_SECONDS": EnvVar(
        name="MINIMAX_TTS_QUEUE_MAX_WAIT_SECONDS",
        default=10,
        type=int,
        description="Maximum seconds a MiniMax TTS request waits in the RPM queue",
        group="tts",
    ),
    "MAX_PARALLEL_TTS_SYNTH_COUNT": EnvVar(
        name="MAX_PARALLEL_TTS_SYNTH_COUNT",
        default=6,
        type=int,
        description=(
            "Max concurrent block-audio TTS syntheses per (user, outline); "
            "0 disables the concurrency cap"
        ),
        group="tts",
    ),
    # Volcengine TTS Configuration
    "VOLCENGINE_TTS_API_KEY": EnvVar(
        name="VOLCENGINE_TTS_API_KEY",
        default="",
        description="Doubao Speech console API key for Volcengine WebSocket synthesis and cloned voice verification",
        secret=True,
        group="tts",
    ),
    "VOLCENGINE_TTS_SAMPLE_RATE": EnvVar(
        name="VOLCENGINE_TTS_SAMPLE_RATE",
        default=24000,
        type=int,
        description="Volcengine TTS audio sample rate (8000-48000)",
        group="tts",
    ),
    "VOLCENGINE_TTS_BITRATE": EnvVar(
        name="VOLCENGINE_TTS_BITRATE",
        default=128000,
        type=int,
        description="Volcengine TTS audio bitrate",
        group="tts",
    ),
    # Baidu TTS Configuration
    "BAIDU_TTS_API_KEY": EnvVar(
        name="BAIDU_TTS_API_KEY",
        default="",
        description="Baidu TTS API Key",
        secret=True,
        group="tts",
    ),
    "BAIDU_TTS_SECRET_KEY": EnvVar(
        name="BAIDU_TTS_SECRET_KEY",
        default="",
        description="Baidu TTS Secret Key",
        secret=True,
        group="tts",
    ),
    # Aliyun TTS Configuration
    "ALIYUN_TTS_APPKEY": EnvVar(
        name="ALIYUN_TTS_APPKEY",
        default="",
        description="Aliyun TTS Appkey from Intelligent Speech Interaction console",
        secret=True,
        group="tts",
    ),
    "ALIYUN_AK_ID": EnvVar(
        name="ALIYUN_AK_ID",
        default="",
        description="Aliyun AccessKey ID used to create temporary NLS tokens via OpenAPI (CreateToken)",
        secret=True,
        group="tts",
    ),
    "ALIYUN_AK_SECRET": EnvVar(
        name="ALIYUN_AK_SECRET",
        default="",
        description="Aliyun AccessKey Secret used to create temporary NLS tokens via OpenAPI (CreateToken)",
        secret=True,
        group="tts",
    ),
    "ALIYUN_TTS_TOKEN": EnvVar(
        name="ALIYUN_TTS_TOKEN",
        default="",
        description="Aliyun NLS access token (manual override; if empty the backend auto-fetches and caches a temporary token)",
        secret=True,
        group="tts",
    ),
    "ALIYUN_TTS_REGION": EnvVar(
        name="ALIYUN_TTS_REGION",
        default="shanghai",
        description="Aliyun TTS region (shanghai, beijing, shenzhen)",
        group="tts",
    ),
    "ALIYUN_TTS_SAMPLE_RATE": EnvVar(
        name="ALIYUN_TTS_SAMPLE_RATE",
        default=16000,
        type=int,
        description="Aliyun TTS sample rate (8000, 16000, 24000)",
        group="tts",
    ),
    # Tencent TTS Configuration
    "TENCENT_TTS_APP_ID": EnvVar(
        name="TENCENT_TTS_APP_ID",
        default="",
        description="Tencent Cloud TTS AppId",
        group="tts",
    ),
    "TENCENT_TTS_SECRET_ID": EnvVar(
        name="TENCENT_TTS_SECRET_ID",
        default="",
        description="Tencent Cloud TTS SecretId",
        secret=True,
        group="tts",
    ),
    "TENCENT_TTS_SECRET_KEY": EnvVar(
        name="TENCENT_TTS_SECRET_KEY",
        default="",
        description="Tencent Cloud TTS SecretKey",
        secret=True,
        group="tts",
    ),
}

# Derived Redis prefixes built from REDIS_KEY_PREFIX
REDIS_KEY_SUFFIXES: dict[str, str] = {
    "REDIS_KEY_PREFIX_USER": "user:",
    "REDIS_KEY_PREFIX_RESET_PWD": "reset_pwd:",
    "REDIS_KEY_PREFIX_PHONE": "phone:",
    "REDIS_KEY_PREFIX_PHONE_CODE": "phone_code:",
    "REDIS_KEY_PREFIX_CAPTCHA": "captcha:",
    "REDIS_KEY_PREFIX_CAPTCHA_TICKET": "captcha_ticket:",
    "REDIS_KEY_PREFIX_MAIL_CODE": "mail_code:",
    "REDIS_KEY_PREFIX_MAIL_LIMIT": "mail_limit:",
    "REDIS_KEY_PREFIX_PHONE_LIMIT": "phone_limit:",
    "REDIS_KEY_PREFIX_IP_BAN": "ip_ban:",
    "REDIS_KEY_PREFIX_IP_LIMIT": "ip_limit:",
    "REDIS_KEY_PREFIX_DEVICE_AUTH": "device_auth:",
    "REDIS_KEY_PREFIX_DEVICE_USER_CODE": "device_user_code:",
}


def _llm_model_1_route_problem(model: object) -> str | None:
    """Explain why LLM_MODEL_1_ID cannot be served, or return None."""
    if not str(model or "").strip():
        return None  # Reported as a missing serving variable when required.
    from flaskr.common.llm_routing import resolve_route

    route = resolve_route(model)
    if route is None:
        return (
            f"LLM_MODEL_1_ID {model!r} is not a model id LiteLLM recognizes; "
            "use LiteLLM's provider/model form"
        )
    if not route.configured:
        return (
            f"LLM_MODEL_1_ID {model!r} uses LiteLLM provider {route.provider!r}; "
            f"set {', '.join(route.missing_credentials)}"
        )
    if route.unverified_missing_credentials:
        logging.getLogger(__name__).warning(
            "LLM_MODEL_1_ID %r uses LiteLLM provider %r, and LiteLLM reports %s "
            "unset. LiteLLM may not need them; if it does, requests to this "
            "model fail until they are set.",
            model,
            route.provider,
            ", ".join(route.unverified_missing_credentials),
        )
    return None


def _llm_model_1_config_problem(*, required: bool) -> str | None:
    """Return the LLM_MODEL_1_ID problem for bootstrap or serving, if any."""
    raw_model_1 = str(os.environ.get("LLM_MODEL_1_ID") or "")
    model_1 = __ENHANCED_CONFIG__._interpolate(raw_model_1)
    if raw_model_1.strip() and not model_1.strip():
        return f"LLM_MODEL_1_ID {raw_model_1.strip()!r} expands to an empty value"
    if not model_1.strip():
        if not required:
            return None
        description = ENV_VARS["LLM_MODEL_1_ID"].description
        return (
            "Missing required environment variables (must be set in environment):\n"
            f"- LLM_MODEL_1_ID: {description}"
        )
    return _llm_model_1_route_problem(model_1)


def validate_serving_llm_config() -> None:
    """Require a routable LLM_MODEL_1_ID before the API or Celery serves traffic."""
    problem = _llm_model_1_config_problem(required=True)
    if problem:
        raise EnvironmentConfigError(problem)


def _cli_tokens(argv: Sequence[str]) -> list[str]:
    """Return argv tokens after a Python ``-m`` launcher, if present."""
    tokens = [str(arg) for arg in argv]
    if (
        len(tokens) >= 3
        and Path(tokens[0]).name.lower().startswith("python")
        and tokens[1] == "-m"
    ):
        return tokens[2:]
    return tokens


def _is_flask_cli_launcher(launcher: str) -> bool:
    """Return whether argv[0] is the Flask console script or module file."""
    path = Path(launcher)
    name = path.name.lower()
    if name in {"flask", "flask.exe"} or name.startswith("flask"):
        return True
    # python -m flask sets argv[0] to flask/__main__.py, not "flask".
    return name == "__main__.py" and path.parent.name.lower() == "flask"


def _flask_cli_command(argv: Sequence[str]) -> str | None:
    """Return the Flask CLI command name, or None when this is not Flask."""
    tokens = _cli_tokens(argv)
    if not tokens:
        return None
    if not _is_flask_cli_launcher(tokens[0]):
        return None
    index = 1
    while index < len(tokens):
        token = tokens[index]
        if token in {"--app", "-A", "--env-file", "-e"}:
            index += 2
            continue
        if token.startswith("-"):
            index += 1
            continue
        return token
    return None


def current_process_requires_serving_llm_config(
    argv: Sequence[str] | None = None,
    *,
    main_module: bool = False,
) -> bool:
    """Return whether this process is starting the API and must have a model ID."""
    if main_module:
        return True
    tokens = _cli_tokens(sys.argv if argv is None else argv)
    if not tokens:
        return False
    launcher = Path(tokens[0])
    launcher_name = launcher.name.lower()
    launcher_parts = {part.lower() for part in launcher.parts}
    if launcher_name.startswith("gunicorn") or "gunicorn" in launcher_parts:
        return True
    return _flask_cli_command(tokens) == "run"


class EnhancedConfig:
    """Enhanced configuration management with validation and type safety."""

    def __init__(self, env_vars: dict[str, EnvVar]) -> None:
        """Register environment declarations with an empty, unvalidated cache."""
        self.env_vars = env_vars
        self._cache: dict[str, Any] = {}
        self._validated = False

    def validate_environment(self, allow_conversion_errors: bool = False) -> None:
        """Validate all required environment variables at startup."""
        errors = []
        missing_required = []
        validation_errors = []
        # Bootstrap may construct the app without a model ID. Serving entry
        # points call validate_serving_llm_config() before accepting traffic.
        llm_problem = _llm_model_1_config_problem(required=False)
        if llm_problem:
            errors.append(llm_problem)
        if (
            self.get("CREATOR_CUSTOMIZATION_ENABLED")
            and not str(self.get("CREATOR_INTEGRATION_ENCRYPTION_KEY") or "").strip()
        ):
            validation_errors.append(
                "- CREATOR_INTEGRATION_ENCRYPTION_KEY: required when "
                "CREATOR_CUSTOMIZATION_ENABLED is true"
            )
        for var_name, env_var in self.env_vars.items():
            # Check required variables (those with required=True)
            raw_value = os.environ.get(var_name)
            # Trim whitespace from environment variable values during validation
            if isinstance(raw_value, str):
                raw_value = raw_value.strip()

            if env_var.required and not raw_value:
                # LLM_MODEL_1_ID is required to serve, not to run migrations.
                if var_name == "LLM_MODEL_1_ID":
                    continue
                missing_required.append(f"- {var_name}: {env_var.description}")
                continue
            # Get value (from environment or default)
            value = raw_value or env_var.default
            # Validate value if present
            if value is not None and value != "":
                try:
                    converted_value = env_var.convert_type(value)
                    if not env_var.validate_value(converted_value):
                        validation_errors.append(
                            f"- {var_name}: Invalid value '{value}' - {env_var.description}"
                        )
                except Exception as e:
                    # For optional fields, log and continue; required fields remain fatal
                    if env_var.required or not allow_conversion_errors:
                        validation_errors.append(f"- {var_name}: {e!s}")
                    else:
                        logging.getLogger(__name__).warning(
                            "Non-fatal config conversion issue for %s: %s",
                            var_name,
                            str(e),
                        )
        if missing_required:
            errors.append(
                "Missing required environment variables (must be set in environment):\n"
                + "\n".join(missing_required)
            )
        if validation_errors:
            errors.append(
                "Invalid environment variable values:\n" + "\n".join(validation_errors)
            )
        if errors:
            raise EnvironmentConfigError("\n\n".join(errors))
        self._validated = True

    def get(self, key: str) -> object:
        """Get configuration value with type conversion."""
        if key in self._cache:
            return self._cache[key]
        if key in self.env_vars:
            env_var = self.env_vars[key]
            value = os.environ.get(key, env_var.default)
            # Trim whitespace from environment variable values
            if isinstance(value, str):
                value = value.strip()
            if value is None or value == "":
                value = env_var.default
            else:
                try:
                    value = env_var.convert_type(value)
                except Exception as e:
                    # Log warning about type conversion failure
                    logger = logging.getLogger(__name__)
                    logger.warning(
                        "Failed to convert environment variable '%s' with value '%s' to type %s. Using default value '%s'. Error: %s",
                        key,
                        value,
                        env_var.type.__name__,
                        env_var.default,
                        e,
                    )
                    value = env_var.default
            # Apply interpolation
            if isinstance(value, str):
                value = self._interpolate(value)
            self._cache[key] = value
            return value
        # Return None for unknown keys to allow fallback in Config class
        return None

    def get_str(self, key: str) -> str:
        """Get string configuration value."""
        value = self.get(key)
        return str(value) if value is not None else ""

    def get_int(self, key: str) -> int:
        """Get integer configuration value."""
        value = self.get(key)
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

    def get_bool(self, key: str) -> bool:
        """Get boolean configuration value."""
        value = self.get(key)
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.lower() in ("true", "1", "yes", "on")
        return bool(value) if value is not None else False

    def get_float(self, key: str) -> float:
        """Get float configuration value."""
        value = self.get(key)
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0

    def get_list(self, key: str) -> list[str]:
        """Get list configuration value (comma-separated)."""
        value = self.get(key)
        if value is None:
            return []
        if isinstance(value, list):
            return value
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return []

    def _interpolate(self, value: str) -> str:
        """Interpolate environment variables in format ${VAR_NAME}."""
        pattern = re.compile(r"\$\{([^}]+)\}")

        def replacer(match: re.Match[str]) -> str:
            var_name = match.group(1)
            return os.environ.get(var_name, match.group(0))

        return pattern.sub(replacer, value)

    def debug_print(self) -> None:
        """Print all configuration values (excluding secrets) for debugging."""
        print("\n=== Configuration Values ===")  # noqa: T201
        groups = {}
        for var_name, env_var in self.env_vars.items():
            if env_var.group not in groups:
                groups[env_var.group] = []
            value = self.get(var_name)
            display_value = "[REDACTED]" if env_var.secret and value else str(value)
            groups[env_var.group].append(f"  {var_name}: {display_value}")
        for group, items in sorted(groups.items()):
            print(f"\n[{group.upper()}]")  # noqa: T201
            for item in sorted(items):
                print(item)  # noqa: T201
        print("\n" + "=" * 30 + "\n")  # noqa: T201

    def export_env_example(self) -> str:
        """Export full environment variable definitions as .env.example format."""
        return self.export_env_example_filtered(filter_type="all")

    def export_env_example_filtered(self, filter_type: str = "all") -> str:
        """Export environment variable definitions as .env.example format with filtering.

        Args:
            filter_type: "all" for all variables, "required" for only required variables

        Returns:
            Formatted .env.example content as string

        """

        # Format values for .env output, handling lists as comma-separated strings
        def format_value(env_var: EnvVar, value: object) -> str:
            if value is None:
                return ""
            if env_var.type is list:
                if isinstance(value, list):
                    return ",".join(str(item) for item in value)
                return str(value)
            return str(value)

        if filter_type == "required":
            header_lines = [
                "# AI-Shifu Environment Configuration - REQUIRED VARIABLES",
                "# These are the bare minimum values that must be set.",
                "# Create configuration with python3 scripts/prepare_env.py from the repository root.",
                "# Set LLM_MODEL_1_ID before serving the API or Celery; no default. Names are optional and use IDs when blank.",
                "# Existing installs: see INSTALL_MANUAL.md#upgrading-to-numbered-models.\n",
            ]
        else:
            header_lines = [
                "# AI-Shifu Environment Configuration - COMPLETE SET",
                "# Run python3 scripts/prepare_env.py from the repository root to create docker/.env.",
                "# The installer generates SECRET_KEY once; existing configurations are never overwritten.",
                "# Configure a provider API key in the resulting file.",
                "# Set LLM_MODEL_1_ID before serving the API or Celery; no default. Names are optional and use IDs when blank.",
                "# Existing installs: see INSTALL_MANUAL.md#upgrading-to-numbered-models.\n",
            ]

        lines = header_lines
        groups = {}

        # Filter and group variables
        for env_var in self.env_vars.values():
            # Apply filter
            if filter_type == "required" and not env_var.required:
                continue

            if env_var.group not in groups:
                groups[env_var.group] = []
            groups[env_var.group].append(env_var)

        # Keep each numbered model's name and binding together in numeric order.
        model_order = {
            f"LLM_MODEL_{index}_{suffix}": f"LLM_MODEL_{index}_{position}"
            for index in range(1, 10)
            for position, suffix in enumerate(("NAME", "ID"))
        }

        # Generate output for each group
        for group, group_vars in sorted(groups.items()):
            # Skip empty groups
            if not group_vars:
                continue

            lines.append(f"\n#{'=' * 60}")
            lines.append(f"# {group.replace('_', ' ').title()}")
            lines.append(f"#{'=' * 60}\n")

            for env_var in sorted(
                group_vars, key=lambda x: model_order.get(x.name, x.name)
            ):
                example_value = (
                    env_var.example if env_var.example is not None else env_var.default
                )
                if env_var.description:
                    # Handle multi-line descriptions
                    description_lines = env_var.description.strip().split("\n")
                    for desc_line in description_lines:
                        lines.append(f"# {desc_line.strip()}")

                # Add metadata comments
                metadata = []
                if env_var.required:
                    metadata.append("REQUIRED - must be set")
                elif env_var.name in model_order and env_var.default is None:
                    if env_var.name.endswith("_NAME"):
                        model_id = env_var.name.removesuffix("_NAME") + "_ID"
                        metadata.append(f"Optional - defaults to {model_id}")
                    else:
                        metadata.append("Optional - no default")
                elif env_var.default is None:
                    metadata.append("Optional - handled by libraries")
                else:
                    # Avoid leaking secret defaults
                    default_display = ""
                    if not (
                        env_var.secret
                        and env_var.example is None
                        and env_var.default not in (None, "")
                    ):
                        default_display = format_value(env_var, env_var.default)
                    metadata.append(f"Optional - default: {default_display}")

                # Emit metadata on separate lines for readability and testing expectations
                for item in metadata:
                    lines.append(f"# ({item})")
                if env_var.type is not str:
                    lines.append(f"# Type: {env_var.type.__name__}")
                if env_var.validator:
                    lines.append("# (Has validation)")
                if env_var.secret:
                    lines.append("# Secret value")

                # Set the value
                if env_var.required:
                    # Required variables can expose a sample value if provided
                    value = example_value if example_value is not None else ""
                else:
                    value = example_value if example_value is not None else ""
                    if (
                        env_var.secret
                        and env_var.example is None
                        and env_var.default not in (None, "")
                    ):
                        value = ""

                value_str = format_value(env_var, value)
                lines.append(f'{env_var.name}="{value_str}"')
                lines.append("")

        # Add footer
        if filter_type == "required":
            lines.append("\n# ========== END OF REQUIRED VARIABLES ==========")
            lines.append("# Make sure all the above variables are properly configured")
        else:
            lines.append("\n# ========== END OF CONFIGURATION ==========")
            lines.append(
                "# Remember to keep your .env file secure and never commit it to version control"
            )

        return "\n".join(lines)


__ENHANCED_CONFIG__ = EnhancedConfig(ENV_VARS)


class Config(FlaskConfig):
    """Flask configuration wrapper with enhanced environment variable support."""

    _instance: Config | None = None

    def __init__(self, parent: FlaskConfig, app: Flask) -> None:
        """Bind parent and environment config, then populate Redis prefixes."""
        self.parent = parent
        self.app = app
        self.enhanced = __ENHANCED_CONFIG__
        # Reset shared cache per initialization to avoid cross-app contamination
        self.enhanced._cache.clear()
        self.enhanced._validated = False
        Config._instance = self
        # Validate environment on initialization
        try:
            self.enhanced.validate_environment(allow_conversion_errors=True)
            app.logger.info("Environment configuration validated successfully")
        except EnvironmentConfigError:
            app.logger.exception("Environment configuration error")
            raise
        self._populate_redis_prefixes()

    def __getitem__(self, key: str) -> object:
        """Get configuration value using enhanced config first, with fallback to parent."""
        return self.get(key)

    def __getattr__(self, key: str) -> object:
        """Get configuration attribute using enhanced config first."""
        try:
            return self.enhanced.get(key)
        except EnvironmentConfigError:
            # Fall back to parent on validation errors
            return getattr(self.parent, key)
        except Exception:
            return getattr(self.parent, key)

    def __setitem__(self, key: str, value: object) -> None:
        """Set configuration value."""
        self.parent.__setitem__(key, value)
        os.environ[key] = str(value)
        # Clear cache
        if key in self.enhanced._cache:
            del self.enhanced._cache[key]

    def _populate_redis_prefixes(self) -> None:
        """Populate derived Redis key prefixes from the global prefix."""
        base_prefix = self.enhanced.get_str("REDIS_KEY_PREFIX")
        for key, suffix in REDIS_KEY_SUFFIXES.items():
            env_value = os.environ.get(key)
            derived_value = (
                env_value.strip()
                if env_value is not None and env_value.strip()
                else f"{base_prefix}{suffix}"
            )
            self.parent.setdefault(key, derived_value)

    def get(self, key: str, default: object = None) -> object:
        """Get configuration value with fallback to parent and optional default.

        This method maintains compatibility with Flask's Config.get() API.

        Args:
            key: Configuration key to look up
            default: Default value to return if key is not found (default: None)

        Returns:
            The configuration value, or default if not found

        """
        # Try enhanced config first
        try:
            value = self.enhanced.get(key)
            if value is not None:
                return value
        except EnvironmentConfigError:
            # Defer to parent/default when enhanced config refuses
            # Try parent __getitem__ as next priority
            try:
                return self.parent.__getitem__(key)
            except Exception:
                return default

        # Fallback to parent Flask config
        try:
            value = self.parent.get(key, None)
        except Exception:
            value = None
        if value is not None:
            return value

        # Fallback to environment variable as last resort
        env_value = os.environ.get(key)
        if env_value is not None:
            self.app.logger.warning(
                "Configuration key '%s' not defined in ENV_VARS registry. Falling back to environment variable value. Consider adding this to ENV_VARS in config.py for proper type conversion and validation.",
                key,
            )
            return env_value

        # Return default if nothing found
        return default

    def get_str(self, key: str) -> str:
        """Get string configuration value."""
        return self.enhanced.get_str(key)

    def get_int(self, key: str) -> int:
        """Get integer configuration value."""
        return self.enhanced.get_int(key)

    def get_bool(self, key: str) -> bool:
        """Get boolean configuration value."""
        return self.enhanced.get_bool(key)

    def get_float(self, key: str) -> float:
        """Get float configuration value."""
        return self.enhanced.get_float(key)

    def get_list(self, key: str) -> list[str]:
        """Get list configuration value."""
        return self.enhanced.get_list(key)

    def __call__(self, *args: object, **kwds: object) -> object:
        """Delegate callable compatibility behavior to the parent config."""
        return self.parent.__call__(*args, **kwds)

    def setdefault(self, key: str, default: object = None) -> object:
        """Set default value if key doesn't exist.

        This method maintains compatibility with Flask's Config.setdefault() API.
        """
        # Check enhanced config first
        try:
            value = self.enhanced.get(key)
            if value is not None:
                return value
        except EnvironmentConfigError:
            pass

        # Use parent's setdefault for consistency
        return self.parent.setdefault(key, default)


def get_config(key: str, default: object = None) -> object:
    """Get configuration value.

    Args:
        key: Configuration key to look up
        default: Default value if key not found or config not initialized

    Returns:
        Configuration value or default

    """
    if Config._instance is None:
        # Before initialization, try to get from environment directly
        # This is needed for module-level calls like timezone setup
        if key in ENV_VARS:
            env_var = ENV_VARS[key]
            value = os.environ.get(key, env_var.default)
            if value is None:
                return default
            return value
        # For unknown keys, check environment directly
        return os.environ.get(key, default)
    return Config._instance.get(key, default)


def get_course_upload_max_bytes(app: Flask) -> int:
    """Return the maximum file size in bytes across course upload paths."""
    key = "COURSE_UPLOAD_MAX_BYTES"
    return int(app.config.get(key, ENV_VARS[key].default))


def has_explicit_env_override(key: str) -> bool:
    """Return whether a config key is explicitly present in the environment."""
    return key in os.environ


def get_explicit_env_override(key: str) -> str | None:
    """Return the raw environment value for a config key, or None when unset.

    Unlike ``get_config``, this never substitutes the registry default and
    keeps empty strings as-is. Use it for explicit-env-wins precedence rules
    (e.g. a legacy alias that must not be masked by a declared default, or a
    testing default that must not be preempted by the registry default)
    instead of reading ``os.environ`` outside this module.
    """
    return os.environ.get(key)


NON_PRODUCTION_ENVIRONMENT_NAMES = frozenset(
    {"development", "dev", "testing", "test", "local"}
)


def is_production_environment(app: Flask) -> bool:
    """Return whether the app must be treated as production.

    Fails closed: only an explicit development or test ``ENV`` is
    non-production, so an empty, unknown or misspelled value keeps
    development-only shortcuts disabled.
    """
    environment = str(app.config.get("ENV") or "").strip().lower()
    return environment not in NON_PRODUCTION_ENVIRONMENT_NAMES


def get_redis_key_prefix(app: Flask | None = None) -> str:
    """Return the base Redis prefix as a normalized string."""
    if app is not None:
        configured = app.config.get("REDIS_KEY_PREFIX")
        if configured is not None:
            return str(configured)
    return str(get_config("REDIS_KEY_PREFIX", "") or "")


def get_redis_derived_prefix(
    config_key: str,
    *,
    app: Flask | None = None,
    suffix: str | None = None,
) -> str:
    """Resolve a derived Redis prefix even when app config is only partially set."""
    if app is not None:
        configured = app.config.get(config_key)
        if configured is not None:
            return str(configured)
    resolved_suffix = suffix
    if resolved_suffix is None:
        resolved_suffix = REDIS_KEY_SUFFIXES.get(config_key, "")
    if not resolved_suffix:
        return ""
    return get_redis_key_prefix(app) + resolved_suffix
