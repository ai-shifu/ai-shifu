"""Verify the admin account bootstrap and that sign-in never grants it."""

from __future__ import annotations

import json
import os
import uuid
from unittest.mock import Mock

import pytest
from flaskr.common import config as common_config
from flaskr.common.cache_provider import cache
from flaskr.common.config import get_redis_key_prefix
from flaskr.dao import db
from flaskr.service.shifu.models import AiCourseAuth, DraftShifu, PublishedShifu
from flaskr.service.user import admin_bootstrap
from flaskr.service.user.admin_bootstrap import (
    BOOTSTRAP_ADMIN_USERNAME,
    BootstrapAdminResult,
    bootstrap_admin_account,
    generate_bootstrap_password,
)
from flaskr.service.user.consts import USER_STATE_REGISTERED
from flaskr.service.user.models import AuthCredential, UserInfo, UserToken
from flaskr.service.user.password_utils import (
    hash_password,
    validate_password_strength,
)
from flaskr.service.user.repository import set_password_hash


@pytest.fixture(autouse=True)
def _isolate_tables(app: object) -> object:
    def _clear() -> None:
        with app.app_context():
            db.session.query(UserToken).delete()
            db.session.query(AuthCredential).delete()
            db.session.query(UserInfo).delete()
            db.session.query(PublishedShifu).delete()
            db.session.query(DraftShifu).delete()
            db.session.query(AiCourseAuth).delete()
            db.session.commit()

    _clear()
    yield
    _clear()


@pytest.fixture(autouse=True)
def _unset_configured_password(monkeypatch: pytest.MonkeyPatch) -> object:
    """Start each test without BOOTSTRAP_ADMIN_PASSWORD and restore it after.

    App-backed tests share one process environment and config cache, so a
    configured password must not leak into a later test on the same worker.
    """
    key = "BOOTSTRAP_ADMIN_PASSWORD"
    # Record the original value, or its absence, so the undo restores it.
    monkeypatch.setitem(os.environ, key, os.environ.get(key, ""))
    monkeypatch.delitem(os.environ, key)
    common_config.__ENHANCED_CONFIG__._cache.pop(key, None)
    yield
    common_config.__ENHANCED_CONFIG__._cache.pop(key, None)


@pytest.fixture(autouse=True)
def post_auth(monkeypatch: pytest.MonkeyPatch) -> Mock:
    hook = Mock()
    monkeypatch.setattr(admin_bootstrap, "run_creator_granted_post_auth", hook)
    return hook


def _configure_password(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    """Set BOOTSTRAP_ADMIN_PASSWORD as a later start of the app would see it."""
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", value)
    common_config.__ENHANCED_CONFIG__._cache.pop("BOOTSTRAP_ADMIN_PASSWORD", None)


def _bootstrap(app: object) -> BootstrapAdminResult:
    """Run the bootstrap; credentials must be announced exactly when present."""
    announced: list[BootstrapAdminResult] = []
    result = bootstrap_admin_account(app, announce=announced.append)
    assert announced == ([result] if result.username else [])
    return result


def _login(client: object, identifier: str, password: str) -> dict:
    response = client.post(
        "/api/user/login_password",
        data=json.dumps({"identifier": identifier, "password": password}),
        content_type="application/json",
    )
    assert response.status_code == 200
    return json.loads(response.data)


def _add_user(app: object, *, is_operator: int = 0) -> str:
    user_bid = uuid.uuid4().hex
    with app.app_context():
        db.session.add(
            UserInfo(
                user_bid=user_bid,
                user_identify=f"user-{user_bid[:8]}",
                state=USER_STATE_REGISTERED,
                is_operator=is_operator,
                deleted=0,
            )
        )
        db.session.commit()
    return user_bid


def _admin(app: object) -> UserInfo:
    with app.app_context():
        return UserInfo.query.filter_by(user_identify="admin", deleted=0).one()


def test_generated_passwords_are_random_and_pass_strength_rules() -> None:
    passwords = {generate_bootstrap_password() for _ in range(50)}

    assert len(passwords) == 50
    for password in passwords:
        assert len(password) == 20
        validate_password_strength(password)


def test_fresh_install_creates_admin_that_signs_in(
    app: object, test_client: object, post_auth: Mock
) -> None:
    result = _bootstrap(app)

    assert result.created is True
    assert result.username == BOOTSTRAP_ADMIN_USERNAME
    admin = _admin(app)
    assert admin.is_operator == 1
    assert admin.is_creator == 1
    assert admin.creator_activated_at is not None
    post_auth.assert_called_once_with(
        app,
        user_id=admin.user_bid,
        source="bootstrap_admin",
        login_context="admin",
        created_new_user=True,
    )

    body = _login(test_client, "admin", result.password)
    assert body["code"] == 0
    assert body["data"]["token"]
    assert body["data"]["userInfo"]["user_id"] == admin.user_bid


def test_admin_is_created_even_when_another_account_signed_in_first(
    app: object,
) -> None:
    earlier_user = _add_user(app)

    result = _bootstrap(app)

    assert result.created is True
    assert _admin(app).is_operator == 1
    with app.app_context():
        earlier = UserInfo.query.filter_by(user_bid=earlier_user).one()
        assert earlier.is_operator == 0
        assert earlier.is_creator == 0


def test_existing_operator_skips_bootstrap(app: object, post_auth: Mock) -> None:
    _add_user(app, is_operator=1)

    result = _bootstrap(app)

    assert result.created is False
    assert result.reason == "operator_exists"
    assert result.password == ""
    post_auth.assert_not_called()
    with app.app_context():
        assert UserInfo.query.filter_by(user_identify="admin").count() == 0


def test_password_lost_before_the_first_sign_in_is_replaced(
    app: object, test_client: object, post_auth: Mock
) -> None:
    first = _bootstrap(app)
    admin_bid = _admin(app).user_bid

    second = _bootstrap(app)

    assert second.created is False
    assert second.reason == "password_replaced"
    assert second.username == "admin"
    assert second.password not in {"", first.password}
    assert _admin(app).user_bid == admin_bid
    post_auth.assert_called_once()
    assert _login(test_client, "admin", first.password)["code"] != 0
    assert _login(test_client, "admin", second.password)["code"] == 0


def test_password_is_kept_after_the_first_sign_in(
    app: object, test_client: object
) -> None:
    first = _bootstrap(app)
    assert _login(test_client, "admin", first.password)["code"] == 0
    with app.app_context():
        # Signing out removes the session, but not the fact of the sign-in.
        db.session.query(UserToken).delete()
        db.session.commit()

    second = _bootstrap(app)

    assert second.reason == "operator_exists"
    assert second.username == ""
    assert second.password == ""
    assert _login(test_client, "admin", first.password)["code"] == 0


def test_failed_sign_in_does_not_protect_the_password(
    app: object, test_client: object
) -> None:
    _bootstrap(app)
    assert _login(test_client, "admin", "Wrong1Password")["code"] != 0

    assert _bootstrap(app).reason == "password_replaced"


def test_unused_password_is_kept_when_another_operator_exists(
    app: object, test_client: object
) -> None:
    first = _bootstrap(app)
    _add_user(app, is_operator=1)

    second = _bootstrap(app)

    assert second.reason == "operator_exists"
    assert second.password == ""
    assert _login(test_client, "admin", first.password)["code"] == 0


def test_password_set_by_another_flow_is_kept(app: object, test_client: object) -> None:
    _bootstrap(app)
    with app.app_context():
        credential = AuthCredential.query.filter_by(
            identifier="admin", provider_name="password"
        ).one()
        set_password_hash(credential, hash_password("Chosen1Password"))
        db.session.commit()

    assert _bootstrap(app).reason == "operator_exists"
    assert _login(test_client, "admin", "Chosen1Password")["code"] == 0


def test_configured_password_replaces_an_unused_one_once(
    app: object, test_client: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _bootstrap(app)

    _configure_password(monkeypatch, "short")
    assert _bootstrap(app).reason == "invalid_configured_password"

    _configure_password(monkeypatch, "Configured1Password")
    replaced = _bootstrap(app)
    assert replaced.reason == "password_replaced"
    assert replaced.password_from_config is True
    assert replaced.password == ""
    assert _bootstrap(app).reason == "operator_exists"
    assert _login(test_client, "admin", first.password)["code"] != 0
    assert _login(test_client, "admin", "Configured1Password")["code"] == 0


def test_removing_the_configured_password_before_sign_in_generates_one(
    app: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_password(monkeypatch, "Chosen1Password")
    assert _bootstrap(app).password_from_config is True
    _configure_password(monkeypatch, "")

    result = _bootstrap(app)

    assert result.reason == "password_replaced"
    assert result.password
    assert result.password_from_config is False


def test_rejected_configured_password_keeps_the_unused_one(
    app: object, test_client: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _bootstrap(app)
    _configure_password(monkeypatch, "short")

    assert _bootstrap(app).reason == "invalid_configured_password"
    assert _login(test_client, "admin", first.password)["code"] == 0


def test_taken_admin_username_is_skipped_without_a_password(
    app: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Simulate a concurrent run that created "admin" after the operator check.
    monkeypatch.setattr(admin_bootstrap, "_active_operators", list)
    first = _bootstrap(app)
    second = _bootstrap(app)

    assert first.created is True
    assert second.created is False
    assert second.reason == "username_taken"
    assert second.password == ""


def test_admin_owns_the_single_demo_course(app: object) -> None:
    shifu_bid = uuid.uuid4().hex[:32]
    with app.app_context():
        db.session.add(PublishedShifu(shifu_bid=shifu_bid, title="Published demo"))
        db.session.add(DraftShifu(shifu_bid=shifu_bid, title="Draft demo"))
        db.session.commit()

    _bootstrap(app)

    admin_bid = _admin(app).user_bid
    with app.app_context():
        published = PublishedShifu.query.filter_by(shifu_bid=shifu_bid).one()
        draft = DraftShifu.query.filter_by(shifu_bid=shifu_bid).one()
        assert published.created_user_bid == admin_bid
        assert draft.created_user_bid == admin_bid


def test_admin_does_not_take_over_when_several_courses_exist(app: object) -> None:
    with app.app_context():
        for title in ("First", "Second"):
            db.session.add(PublishedShifu(shifu_bid=uuid.uuid4().hex[:32], title=title))
        db.session.commit()

    _bootstrap(app)

    admin_bid = _admin(app).user_bid
    with app.app_context():
        owners = {row.created_user_bid for row in PublishedShifu.query.all()}
        assert admin_bid not in owners


def test_admin_can_view_both_imported_demos(
    app: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    demo_bids = {
        "DEMO_SHIFU_BID": uuid.uuid4().hex[:32],
        "DEMO_EN_SHIFU_BID": uuid.uuid4().hex[:32],
    }
    monkeypatch.setattr(
        "flaskr.service.user.utils.get_dynamic_config",
        lambda key, default="": demo_bids.get(key, default),
    )
    with app.app_context():
        for key, shifu_bid in demo_bids.items():
            db.session.add(
                PublishedShifu(
                    shifu_bid=shifu_bid, title=key, created_user_bid="system"
                )
            )
        db.session.commit()

    _bootstrap(app)

    admin_bid = _admin(app).user_bid
    with app.app_context():
        auths = AiCourseAuth.query.filter_by(user_id=admin_bid, status=1).all()
        assert {auth.course_id for auth in auths} == set(demo_bids.values())
        assert all(json.loads(auth.auth_type) == ["view"] for auth in auths)
        # Two courses: view access only, ownership stays with the importer.
        owners = {row.created_user_bid for row in PublishedShifu.query.all()}
        assert owners == {"system"}


def test_admin_does_not_take_over_a_teacher_owned_single_course(app: object) -> None:
    teacher_bid = _add_user(app)
    shifu_bid = uuid.uuid4().hex[:32]
    with app.app_context():
        db.session.add(
            PublishedShifu(
                shifu_bid=shifu_bid,
                title="Teacher course",
                created_user_bid=teacher_bid,
            )
        )
        db.session.add(
            DraftShifu(
                shifu_bid=shifu_bid,
                title="Teacher course",
                created_user_bid=teacher_bid,
            )
        )
        db.session.commit()

    assert _bootstrap(app).created is True

    with app.app_context():
        assert (
            PublishedShifu.query.filter_by(shifu_bid=shifu_bid).one().created_user_bid
            == teacher_bid
        )
        assert (
            DraftShifu.query.filter_by(shifu_bid=shifu_bid).one().created_user_bid
            == teacher_bid
        )


def test_failed_role_grant_rolls_back_so_the_next_start_retries(
    app: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_grant = admin_bootstrap._grant_bootstrap_admin_roles
    calls: list[str] = []

    def fail_first_grant(grant_app: object, user_bid: str) -> bool:
        calls.append(user_bid)
        if len(calls) == 1:
            message = "grant failed"
            raise RuntimeError(message)
        return real_grant(grant_app, user_bid)

    monkeypatch.setattr(
        admin_bootstrap, "_grant_bootstrap_admin_roles", fail_first_grant
    )
    with pytest.raises(RuntimeError):
        _bootstrap(app)
    with app.app_context():
        assert UserInfo.query.filter_by(user_identify="admin").count() == 0
        assert AuthCredential.query.filter_by(identifier="admin").count() == 0

    retried = _bootstrap(app)
    assert retried.created is True
    assert _admin(app).is_operator == 1


def test_waits_longer_than_a_lock_left_by_a_killed_start(
    app: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = Mock()
    lock.acquire.return_value = False
    create_lock = Mock(return_value=lock)
    monkeypatch.setattr(admin_bootstrap.cache, "lock", create_lock)

    result = _bootstrap(app)

    assert result.reason == "busy"
    lease = create_lock.call_args.kwargs["timeout"]
    assert lock.acquire.call_args.kwargs["blocking_timeout"] > lease
    lock.release.assert_not_called()


def test_unreachable_lock_creates_nothing(
    app: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A Redis lock connects only when it is acquired, so the error comes there.
    lock = Mock()
    lock.acquire.side_effect = ConnectionError("redis is down")
    with monkeypatch.context() as patched:
        patched.setattr(admin_bootstrap.cache, "lock", Mock(return_value=lock))
        assert _bootstrap(app).reason == "lock_unavailable"

    assert _bootstrap(app).reason == "created"


def test_password_that_could_not_be_shown_is_replaced_on_the_next_start(
    app: object, test_client: object
) -> None:
    def announce(_result: BootstrapAdminResult) -> None:
        message = "stdout is closed"
        raise OSError(message)

    with pytest.raises(OSError, match="stdout is closed"):
        bootstrap_admin_account(app, announce=announce)

    result = _bootstrap(app)
    assert result.reason == "password_replaced"
    assert _login(test_client, "admin", result.password)["code"] == 0


def test_password_is_announced_before_another_start_can_replace_it(
    app: object, post_auth: Mock
) -> None:
    lock_name = f"{get_redis_key_prefix(app)}bootstrap_admin"
    reasons: list[str] = []

    def announce(result: BootstrapAdminResult) -> None:
        # A concurrent start must still be waiting, or it could announce its
        # newer password first and leave this dead one as the last in the log.
        assert cache.lock(lock_name).acquire(blocking=False) is False
        # Slow or failing follow-up work must not delay the announcement.
        assert post_auth.call_count == len(reasons)
        reasons.append(result.reason)

    bootstrap_admin_account(app, announce=announce)
    bootstrap_admin_account(app, announce=announce)

    assert reasons == ["created", "password_replaced"]
    post_auth.assert_called_once()


def test_failed_post_auth_still_returns_the_password(
    app: object, test_client: object, post_auth: Mock
) -> None:
    post_auth.side_effect = RuntimeError("plugin lookup failed")

    result = _bootstrap(app)

    post_auth.assert_called_once()
    assert result.created is True
    assert _admin(app).is_operator == 1
    assert _login(test_client, "admin", result.password)["code"] == 0


def test_configured_password_is_used_and_not_returned(
    app: object, test_client: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured = "Configured1Password"
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", configured)

    result = _bootstrap(app)

    assert result.created is True
    assert result.password_from_config is True
    assert result.password == ""
    assert _login(test_client, "admin", configured)["code"] == 0


def test_weak_configured_password_creates_nothing(
    app: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "short")

    result = _bootstrap(app)

    assert result.created is False
    assert result.reason == "invalid_configured_password"
    assert result.password == ""
    with app.app_context():
        assert UserInfo.query.filter_by(user_identify="admin").count() == 0


def test_draft_only_course_counts_toward_the_course_total(app: object) -> None:
    demo_bid = uuid.uuid4().hex[:32]
    with app.app_context():
        db.session.add(PublishedShifu(shifu_bid=demo_bid, title="Published demo"))
        db.session.add(DraftShifu(shifu_bid=demo_bid, title="Published demo"))
        db.session.add(DraftShifu(shifu_bid=uuid.uuid4().hex[:32], title="Draft only"))
        db.session.commit()

    _bootstrap(app)

    admin_bid = _admin(app).user_bid
    with app.app_context():
        published = PublishedShifu.query.filter_by(shifu_bid=demo_bid).one()
        assert published.created_user_bid != admin_bid


def test_teacher_owned_draft_blocks_the_demo_transfer(app: object) -> None:
    teacher_bid = _add_user(app)
    shifu_bid = uuid.uuid4().hex[:32]
    with app.app_context():
        db.session.add(PublishedShifu(shifu_bid=shifu_bid, title="Demo"))
        db.session.add(
            DraftShifu(shifu_bid=shifu_bid, title="Demo", created_user_bid=teacher_bid)
        )
        db.session.commit()

    _bootstrap(app)

    admin_bid = _admin(app).user_bid
    with app.app_context():
        published = PublishedShifu.query.filter_by(shifu_bid=shifu_bid).one()
        draft = DraftShifu.query.filter_by(shifu_bid=shifu_bid).one()
        assert published.created_user_bid != admin_bid
        assert draft.created_user_bid == teacher_bid
