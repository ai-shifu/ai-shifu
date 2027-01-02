"""Grant creator customization entitlements on behalf of an operator."""

from __future__ import annotations

from typing import TYPE_CHECKING

from flaskr.dao.uow import unit_of_work
from flaskr.service.common.models import raise_param_error

from .admin_target_users import (
    resolve_admin_entitlement_grant_target,
    run_admin_creator_granted_post_auth,
)
from .customization import clear_admin_creator_customization_draft
from .entitlements import (
    grant_creator_manual_entitlement,
    serialize_creator_entitlements,
)
from .primitives import parse_bool_param

if TYPE_CHECKING:
    from flask import Flask

    from .dtos import BillingEntitlementsDTO

ENTITLEMENT_FLAG_FIELDS = (
    "branding_enabled",
    "custom_domain_enabled",
    "custom_wechat_enabled",
    "custom_payment_enabled",
)
_GRANT_TARGET_FIELDS = ("creator_bid", "creator_mobile")
_GRANT_OPTION_FIELDS = ("clear_draft",)


def _parse_entitlement_flags(payload: dict[str, object]) -> dict[str, bool]:
    """Read the flags a request sets; a flag it leaves out keeps its value."""
    return {
        key: parse_bool_param(payload.get(key), key)
        for key in ENTITLEMENT_FLAG_FIELDS
        if key in payload
    }


def _require_object_payload(payload: object) -> dict[str, object]:
    """Reject a grant body that is not a JSON object."""
    if not isinstance(payload, dict):
        raise_param_error("payload")
    return payload


def grant_admin_creator_entitlements(
    app: Flask,
    payload: object,
) -> dict[str, object]:
    """Grant entitlements to the creator an operator names by bid or by contact.

    A contact that has no account yet gets one. Grant-alone callers also clear
    the console draft in that same commit. The admin dialog passes
    ``clear_draft=False`` and deletes the draft after its follow-up writes.
    Post-auth for a newly made creator runs after that commit. Returns the
    entitlement state with the resolved ``creator_bid``, which the console
    needs for its follow-up calls.
    """
    payload = _require_object_payload(payload)
    if set(payload) - {
        *_GRANT_TARGET_FIELDS,
        *ENTITLEMENT_FLAG_FIELDS,
        *_GRANT_OPTION_FIELDS,
    }:
        raise_param_error("payload")
    requested_creator_bid = str(payload.get("creator_bid") or "")
    creator_mobile = str(payload.get("creator_mobile") or "")
    should_clear_draft = True
    if "clear_draft" in payload:
        should_clear_draft = parse_bool_param(payload.get("clear_draft"), "clear_draft")
    with unit_of_work():
        target_creator_bid, creator_granted_now, created_new_user = (
            resolve_admin_entitlement_grant_target(
                app,
                creator_bid=requested_creator_bid,
                creator_mobile=creator_mobile,
            )
        )
        state = grant_creator_manual_entitlement(
            app,
            target_creator_bid,
            **_parse_entitlement_flags(payload),
        )
        if should_clear_draft:
            if requested_creator_bid.strip():
                clear_admin_creator_customization_draft(
                    app,
                    creator_bid=target_creator_bid,
                    creator_mobile="",
                )
            else:
                clear_admin_creator_customization_draft(
                    app,
                    creator_bid="",
                    creator_mobile=creator_mobile,
                )
    if creator_granted_now:
        run_admin_creator_granted_post_auth(
            app,
            user_id=target_creator_bid,
            source="billing_admin_entitlement_grant",
            created_new_user=created_new_user,
        )
    response_payload = serialize_creator_entitlements(state).__json__()
    response_payload["creator_bid"] = target_creator_bid
    return response_payload


def grant_admin_entitlements_to_creator(
    app: Flask,
    creator_bid: str,
    payload: object,
) -> BillingEntitlementsDTO:
    """Grant entitlements to an existing creator named by bid."""
    payload = _require_object_payload(payload)
    if set(payload) - set(ENTITLEMENT_FLAG_FIELDS):
        raise_param_error("payload")
    state = grant_creator_manual_entitlement(
        app,
        creator_bid,
        **_parse_entitlement_flags(payload),
    )
    return serialize_creator_entitlements(state)
