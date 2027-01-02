"""Pin what the two admin entitlement grant endpoints accept, write and return."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest
from flaskr.service.billing import admin_entitlement_grants, customization
from flaskr.service.billing.customization import (
    build_admin_creator_customization_draft,
    clear_admin_creator_customization_draft,
    save_admin_creator_customization_draft,
)
from flaskr.service.billing.models import BillingEntitlement
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.service.user import utils as user_utils
from flaskr.service.user.models import UserInfo

from tests.service.billing import test_admin_billing_routes as route_fixtures

if TYPE_CHECKING:
    from flask import Flask

admin_billing_client = route_fixtures.admin_billing_client

# The module in which the grant flow reads the helpers these tests replace.
_GRANT_FLOW = admin_entitlement_grants

_GRANTS = "/api/admin/billing/entitlements/grants"
_NEW_MOBILE = "13800138000"
_STATE_KEYS = {
    "branding_enabled",
    "custom_domain_enabled",
    "custom_wechat_enabled",
    "custom_payment_enabled",
    "priority_class",
    "analytics_tier",
    "support_tier",
}


def _post(client: dict, path: str, body: object) -> dict:
    return client["client"].post(path, json=body).get_json(force=True)


def _flags(data: dict) -> tuple[bool, bool, bool, bool]:
    return (
        data["branding_enabled"],
        data["custom_domain_enabled"],
        data["custom_wechat_enabled"],
        data["custom_payment_enabled"],
    )


def _entitlement_count(app: Flask, creator_bid: str) -> int:
    with app.app_context():
        return BillingEntitlement.query.filter(
            BillingEntitlement.creator_bid == creator_bid
        ).count()


def _user_bid_for(app: Flask, identifier: str) -> str | None:
    with app.app_context():
        row = UserInfo.query.filter(UserInfo.user_identify == identifier).first()
        return None if row is None else row.user_bid


@pytest.fixture
def post_auth(monkeypatch: pytest.MonkeyPatch) -> Mock:
    recorder = Mock()
    monkeypatch.setattr(user_utils, "run_creator_granted_post_auth", recorder)
    return recorder


@pytest.fixture
def clear_draft(monkeypatch: pytest.MonkeyPatch) -> Mock:
    recorder = Mock()
    monkeypatch.setattr(
        _GRANT_FLOW, "clear_admin_creator_customization_draft", recorder
    )
    return recorder


def test_grant_returns_the_whole_state_and_the_creator_it_was_written_for(
    admin_billing_client: dict, post_auth: Mock, clear_draft: Mock
) -> None:
    payload = _post(
        admin_billing_client,
        _GRANTS,
        {"creator_bid": " creator-1 ", "branding_enabled": True},
    )

    assert payload["code"] == 0
    assert set(payload["data"]) == _STATE_KEYS | {"creator_bid"}
    assert payload["data"]["creator_bid"] == "creator-1"
    assert _flags(payload["data"]) == (True, False, False, False)
    assert _entitlement_count(admin_billing_client["app"], "creator-1") == 1
    clear_draft.assert_called_once_with(
        admin_billing_client["app"], creator_bid="creator-1", creator_mobile=""
    )
    post_auth.assert_not_called()


def test_a_flag_left_out_of_a_grant_keeps_its_value(
    admin_billing_client: dict,
) -> None:
    _post(
        admin_billing_client,
        _GRANTS,
        {
            "creator_bid": "creator-1",
            "branding_enabled": True,
            "custom_wechat_enabled": True,
        },
    )

    payload = _post(
        admin_billing_client,
        _GRANTS,
        {"creator_bid": "creator-1", "custom_domain_enabled": True},
    )

    assert _flags(payload["data"]) == (True, True, True, False)
    assert _entitlement_count(admin_billing_client["app"], "creator-1") == 1


@pytest.mark.parametrize("legacy", [False, True])
def test_flags_are_accepted_as_common_boolean_spellings(
    legacy: bool, admin_billing_client: dict
) -> None:
    flags = {
        "branding_enabled": 1,
        "custom_domain_enabled": "0",
        "custom_wechat_enabled": " ON ",
        "custom_payment_enabled": "false",
    }

    payload = (
        _post(admin_billing_client, "/api/admin/billing/entitlements/creator-1", flags)
        if legacy
        else _post(admin_billing_client, _GRANTS, {"creator_bid": "creator-1", **flags})
    )

    assert payload["code"] == 0
    assert _flags(payload["data"]) == (True, False, True, False)


@pytest.mark.parametrize(
    ("path", "body"),
    [
        (_GRANTS, {"creator_bid": "creator-1", "home_url": "https://example.test"}),
        (_GRANTS, {"creator_bid": "creator-1", "branding_enabled": "maybe"}),
        (_GRANTS, {"creator_bid": "creator-1", "custom_payment_enabled": None}),
        # The number 0 is not read as false; the number 1 is read as true.
        (_GRANTS, {"creator_bid": "creator-1", "custom_domain_enabled": 0}),
        ("/api/admin/billing/entitlements/creator-1", {"creator_mobile": _NEW_MOBILE}),
        ("/api/admin/billing/entitlements/creator-1", {"creator_bid": "creator-2"}),
        ("/api/admin/billing/entitlements/creator-1", {"branding_enabled": "maybe"}),
    ],
)
def test_an_unknown_field_or_a_value_that_is_not_a_boolean_writes_nothing(
    path: str,
    body: dict,
    admin_billing_client: dict,
    post_auth: Mock,
    clear_draft: Mock,
) -> None:
    payload = _post(admin_billing_client, path, body)

    assert payload["code"] != 0
    assert _entitlement_count(admin_billing_client["app"], "creator-1") == 0
    clear_draft.assert_not_called()
    post_auth.assert_not_called()


@pytest.mark.parametrize(
    "path",
    [_GRANTS, "/api/admin/billing/entitlements/creator-1"],
)
@pytest.mark.parametrize(
    "body",
    [
        ["branding_enabled"],
        ["creator_bid"],
        [1],
        "abc",
        1,
        True,
    ],
)
def test_a_non_object_grant_body_is_rejected_as_a_param_error(
    path: str,
    body: object,
    admin_billing_client: dict,
    post_auth: Mock,
    clear_draft: Mock,
) -> None:
    payload = _post(admin_billing_client, path, body)

    assert payload["code"] == ERROR_CODE["server.common.paramsError"]
    assert _entitlement_count(admin_billing_client["app"], "creator-1") == 0
    clear_draft.assert_not_called()
    post_auth.assert_not_called()


@pytest.mark.parametrize(
    "path",
    [_GRANTS, "/api/admin/billing/entitlements/creator-1"],
)
@pytest.mark.parametrize(
    "raw_body",
    ["[]", '""', "0", "false", "null", "", "{bad"],
)
def test_a_falsy_missing_or_malformed_grant_body_is_rejected_as_a_param_error(
    path: str,
    raw_body: str,
    admin_billing_client: dict,
    post_auth: Mock,
    clear_draft: Mock,
) -> None:
    payload = (
        admin_billing_client["client"]
        .post(path, data=raw_body, content_type="application/json")
        .get_json(force=True)
    )

    assert payload["code"] == ERROR_CODE["server.common.paramsError"]
    assert payload["message"].endswith("payload")
    assert _entitlement_count(admin_billing_client["app"], "creator-1") == 0
    clear_draft.assert_not_called()
    post_auth.assert_not_called()


def test_a_rejected_flag_also_undoes_the_account_made_for_a_new_contact(
    admin_billing_client: dict, post_auth: Mock, clear_draft: Mock
) -> None:
    payload = _post(
        admin_billing_client,
        _GRANTS,
        {"creator_mobile": _NEW_MOBILE, "branding_enabled": "maybe"},
    )

    assert payload["code"] != 0
    assert _user_bid_for(admin_billing_client["app"], _NEW_MOBILE) is None
    clear_draft.assert_not_called()
    post_auth.assert_not_called()


def test_a_failed_grant_undoes_the_account_made_for_a_new_contact(
    admin_billing_client: dict,
    post_auth: Mock,
    clear_draft: Mock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        _GRANT_FLOW,
        "grant_creator_manual_entitlement",
        Mock(side_effect=AppError("grant failed", 9999)),
    )

    payload = _post(
        admin_billing_client,
        _GRANTS,
        {"creator_mobile": _NEW_MOBILE, "branding_enabled": True},
    )

    assert payload["code"] == 9999
    assert _user_bid_for(admin_billing_client["app"], _NEW_MOBILE) is None
    clear_draft.assert_not_called()
    post_auth.assert_not_called()


class _MemoryDraftStore:
    class SaasUserConfigCreateDTO:
        def __init__(
            self,
            user_bid: str,
            key: str,
            value: str,
            is_encrypted: int | bool = 0,
            remark: str = "",
        ) -> None:
            self.user_bid = user_bid
            self.key = key
            self.value = value
            self.is_encrypted = is_encrypted
            self.remark = remark

    def __init__(self) -> None:
        self._by_user_key: dict[tuple[str, str], str] = {}

    def create_or_update_saas_user_config(self, app: object, dto: object) -> None:
        del app
        self._by_user_key[(dto.user_bid, dto.key)] = dto.value

    def get_sass_config(self, user_bid: str, key: str, default: str = "") -> str:
        return self._by_user_key.get((user_bid, key), default)

    def soft_delete_saas_user_config(
        self, app: object, user_bid: str, key: str
    ) -> None:
        del app
        self._by_user_key.pop((user_bid, key), None)


@pytest.fixture
def live_drafts(monkeypatch: pytest.MonkeyPatch) -> _MemoryDraftStore:
    store = _MemoryDraftStore()
    monkeypatch.setattr(customization, "_saas_funcs", lambda **_kwargs: store)
    monkeypatch.setattr(
        admin_entitlement_grants,
        "clear_admin_creator_customization_draft",
        customization.clear_admin_creator_customization_draft,
    )
    return store


def test_a_dialog_contact_grant_keeps_the_contact_draft_until_follow_up_writes_succeed(
    admin_billing_client: dict, live_drafts: _MemoryDraftStore
) -> None:
    del live_drafts
    app = admin_billing_client["app"]
    save_admin_creator_customization_draft(
        app,
        creator_mobile=_NEW_MOBILE,
        payload={
            "note": "setup note before payment verification",
            "custom_payment_enabled": True,
        },
    )

    payload = _post(
        admin_billing_client,
        _GRANTS,
        {
            "creator_mobile": _NEW_MOBILE,
            "custom_payment_enabled": True,
            "clear_draft": False,
        },
    )

    leftover = build_admin_creator_customization_draft(app, creator_mobile=_NEW_MOBILE)
    reloaded = build_admin_creator_customization_draft(app, creator_mobile=_NEW_MOBILE)
    assert payload["code"] == 0
    assert _user_bid_for(app, _NEW_MOBILE)
    assert leftover["note"] == "setup note before payment verification"
    assert leftover["custom_payment_enabled"] is True
    assert reloaded["note"] == "setup note before payment verification"

    creator_bid = str(payload["data"]["creator_bid"])
    clear_admin_creator_customization_draft(app, creator_bid=creator_bid)
    still_under_contact = build_admin_creator_customization_draft(
        app, creator_mobile=_NEW_MOBILE
    )
    assert still_under_contact["note"] == "setup note before payment verification"

    clear_admin_creator_customization_draft(app, creator_mobile=_NEW_MOBILE)
    cleared = build_admin_creator_customization_draft(app, creator_mobile=_NEW_MOBILE)
    assert cleared["note"] == ""


def test_a_contact_grant_clears_the_draft_saved_under_that_contact(
    admin_billing_client: dict, live_drafts: _MemoryDraftStore
) -> None:
    del live_drafts
    app = admin_billing_client["app"]
    save_admin_creator_customization_draft(
        app,
        creator_mobile=_NEW_MOBILE,
        payload={"note": "pre-registration branding draft", "branding_enabled": True},
    )
    saved = build_admin_creator_customization_draft(app, creator_mobile=_NEW_MOBILE)
    assert saved["note"] == "pre-registration branding draft"

    payload = _post(
        admin_billing_client,
        _GRANTS,
        {"creator_mobile": _NEW_MOBILE, "branding_enabled": True},
    )

    leftover = build_admin_creator_customization_draft(app, creator_mobile=_NEW_MOBILE)
    assert payload["code"] == 0
    assert _user_bid_for(app, _NEW_MOBILE)
    assert leftover["note"] == ""
    assert leftover["branding_enabled"] is False


def test_a_creator_id_grant_clears_the_draft_saved_under_that_creator_id(
    admin_billing_client: dict, live_drafts: _MemoryDraftStore
) -> None:
    del live_drafts
    app = admin_billing_client["app"]
    save_admin_creator_customization_draft(
        app,
        creator_bid="creator-1",
        payload={"note": "existing creator draft", "branding_enabled": True},
    )
    saved = build_admin_creator_customization_draft(app, creator_bid="creator-1")
    assert saved["note"] == "existing creator draft"

    payload = _post(
        admin_billing_client,
        _GRANTS,
        {"creator_bid": "creator-1", "branding_enabled": True},
    )

    leftover = build_admin_creator_customization_draft(app, creator_bid="creator-1")
    assert payload["code"] == 0
    assert leftover["note"] == ""
    assert leftover["branding_enabled"] is False


def test_a_new_contact_gets_an_account_then_the_draft_is_cleared_then_post_auth_runs(
    admin_billing_client: dict, post_auth: Mock, clear_draft: Mock
) -> None:
    app = admin_billing_client["app"]
    calls = Mock()
    calls.attach_mock(clear_draft, "clear_draft")
    calls.attach_mock(post_auth, "post_auth")

    payload = _post(
        admin_billing_client,
        _GRANTS,
        {"creator_mobile": _NEW_MOBILE, "custom_domain_enabled": True},
    )

    creator_bid = _user_bid_for(app, _NEW_MOBILE)
    assert creator_bid
    assert payload["data"]["creator_bid"] == creator_bid
    assert _flags(payload["data"]) == (False, True, False, False)
    assert [call[0] for call in calls.mock_calls] == ["clear_draft", "post_auth"]
    clear_draft.assert_called_once_with(app, creator_bid="", creator_mobile=_NEW_MOBILE)
    post_auth.assert_called_once_with(
        app,
        user_id=creator_bid,
        source="billing_admin_entitlement_grant",
        created_new_user=True,
    )


def test_a_grant_is_kept_when_post_auth_fails(
    admin_billing_client: dict, post_auth: Mock
) -> None:
    app = admin_billing_client["app"]
    post_auth.side_effect = RuntimeError("post auth failed")

    with pytest.raises(RuntimeError, match="post auth failed"):
        _post(
            admin_billing_client,
            _GRANTS,
            {"creator_mobile": _NEW_MOBILE, "branding_enabled": True},
        )

    creator_bid = _user_bid_for(app, _NEW_MOBILE)
    assert creator_bid
    assert _entitlement_count(app, creator_bid) == 1


def test_the_per_creator_endpoint_grants_without_the_account_steps(
    admin_billing_client: dict, post_auth: Mock, clear_draft: Mock
) -> None:
    payload = _post(
        admin_billing_client,
        "/api/admin/billing/entitlements/creator-1",
        {"custom_payment_enabled": True},
    )

    assert payload["code"] == 0
    assert set(payload["data"]) == _STATE_KEYS
    assert _flags(payload["data"]) == (False, False, False, True)
    assert _entitlement_count(admin_billing_client["app"], "creator-1") == 1
    clear_draft.assert_not_called()
    post_auth.assert_not_called()


@pytest.mark.parametrize(
    ("path", "body"),
    [
        (_GRANTS, {"creator_bid": "creator-1", "branding_enabled": True}),
        ("/api/admin/billing/entitlements/creator-1", {"branding_enabled": True}),
    ],
)
def test_only_an_operator_may_grant(
    path: str, body: dict, admin_billing_client: dict
) -> None:
    # Each body is one the endpoint accepts from an operator, so the request
    # can only fail on the access check.
    response = admin_billing_client["client"].post(
        path, json=body, headers={"X-Operator": "0"}
    )

    code = response.get_json(force=True)["code"]
    assert code == ERROR_CODE["server.shifu.noPermission"]
    assert _entitlement_count(admin_billing_client["app"], "creator-1") == 0
