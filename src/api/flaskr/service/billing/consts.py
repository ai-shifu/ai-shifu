"""Billing domain constants."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from flaskr.service.metering.consts import (
    BILL_USAGE_SCENE_DEBUG,
    BILL_USAGE_SCENE_PREVIEW,
    BILL_USAGE_SCENE_PROD,
    BILL_USAGE_TYPE_LLM,
    BILL_USAGE_TYPE_TTS,
)

BILLING_PRODUCT_TYPE_PLAN = 7111
BILLING_PRODUCT_TYPE_TOPUP = 7112
BILLING_PRODUCT_TYPE_GRANT = 7113
BILLING_PRODUCT_TYPE_CUSTOM = 7114

BILLING_MODE_RECURRING = 7121
BILLING_MODE_ONE_TIME = 7122
BILLING_MODE_MANUAL = 7123

BILLING_INTERVAL_NONE = 7131
BILLING_INTERVAL_MONTH = 7132
BILLING_INTERVAL_YEAR = 7133
BILLING_INTERVAL_DAY = 7134

ALLOCATION_INTERVAL_PER_CYCLE = 7141
ALLOCATION_INTERVAL_ONE_TIME = 7142
ALLOCATION_INTERVAL_MANUAL = 7143

BILLING_PRODUCT_STATUS_ACTIVE = 7151
BILLING_PRODUCT_STATUS_INACTIVE = 7152

BILLING_SUBSCRIPTION_STATUS_DRAFT = 7201
BILLING_SUBSCRIPTION_STATUS_ACTIVE = 7202
BILLING_SUBSCRIPTION_STATUS_PAST_DUE = 7203
BILLING_SUBSCRIPTION_STATUS_PAUSED = 7204
BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED = 7205
BILLING_SUBSCRIPTION_STATUS_CANCELED = 7206
BILLING_SUBSCRIPTION_STATUS_EXPIRED = 7207

BILLING_ORDER_TYPE_SUBSCRIPTION_START = 7301
BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE = 7302
BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL = 7303
BILLING_ORDER_TYPE_TOPUP = 7304
BILLING_ORDER_TYPE_MANUAL = 7305
BILLING_ORDER_TYPE_REFUND = 7306

BILLING_ORDER_STATUS_INIT = 7311
BILLING_ORDER_STATUS_PENDING = 7312
BILLING_ORDER_STATUS_PAID = 7313
BILLING_ORDER_STATUS_FAILED = 7314
BILLING_ORDER_STATUS_REFUNDED = 7315
BILLING_ORDER_STATUS_CANCELED = 7316
BILLING_ORDER_STATUS_TIMEOUT = 7317

CREDIT_LEDGER_ENTRY_TYPE_GRANT = 7401
CREDIT_LEDGER_ENTRY_TYPE_CONSUME = 7402
CREDIT_LEDGER_ENTRY_TYPE_REFUND = 7403
CREDIT_LEDGER_ENTRY_TYPE_EXPIRE = 7404
CREDIT_LEDGER_ENTRY_TYPE_ADJUSTMENT = 7405
CREDIT_LEDGER_ENTRY_TYPE_HOLD = 7406
CREDIT_LEDGER_ENTRY_TYPE_RELEASE = 7407

CREDIT_SOURCE_TYPE_SUBSCRIPTION = 7411
CREDIT_SOURCE_TYPE_TOPUP = 7412
CREDIT_SOURCE_TYPE_GIFT = 7413
CREDIT_SOURCE_TYPE_USAGE = 7414
CREDIT_SOURCE_TYPE_REFUND = 7415
CREDIT_SOURCE_TYPE_MANUAL = 7416
CREDIT_SOURCE_TYPE_CAMPAIGN_BONUS = 7417

CREDIT_ROUNDING_MODE_CEIL = 7421
CREDIT_ROUNDING_MODE_FLOOR = 7422
CREDIT_ROUNDING_MODE_ROUND = 7423

BILLING_METRIC_LLM_INPUT_TOKENS = 7451
BILLING_METRIC_LLM_CACHE_TOKENS = 7452
BILLING_METRIC_LLM_OUTPUT_TOKENS = 7453
BILLING_METRIC_TTS_REQUEST_COUNT = 7454
BILLING_METRIC_TTS_OUTPUT_CHARS = 7455
BILLING_METRIC_TTS_INPUT_CHARS = 7456

CREDIT_BUCKET_CATEGORY_FREE = 7431
CREDIT_BUCKET_CATEGORY_SUBSCRIPTION = 7432
CREDIT_BUCKET_CATEGORY_TOPUP = 7433

CREDIT_BUCKET_STATUS_ACTIVE = 7441
CREDIT_BUCKET_STATUS_EXHAUSTED = 7442
CREDIT_BUCKET_STATUS_EXPIRED = 7443
CREDIT_BUCKET_STATUS_CANCELED = 7444

CREDIT_USAGE_RATE_STATUS_ACTIVE = BILLING_PRODUCT_STATUS_ACTIVE
CREDIT_USAGE_RATE_STATUS_INACTIVE = BILLING_PRODUCT_STATUS_INACTIVE

BILLING_RENEWAL_EVENT_TYPE_RENEWAL = 7501
BILLING_RENEWAL_EVENT_TYPE_RETRY = 7502
BILLING_RENEWAL_EVENT_TYPE_CANCEL_EFFECTIVE = 7503
BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE = 7504
BILLING_RENEWAL_EVENT_TYPE_EXPIRE = 7505
BILLING_RENEWAL_EVENT_TYPE_RECONCILE = 7506

BILLING_RENEWAL_EVENT_STATUS_PENDING = 7511
BILLING_RENEWAL_EVENT_STATUS_PROCESSING = 7512
BILLING_RENEWAL_EVENT_STATUS_SUCCEEDED = 7513
BILLING_RENEWAL_EVENT_STATUS_FAILED = 7514
BILLING_RENEWAL_EVENT_STATUS_CANCELED = 7515

BILLING_DOMAIN_BINDING_STATUS_PENDING = 7601
BILLING_DOMAIN_BINDING_STATUS_VERIFIED = 7602
BILLING_DOMAIN_BINDING_STATUS_FAILED = 7603
BILLING_DOMAIN_BINDING_STATUS_DISABLED = 7604

BILLING_DOMAIN_VERIFICATION_METHOD_DNS_TXT = 7611
BILLING_DOMAIN_VERIFICATION_METHOD_CNAME = 7612
BILLING_DOMAIN_VERIFICATION_METHOD_FILE = 7613

BILLING_DOMAIN_SSL_STATUS_NOT_REQUESTED = 7621
BILLING_DOMAIN_SSL_STATUS_PROVISIONING = 7622
BILLING_DOMAIN_SSL_STATUS_ACTIVE = 7623
BILLING_DOMAIN_SSL_STATUS_FAILED = 7624

BILLING_ENTITLEMENT_PRIORITY_CLASS_STANDARD = 7701
BILLING_ENTITLEMENT_PRIORITY_CLASS_PRIORITY = 7702
BILLING_ENTITLEMENT_PRIORITY_CLASS_VIP = 7703

BILLING_ENTITLEMENT_ANALYTICS_TIER_BASIC = 7711
BILLING_ENTITLEMENT_ANALYTICS_TIER_ADVANCED = 7712
BILLING_ENTITLEMENT_ANALYTICS_TIER_ENTERPRISE = 7713

BILLING_ENTITLEMENT_SUPPORT_TIER_SELF_SERVE = 7721
BILLING_ENTITLEMENT_SUPPORT_TIER_BUSINESS_HOURS = 7722
BILLING_ENTITLEMENT_SUPPORT_TIER_PRIORITY = 7723

BILLING_CAMPAIGN_BENEFIT_TYPE_DISCOUNT = 7801
BILLING_CAMPAIGN_BENEFIT_TYPE_BONUS = 7802

BILLING_CAMPAIGN_DISCOUNT_TYPE_FIXED = 7811
BILLING_CAMPAIGN_DISCOUNT_TYPE_PERCENT = 7812

BILLING_PROVIDER_PRICE_STATUS_DRAFT = 7901
BILLING_PROVIDER_PRICE_STATUS_ACTIVE = 7902
BILLING_PROVIDER_PRICE_STATUS_RETIRED = 7903
BILLING_PROVIDER_PRICE_STATUS_INVALID = 7904

BILLING_PROVIDER_PRICE_ACTIVE_SCOPE = "active"

BILLING_PROVIDER_CATALOG_EVENT_STATUS_RECEIVED = 7921
BILLING_PROVIDER_CATALOG_EVENT_STATUS_PROCESSED = 7922
BILLING_PROVIDER_CATALOG_EVENT_STATUS_SKIPPED = 7923
BILLING_PROVIDER_CATALOG_EVENT_STATUS_FAILED = 7924

BILLING_PROVIDER_CATALOG_HEALTH_OK = 7931
BILLING_PROVIDER_CATALOG_HEALTH_UNLINKED = 7932
BILLING_PROVIDER_CATALOG_HEALTH_DRIFT = 7933
BILLING_PROVIDER_CATALOG_HEALTH_INACTIVE = 7934
BILLING_PROVIDER_CATALOG_HEALTH_MODE_MISMATCH = 7935
BILLING_PROVIDER_CATALOG_HEALTH_ACCOUNT_MISMATCH = 7936

BILLING_CAMPAIGN_PROVIDER_DISCOUNT_STATUS_DRAFT = 7941
BILLING_CAMPAIGN_PROVIDER_DISCOUNT_STATUS_CREATING = 7942
BILLING_CAMPAIGN_PROVIDER_DISCOUNT_STATUS_ACTIVE = 7943
BILLING_CAMPAIGN_PROVIDER_DISCOUNT_STATUS_REQUIRES_REPUBLISH = 7944
BILLING_CAMPAIGN_PROVIDER_DISCOUNT_STATUS_PROVIDER_INVALID = 7945
BILLING_CAMPAIGN_PROVIDER_DISCOUNT_STATUS_RETIRED = 7946
BILLING_CAMPAIGN_PROVIDER_DISCOUNT_STATUS_CLEANUP_REQUIRED = 7947
BILLING_CAMPAIGN_PROVIDER_DISCOUNT_STATUS_FAILED = 7948


BILLING_PRODUCT_TYPE_LABELS = {
    BILLING_PRODUCT_TYPE_PLAN: "plan",
    BILLING_PRODUCT_TYPE_TOPUP: "topup",
    BILLING_PRODUCT_TYPE_GRANT: "grant",
    BILLING_PRODUCT_TYPE_CUSTOM: "custom",
}

BILLING_INTERVAL_LABELS = {
    BILLING_INTERVAL_NONE: "none",
    BILLING_INTERVAL_DAY: "day",
    BILLING_INTERVAL_MONTH: "month",
    BILLING_INTERVAL_YEAR: "year",
}

# Statuses a subscription can hold while it still entitles the creator, i.e.
# the set every "is this creator currently subscribed" query filters on.
ACTIVE_SUBSCRIPTION_STATUSES = (
    BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    BILLING_SUBSCRIPTION_STATUS_PAST_DUE,
    BILLING_SUBSCRIPTION_STATUS_PAUSED,
    BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED,
    BILLING_SUBSCRIPTION_STATUS_DRAFT,
)

# ACTIVE_SUBSCRIPTION_STATUSES without draft: the subscription has started and
# has not ended.
LIVE_SUBSCRIPTION_STATUSES = (
    BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    BILLING_SUBSCRIPTION_STATUS_PAST_DUE,
    BILLING_SUBSCRIPTION_STATUS_PAUSED,
    BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED,
)

# LIVE_SUBSCRIPTION_STATUSES without cancel_scheduled: the subscription takes
# another renewal unless its cancel_at_period_end flag is set.
RENEWING_SUBSCRIPTION_STATUSES = (
    BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    BILLING_SUBSCRIPTION_STATUS_PAST_DUE,
    BILLING_SUBSCRIPTION_STATUS_PAUSED,
)

# Statuses of a subscription that has ended and takes no further renewal.
ENDED_SUBSCRIPTION_STATUSES = frozenset(
    {
        BILLING_SUBSCRIPTION_STATUS_CANCELED,
        BILLING_SUBSCRIPTION_STATUS_EXPIRED,
    }
)

BILLING_SUBSCRIPTION_STATUS_LABELS = {
    BILLING_SUBSCRIPTION_STATUS_DRAFT: "draft",
    BILLING_SUBSCRIPTION_STATUS_ACTIVE: "active",
    BILLING_SUBSCRIPTION_STATUS_PAST_DUE: "past_due",
    BILLING_SUBSCRIPTION_STATUS_PAUSED: "paused",
    BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED: "cancel_scheduled",
    BILLING_SUBSCRIPTION_STATUS_CANCELED: "canceled",
    BILLING_SUBSCRIPTION_STATUS_EXPIRED: "expired",
}

BILLING_ORDER_TYPE_LABELS = {
    BILLING_ORDER_TYPE_SUBSCRIPTION_START: "subscription_start",
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE: "subscription_upgrade",
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL: "subscription_renewal",
    BILLING_ORDER_TYPE_TOPUP: "topup",
    BILLING_ORDER_TYPE_MANUAL: "manual",
    BILLING_ORDER_TYPE_REFUND: "refund",
}

BILLING_ORDER_STATUS_LABELS = {
    BILLING_ORDER_STATUS_INIT: "init",
    BILLING_ORDER_STATUS_PENDING: "pending",
    BILLING_ORDER_STATUS_PAID: "paid",
    BILLING_ORDER_STATUS_FAILED: "failed",
    BILLING_ORDER_STATUS_REFUNDED: "refunded",
    BILLING_ORDER_STATUS_CANCELED: "canceled",
    BILLING_ORDER_STATUS_TIMEOUT: "timeout",
}

# Statuses of a renewal order that is still waiting for a successful payment.
UNSETTLED_RENEWAL_ORDER_STATUSES = (
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_STATUS_FAILED,
)

# Keys of the order metadata JSON that several modules write and read. The
# checkout type is also copied to credit bucket and ledger metadata.
BILLING_METADATA_CHECKOUT_TYPE_KEY = "checkout_type"
BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY = "renewal_cycle_start_at"
BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY = "renewal_cycle_end_at"

# Values stored under BILLING_METADATA_CHECKOUT_TYPE_KEY. They are persisted,
# so a value must never change.
BILLING_CHECKOUT_TYPE_SUBSCRIPTION = "subscription"
BILLING_CHECKOUT_TYPE_SUBSCRIPTION_RENEWAL = "subscription_renewal"
BILLING_CHECKOUT_TYPE_SUBSCRIPTION_PREORDER = "subscription_preorder"
BILLING_CHECKOUT_TYPE_TOPUP = "topup"
BILLING_CHECKOUT_TYPE_TRIAL_BOOTSTRAP = "trial_bootstrap"
BILLING_CHECKOUT_TYPE_MANUAL_GRANT = "manual_grant"
BILLING_CHECKOUT_TYPE_ADMIN_MANUAL_PLAN_GRANT = "admin_manual_plan_grant"
BILLING_CHECKOUT_TYPE_REFERRAL_INVITATION_REWARD = "referral_invitation_reward"
BILLING_CHECKOUT_TYPE_CACHE_OVERCHARGE_BONUS_PLAN = "cache_overcharge_bonus_plan"

BILLING_PROVIDER_PRICE_STATUS_LABELS = {
    BILLING_PROVIDER_PRICE_STATUS_DRAFT: "draft",
    BILLING_PROVIDER_PRICE_STATUS_ACTIVE: "active",
    BILLING_PROVIDER_PRICE_STATUS_RETIRED: "retired",
    BILLING_PROVIDER_PRICE_STATUS_INVALID: "invalid",
}

BILLING_PROVIDER_CATALOG_EVENT_STATUS_LABELS = {
    BILLING_PROVIDER_CATALOG_EVENT_STATUS_RECEIVED: "received",
    BILLING_PROVIDER_CATALOG_EVENT_STATUS_PROCESSED: "processed",
    BILLING_PROVIDER_CATALOG_EVENT_STATUS_SKIPPED: "skipped",
    BILLING_PROVIDER_CATALOG_EVENT_STATUS_FAILED: "failed",
}

BILLING_PROVIDER_CATALOG_HEALTH_LABELS = {
    BILLING_PROVIDER_CATALOG_HEALTH_OK: "ok",
    BILLING_PROVIDER_CATALOG_HEALTH_UNLINKED: "unlinked",
    BILLING_PROVIDER_CATALOG_HEALTH_DRIFT: "drift",
    BILLING_PROVIDER_CATALOG_HEALTH_INACTIVE: "inactive",
    BILLING_PROVIDER_CATALOG_HEALTH_MODE_MISMATCH: "mode_mismatch",
    BILLING_PROVIDER_CATALOG_HEALTH_ACCOUNT_MISMATCH: "account_mismatch",
}

BILLING_CAMPAIGN_PROVIDER_DISCOUNT_STATUS_LABELS = {
    BILLING_CAMPAIGN_PROVIDER_DISCOUNT_STATUS_DRAFT: "draft",
    BILLING_CAMPAIGN_PROVIDER_DISCOUNT_STATUS_CREATING: "creating",
    BILLING_CAMPAIGN_PROVIDER_DISCOUNT_STATUS_ACTIVE: "active",
    BILLING_CAMPAIGN_PROVIDER_DISCOUNT_STATUS_REQUIRES_REPUBLISH: "requires_republish",
    BILLING_CAMPAIGN_PROVIDER_DISCOUNT_STATUS_PROVIDER_INVALID: "provider_invalid",
    BILLING_CAMPAIGN_PROVIDER_DISCOUNT_STATUS_RETIRED: "retired",
    BILLING_CAMPAIGN_PROVIDER_DISCOUNT_STATUS_CLEANUP_REQUIRED: "cleanup_required",
    BILLING_CAMPAIGN_PROVIDER_DISCOUNT_STATUS_FAILED: "failed",
}

BILLING_PENDING_ORDER_TIMEOUT_MINUTES = 30
BILLING_PENDING_ORDER_TIMEOUT_DELTA = timedelta(
    minutes=BILLING_PENDING_ORDER_TIMEOUT_MINUTES
)

CREDIT_LEDGER_ENTRY_TYPE_LABELS = {
    CREDIT_LEDGER_ENTRY_TYPE_GRANT: "grant",
    CREDIT_LEDGER_ENTRY_TYPE_CONSUME: "consume",
    CREDIT_LEDGER_ENTRY_TYPE_REFUND: "refund",
    CREDIT_LEDGER_ENTRY_TYPE_EXPIRE: "expire",
    CREDIT_LEDGER_ENTRY_TYPE_ADJUSTMENT: "adjustment",
    CREDIT_LEDGER_ENTRY_TYPE_HOLD: "hold",
    CREDIT_LEDGER_ENTRY_TYPE_RELEASE: "release",
}

CREDIT_SOURCE_TYPE_LABELS = {
    CREDIT_SOURCE_TYPE_SUBSCRIPTION: "subscription",
    CREDIT_SOURCE_TYPE_TOPUP: "topup",
    CREDIT_SOURCE_TYPE_GIFT: "gift",
    CREDIT_SOURCE_TYPE_USAGE: "usage",
    CREDIT_SOURCE_TYPE_REFUND: "refund",
    CREDIT_SOURCE_TYPE_MANUAL: "manual",
    CREDIT_SOURCE_TYPE_CAMPAIGN_BONUS: "campaign_bonus",
}

BILLING_CAMPAIGN_BENEFIT_TYPE_LABELS = {
    BILLING_CAMPAIGN_BENEFIT_TYPE_DISCOUNT: "discount",
    BILLING_CAMPAIGN_BENEFIT_TYPE_BONUS: "bonus",
}

BILLING_CAMPAIGN_DISCOUNT_TYPE_LABELS = {
    BILLING_CAMPAIGN_DISCOUNT_TYPE_FIXED: "fixed",
    BILLING_CAMPAIGN_DISCOUNT_TYPE_PERCENT: "percent",
}

BILLING_METRIC_LABELS = {
    BILLING_METRIC_LLM_INPUT_TOKENS: "llm_input_tokens",
    BILLING_METRIC_LLM_CACHE_TOKENS: "llm_cache_tokens",
    BILLING_METRIC_LLM_OUTPUT_TOKENS: "llm_output_tokens",
    BILLING_METRIC_TTS_REQUEST_COUNT: "tts_request_count",
    BILLING_METRIC_TTS_OUTPUT_CHARS: "tts_output_chars",
    BILLING_METRIC_TTS_INPUT_CHARS: "tts_input_chars",
}

CREDIT_BUCKET_CATEGORY_LABELS = {
    CREDIT_BUCKET_CATEGORY_FREE: "free",
    CREDIT_BUCKET_CATEGORY_SUBSCRIPTION: "subscription",
    CREDIT_BUCKET_CATEGORY_TOPUP: "topup",
}

CREDIT_BUCKET_STATUS_LABELS = {
    CREDIT_BUCKET_STATUS_ACTIVE: "active",
    CREDIT_BUCKET_STATUS_EXHAUSTED: "exhausted",
    CREDIT_BUCKET_STATUS_EXPIRED: "expired",
    CREDIT_BUCKET_STATUS_CANCELED: "canceled",
}

CREDIT_USAGE_RATE_STATUS_LABELS = {
    CREDIT_USAGE_RATE_STATUS_ACTIVE: "active",
    CREDIT_USAGE_RATE_STATUS_INACTIVE: "inactive",
}

BILLING_RENEWAL_EVENT_TYPE_LABELS = {
    BILLING_RENEWAL_EVENT_TYPE_RENEWAL: "renewal",
    BILLING_RENEWAL_EVENT_TYPE_RETRY: "retry",
    BILLING_RENEWAL_EVENT_TYPE_CANCEL_EFFECTIVE: "cancel_effective",
    BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE: "downgrade_effective",
    BILLING_RENEWAL_EVENT_TYPE_EXPIRE: "expire",
    BILLING_RENEWAL_EVENT_TYPE_RECONCILE: "reconcile",
}

BILLING_RENEWAL_EVENT_STATUS_LABELS = {
    BILLING_RENEWAL_EVENT_STATUS_PENDING: "pending",
    BILLING_RENEWAL_EVENT_STATUS_PROCESSING: "processing",
    BILLING_RENEWAL_EVENT_STATUS_SUCCEEDED: "succeeded",
    BILLING_RENEWAL_EVENT_STATUS_FAILED: "failed",
    BILLING_RENEWAL_EVENT_STATUS_CANCELED: "canceled",
}

BILLING_DOMAIN_BINDING_STATUS_LABELS = {
    BILLING_DOMAIN_BINDING_STATUS_PENDING: "pending",
    BILLING_DOMAIN_BINDING_STATUS_VERIFIED: "verified",
    BILLING_DOMAIN_BINDING_STATUS_FAILED: "failed",
    BILLING_DOMAIN_BINDING_STATUS_DISABLED: "disabled",
}

BILLING_DOMAIN_VERIFICATION_METHOD_LABELS = {
    BILLING_DOMAIN_VERIFICATION_METHOD_DNS_TXT: "dns_txt",
    BILLING_DOMAIN_VERIFICATION_METHOD_CNAME: "cname",
    BILLING_DOMAIN_VERIFICATION_METHOD_FILE: "file",
}

BILLING_DOMAIN_SSL_STATUS_LABELS = {
    BILLING_DOMAIN_SSL_STATUS_NOT_REQUESTED: "not_requested",
    BILLING_DOMAIN_SSL_STATUS_PROVISIONING: "provisioning",
    BILLING_DOMAIN_SSL_STATUS_ACTIVE: "active",
    BILLING_DOMAIN_SSL_STATUS_FAILED: "failed",
}

BILLING_ENTITLEMENT_PRIORITY_CLASS_LABELS = {
    BILLING_ENTITLEMENT_PRIORITY_CLASS_STANDARD: "standard",
    BILLING_ENTITLEMENT_PRIORITY_CLASS_PRIORITY: "priority",
    BILLING_ENTITLEMENT_PRIORITY_CLASS_VIP: "vip",
}

BILLING_ENTITLEMENT_ANALYTICS_TIER_LABELS = {
    BILLING_ENTITLEMENT_ANALYTICS_TIER_BASIC: "basic",
    BILLING_ENTITLEMENT_ANALYTICS_TIER_ADVANCED: "advanced",
    BILLING_ENTITLEMENT_ANALYTICS_TIER_ENTERPRISE: "enterprise",
}

BILLING_ENTITLEMENT_SUPPORT_TIER_LABELS = {
    BILLING_ENTITLEMENT_SUPPORT_TIER_SELF_SERVE: "self_serve",
    BILLING_ENTITLEMENT_SUPPORT_TIER_BUSINESS_HOURS: "business_hours",
    BILLING_ENTITLEMENT_SUPPORT_TIER_PRIORITY: "priority",
}

BILLING_TRIAL_PRODUCT_BID = "bill-product-plan-trial"
BILLING_TRIAL_PRODUCT_CODE = "creator-plan-trial"
BILLING_TRIAL_PRODUCT_METADATA_PUBLIC_FLAG = "public_trial_offer"
BILLING_TRIAL_PRODUCT_METADATA_VALID_DAYS = "trial_valid_days"
BILLING_TRIAL_PRODUCT_METADATA_STARTS_ON_FIRST_GRANT = "starts_on_first_grant"
BILLING_LEGACY_NEW_CREATOR_TRIAL_PROGRAM_CODE = "new_creator_v1"

BILL_CONFIG_KEY_ENABLED = "BILL_ENABLED"
BILL_CONFIG_KEY_CREDIT_PRECISION = "BILL_CREDIT_PRECISION"
BILL_CONFIG_KEY_LOW_BALANCE_THRESHOLD = "BILL_LOW_BALANCE_THRESHOLD"
BILL_CONFIG_KEY_RENEWAL_TASK_CONFIG = "BILL_RENEWAL_TASK_CONFIG"
BILL_CONFIG_KEY_RATE_VERSION = "BILL_RATE_VERSION"
BILL_CONFIG_KEY_CREDIT_NOTIFICATION_SMS_CONFIG = "BILL_CREDIT_NOTIFICATION_SMS_CONFIG"

CREDIT_NOTIFICATION_TYPE_EXPIRING = "credit_expiring"
CREDIT_NOTIFICATION_TYPE_GRANTED = "credit_granted"
CREDIT_NOTIFICATION_TYPE_LOW_BALANCE = "low_balance"
CREDIT_NOTIFICATION_CHANNEL_SMS = "sms"
CREDIT_NOTIFICATION_CHANNEL_EMAIL = "email"
CREDIT_NOTIFICATION_RECIPIENT_TYPE_MOBILE = "mobile"
CREDIT_NOTIFICATION_RECIPIENT_TYPE_EMAIL = "email"

CREDIT_NOTIFICATION_STATUS_PENDING = "pending"
CREDIT_NOTIFICATION_STATUS_SENT = "sent"
CREDIT_NOTIFICATION_STATUS_SKIPPED_NO_MOBILE = "skipped_no_mobile"
CREDIT_NOTIFICATION_STATUS_SKIPPED_OPT_OUT = "skipped_opt_out"
CREDIT_NOTIFICATION_STATUS_SUPPRESSED_DUPLICATE = "suppressed_duplicate"
CREDIT_NOTIFICATION_STATUS_FAILED_PROVIDER = "failed_provider"

CREDIT_NOTIFICATION_PROCESSABLE_STATUSES = {
    CREDIT_NOTIFICATION_STATUS_PENDING,
    CREDIT_NOTIFICATION_STATUS_FAILED_PROVIDER,
}

DEFAULT_CREDIT_NOTIFICATION_SMS_CONFIG = {
    "enabled": False,
    "channel": CREDIT_NOTIFICATION_CHANNEL_SMS,
    "types": {
        CREDIT_NOTIFICATION_TYPE_EXPIRING: {
            "enabled": False,
            "template_code": "",
            "windows": ["7d", "3d", "1d", "0d"],
            "merge_same_creator": True,
        },
        CREDIT_NOTIFICATION_TYPE_GRANTED: {
            "enabled": False,
            "template_code": "",
        },
        CREDIT_NOTIFICATION_TYPE_LOW_BALANCE: {
            "enabled": False,
            "template_code": "",
            "thresholds": [
                {
                    "kind": "fixed",
                    "value": "0",
                }
            ],
        },
    },
    "softlimit": {
        "enabled": False,
        "threshold": {
            "kind": "fixed",
            "value": "0",
        },
        "teacher_page_alert": True,
        "disable_debug": True,
        "sms_enabled": False,
    },
    "frequency": {
        "per_mobile_per_day": 3,
        "per_creator_per_type_per_day": 1,
    },
    "quiet_hours": {
        "enabled": False,
        "start": "22:00",
        "end": "09:00",
        "timezone": "Asia/Shanghai",
    },
    "blacklist": {
        "creator_bids": [],
        "mobiles": [],
    },
    "opt_out": {
        "creator_bids": [],
        "mobiles": [],
    },
    "budget": {
        "daily_sms_limit": 0,
        "dry_run_required": True,
        "sms_unit_cost": "0",
    },
}


@dataclass(slots=True, frozen=True)
class CreditUsageRateSeed:
    """Carry seed data for credit usage rate."""

    rate_bid: str
    usage_type: int
    provider: str
    model: str
    usage_scene: int
    billing_metric: int
    unit_size: int
    credits_per_unit: Decimal
    rounding_mode: int
    effective_from: datetime
    effective_to: datetime | None
    status: int

    def __getitem__(self, key: str) -> object:
        """Return an attribute value by key."""
        return getattr(self, key)


_CREDIT_USAGE_RATE_BID_MAX_LENGTH = 36


def _seed_rate_bid(name: str) -> str:
    # CreditUsageRate.rate_bid is String(36). Legacy non-strict MySQL silently
    # truncated longer seed bids on insert, so existing production rows store
    # the 36-char prefixes. Truncating here keeps the seed command working on
    # strict-mode MySQL and keeps upserts keyed on rate_bid hitting those
    # existing rows instead of inserting duplicate wildcard rates.
    return name[:_CREDIT_USAGE_RATE_BID_MAX_LENGTH]


def _build_credit_usage_rate_seeds() -> tuple[CreditUsageRateSeed, ...]:
    seeds: list[CreditUsageRateSeed] = []
    effective_from = datetime(2026, 1, 1, 0, 0, 0)
    scene_specs = (
        ("debug", BILL_USAGE_SCENE_DEBUG),
        ("preview", BILL_USAGE_SCENE_PREVIEW),
        ("production", BILL_USAGE_SCENE_PROD),
    )
    llm_metrics = (
        ("input", BILLING_METRIC_LLM_INPUT_TOKENS),
        ("cache", BILLING_METRIC_LLM_CACHE_TOKENS),
        ("output", BILLING_METRIC_LLM_OUTPUT_TOKENS),
    )
    for scene_name, usage_scene in scene_specs:
        for metric_name, billing_metric in llm_metrics:
            seeds.append(
                CreditUsageRateSeed(
                    rate_bid=_seed_rate_bid(
                        f"credit-rate-llm-{scene_name}-{metric_name}-default"
                    ),
                    usage_type=BILL_USAGE_TYPE_LLM,
                    provider="*",
                    model="*",
                    usage_scene=usage_scene,
                    billing_metric=billing_metric,
                    unit_size=1000,
                    credits_per_unit=Decimal("0.0000000000"),
                    rounding_mode=CREDIT_ROUNDING_MODE_CEIL,
                    effective_from=effective_from,
                    effective_to=None,
                    status=CREDIT_USAGE_RATE_STATUS_ACTIVE,
                )
            )
        seeds.append(
            CreditUsageRateSeed(
                rate_bid=_seed_rate_bid(
                    f"credit-rate-tts-{scene_name}-request-default"
                ),
                usage_type=BILL_USAGE_TYPE_TTS,
                provider="*",
                model="*",
                usage_scene=usage_scene,
                billing_metric=BILLING_METRIC_TTS_REQUEST_COUNT,
                unit_size=1,
                credits_per_unit=Decimal("0.0000000000"),
                rounding_mode=CREDIT_ROUNDING_MODE_CEIL,
                effective_from=effective_from,
                effective_to=None,
                status=CREDIT_USAGE_RATE_STATUS_ACTIVE,
            )
        )
    return tuple(seeds)


CREDIT_USAGE_RATE_SEEDS = _build_credit_usage_rate_seeds()

BILL_SYS_CONFIG_SEEDS = (
    {
        "config_bid": "bill-config-credit-precision",
        "key": BILL_CONFIG_KEY_CREDIT_PRECISION,
        "value": "2",
        "is_encrypted": 0,
        "remark": "Fractional digits used for billing credit display and settlement rounding",
        "deleted": 0,
        "updated_by": "system",
    },
    {
        "config_bid": "bill-config-low-balance-threshold",
        "key": BILL_CONFIG_KEY_LOW_BALANCE_THRESHOLD,
        "value": "0.0000000000",
        "is_encrypted": 0,
        "remark": "Low balance alert threshold in credits",
        "deleted": 0,
        "updated_by": "system",
    },
    {
        "config_bid": "bill-config-renewal-task-config",
        "key": BILL_CONFIG_KEY_RENEWAL_TASK_CONFIG,
        "value": json.dumps(
            {
                "enabled": 0,
                "batch_size": 100,
                "lookahead_minutes": 60,
                "processing_timeout_minutes": 30,
                "queue": "",
                "use_dedicated_queue": 0,
            },
            separators=(",", ":"),
            sort_keys=True,
        ),
        "is_encrypted": 0,
        "remark": "Renewal task bootstrap config",
        "deleted": 0,
        "updated_by": "system",
    },
    {
        "config_bid": "bill-config-rate-version",
        "key": BILL_CONFIG_KEY_RATE_VERSION,
        "value": "bootstrap-v1",
        "is_encrypted": 0,
        "remark": "Billing rate version bootstrap marker",
        "deleted": 0,
        "updated_by": "system",
    },
    {
        "config_bid": "bill-config-credit-notification-sms",
        "key": BILL_CONFIG_KEY_CREDIT_NOTIFICATION_SMS_CONFIG,
        "value": json.dumps(
            DEFAULT_CREDIT_NOTIFICATION_SMS_CONFIG,
            separators=(",", ":"),
            sort_keys=True,
        ),
        "is_encrypted": 0,
        "remark": "Credit notification SMS policy config",
        "deleted": 0,
        "updated_by": "system",
    },
)

# LLM usage written before rate providers took LiteLLM names (migration
# a3c5e7f9b1d2) stores the earlier name; settlement maps it to the renamed
# rate provider. Keep this while such usage records can still be settled.
RENAMED_LLM_BILLING_PROVIDERS: dict[str, str] = {
    "qwen": "dashscope",
    "glm": "bigmodel",
    "ark": "volcengine",
    "ernie_v2": "qianfan",
    "silicon": "siliconflow",
}

# Rate rows exist only under the earlier names until migration a3c5e7f9b1d2
# copies them to LiteLLM names (it keeps the earlier rows for code before this
# release), so rate lookups also match rows under these earlier model id
# prefixes and this release works in both database states. Keep these while
# any environment may hold rate rows only under the earlier names.
RENAMED_LLM_MODEL_PREFIXES: dict[str, str] = {
    "qwen/": "dashscope/",
    "glm/": "bigmodel/",
    "ark/": "volcengine/",
    "ernie/": "qianfan/",
    "silicon/": "siliconflow/",
}
