"""Build referral campaign requests for operator service and HTTP tests."""

from datetime import timedelta

from flaskr.util.datetime import now_utc


def campaign_payload(**overrides: object) -> dict[str, object]:
    """Build an active campaign at test execution time, with UTC wall times."""
    today = now_utc().date()
    return {
        "campaign_code": "domestic_creator_invite_202606",
        "campaign_name": "Domestic creator invite",
        "enabled": True,
        "starts_at": f"{today - timedelta(days=1)}T00:00:00",
        "ends_at": f"{today + timedelta(days=1)}T23:59:59",
        "reward_product_code": "creator-plan-monthly-pro",
        "reward_cycle_count": 1,
        "reward_credit_amount": "1000",
        "reward_credit_validity_days": 30,
        "reward_cap_scope": "per_inviter",
        "reward_cap_count": 12,
        "feature_flag_key": "REFERRAL_INVITE_REWARDS_ENABLED",
        "invite_route_template": "/invite/{invite_code}",
        "inviter_eligibility": {"registered_phone_user": True},
        "invitee_eligibility": {"created_new_phone_user": True},
        "invitee_benefit_policy": "existing_trial_only",
        "rules_copy_i18n_key": "module.referral.rules.domesticCreatorInvite",
        "rule_code": "inviter_monthly_pro_first_12",
        "priority": 10,
        **overrides,
    }
