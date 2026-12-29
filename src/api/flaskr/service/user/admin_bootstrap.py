"""Bootstrap the administrator account of an installation.

Signing in never grants the operator role: being the first account is not proof
of owning the deployment. Instead, an installation without any operator gets an
``admin`` username account with a random password. It receives the operator and
creator roles and, when the installation holds exactly one course, ownership of
that bundled demo course. The password is handed to the caller to show the
person running the command.

The password exists only in that output, usually a container log that is lost
when the container is recreated. Until someone signs in with it, each run
therefore replaces it and hands over the new one, as long as the account is the
only operator.
"""

from __future__ import annotations

import contextlib
import secrets
import string
from dataclasses import dataclass
from typing import TYPE_CHECKING

from flaskr.common.cache_provider import cache
from flaskr.common.config import get_redis_key_prefix
from flaskr.dao import db
from flaskr.dao.uow import app_context_scope, unit_of_work
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.service.shifu.models import DraftShifu, PublishedShifu
from flaskr.service.user.consts import CREDENTIAL_STATE_VERIFIED
from flaskr.service.user.models import UserInfo
from flaskr.service.user.operator_account_creation import (
    create_operator_password_account,
)
from flaskr.service.user.password_utils import (
    hash_password,
    validate_password_strength,
    verify_password,
)
from flaskr.service.user.repository import (
    get_password_hash,
    is_password_unused,
    lock_password_credential,
    lock_user_for_auth,
    mark_password_unused,
    mark_user_roles,
    set_password_hash,
)
from flaskr.service.user.utils import (
    ensure_demo_course_permissions,
    mark_creator_role_if_needed,
    run_creator_granted_post_auth,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from flask import Flask

BOOTSTRAP_ADMIN_USERNAME = "admin"
BOOTSTRAP_ADMIN_NICKNAME = "Admin"
BOOTSTRAP_OPERATOR_USER_BID = "system-bootstrap"
BOOTSTRAP_POST_AUTH_SOURCE = "bootstrap_admin"
BOOTSTRAP_PASSWORD_LENGTH = 20
REASON_BUSY = "busy"
REASON_CONFIG_REJECTED = "invalid_configured_password"
REASON_LOCK_UNAVAILABLE = "lock_unavailable"
REASON_OPERATOR_EXISTS = "operator_exists"
REASON_PASSWORD_REPLACED = "password_replaced"  # noqa: S105 - a status name
# Owner recorded by ``flask console update_demo_shifu`` for imported demos.
DEMO_COURSE_OWNERS = frozenset({"", "system"})
_LOCK_TIMEOUT_SECONDS = 60
# Longer than the lease, so a lock left by a killed container expires first.
_LOCK_WAIT_SECONDS = 70
_PASSWORD_ALPHABET = string.ascii_letters + string.digits


@dataclass(frozen=True)
class BootstrapAdminResult:
    """Outcome of an admin bootstrap attempt."""

    created: bool
    reason: str
    # Set together with ``username``.
    user_bid: str = ""
    # Set whenever there is a password to show: on creation, and when a
    # password that nobody has used yet was replaced.
    username: str = ""
    # Empty when the password came from BOOTSTRAP_ADMIN_PASSWORD.
    password: str = ""
    password_from_config: bool = False


def generate_bootstrap_password(length: int = BOOTSTRAP_PASSWORD_LENGTH) -> str:
    """Return a random password with at least one letter and one digit."""
    while True:
        password = "".join(secrets.choice(_PASSWORD_ALPHABET) for _ in range(length))
        if any(char.isalpha() for char in password) and any(
            char.isdigit() for char in password
        ):
            return password


def _active_operators() -> list[UserInfo]:
    """Return at most two operators: enough to tell none, one and several."""
    return (
        UserInfo.query.filter(
            UserInfo.deleted == 0,
            UserInfo.is_operator == 1,
        )
        .order_by(UserInfo.id.asc())
        .limit(2)
        .all()
    )


def _replace_unused_password(
    operators: list[UserInfo], configured_password: str
) -> BootstrapAdminResult:
    """Replace the only operator's password if nobody has signed in with it.

    Runs inside the caller's unit of work.
    """
    unchanged = BootstrapAdminResult(created=False, reason=REASON_OPERATOR_EXISTS)
    if len(operators) != 1:
        return unchanged
    user_bid = operators[0].user_bid
    # Same lock order as sign-in, which clears the mark: either the sign-in
    # commits first and nothing changes here, or it fails on the old password.
    if lock_user_for_auth(user_bid) is None:
        return unchanged
    credential = lock_password_credential(user_bid=user_bid)
    if (
        credential is None
        or credential.state != CREDENTIAL_STATE_VERIFIED
        or not is_password_unused(credential)
    ):
        return unchanged
    if configured_password:
        if not _is_acceptable_password(configured_password):
            return BootstrapAdminResult(created=False, reason=REASON_CONFIG_REJECTED)
        if verify_password(configured_password, get_password_hash(credential)):
            return unchanged
    password = configured_password or generate_bootstrap_password()
    set_password_hash(credential, hash_password(password))
    mark_password_unused(credential)
    return BootstrapAdminResult(
        created=False,
        reason=REASON_PASSWORD_REPLACED,
        user_bid=user_bid,
        username=credential.identifier,
        password="" if configured_password else password,
        password_from_config=bool(configured_password),
    )


def _is_acceptable_password(password: str) -> bool:
    try:
        validate_password_strength(password)
    except AppError:
        return False
    return True


def _assign_single_demo_course(user_bid: str) -> None:
    """Give the admin the bundled demo course when it is the only course.

    A course counts once whether it has a published record, a draft record or
    both. Only a course whose records are all still owned by the demo importer
    moves, so a course a teacher authored is never taken over.
    """
    records: list[PublishedShifu | DraftShifu] = [
        *PublishedShifu.query.filter(PublishedShifu.deleted == 0).all(),
        *DraftShifu.query.filter(DraftShifu.deleted == 0).all(),
    ]
    if len({record.shifu_bid for record in records}) != 1:
        return
    if any(
        (record.created_user_bid or "") not in DEMO_COURSE_OWNERS for record in records
    ):
        return
    # Permission checks read the owner from both the published and draft records.
    for record in records:
        record.created_user_bid = user_bid
    db.session.flush()


def _grant_bootstrap_admin_roles(app: Flask, user_bid: str) -> bool:
    """Make ``user_bid`` an operator and creator; return whether creator is new.

    Runs inside the caller's unit of work.
    """
    creator_granted_now = mark_creator_role_if_needed(user_bid)
    mark_user_roles(user_bid, is_operator=True)
    credential = lock_password_credential(user_bid=user_bid)
    if credential is not None:
        mark_password_unused(credential)
    # The demo import ran before this account existed, so it could not grant
    # the demos to it; grant them now, whether or not ownership moves below.
    ensure_demo_course_permissions(app, user_bid)
    _assign_single_demo_course(user_bid)
    return creator_granted_now


def _create_admin_account(
    app: Flask, configured_password: str
) -> tuple[BootstrapAdminResult, bool]:
    """Create the account inside the caller's unit of work.

    Returns the result and whether creator access was newly granted.
    """
    # Report a rejected configured password by name; the value is a secret, so
    # the error raised by the strength check is not shown.
    if configured_password and not _is_acceptable_password(configured_password):
        return BootstrapAdminResult(created=False, reason=REASON_CONFIG_REJECTED), False
    password = configured_password or generate_bootstrap_password()
    try:
        created = create_operator_password_account(
            app,
            operator_user_bid=BOOTSTRAP_OPERATOR_USER_BID,
            username=BOOTSTRAP_ADMIN_USERNAME,
            password=password,
            nickname=BOOTSTRAP_ADMIN_NICKNAME,
        )
    except AppError as error:
        if error.code == ERROR_CODE["server.user.usernameAlreadyRegistered"]:
            return BootstrapAdminResult(created=False, reason="username_taken"), False
        raise
    user_bid = created["user_bid"]
    creator_granted_now = _grant_bootstrap_admin_roles(app, user_bid)
    result = BootstrapAdminResult(
        created=True,
        reason="created",
        user_bid=user_bid,
        username=created["username"],
        # Never echo back a configured secret.
        password="" if configured_password else password,
        password_from_config=bool(configured_password),
    )
    return result, creator_granted_now


def bootstrap_admin_account(
    app: Flask, *, announce: Callable[[BootstrapAdminResult], None]
) -> BootstrapAdminResult:
    """Create the ``admin`` account when the installation has no operator.

    When that account exists but nobody has signed in with its password, replace
    the password instead, so that one lost with a container log is recoverable.

    ``announce`` shows the credentials whenever there are any to show. It runs
    after the commit but before the lock is released, so when several containers
    start together the password announced last is the one that works.
    """
    # Serialize concurrent container starts from the check to the announcement.
    lock = cache.lock(
        f"{get_redis_key_prefix(app)}bootstrap_admin",
        timeout=_LOCK_TIMEOUT_SECONDS,
        blocking_timeout=_LOCK_WAIT_SECONDS,
    )
    try:
        acquired = lock.acquire(blocking=True, blocking_timeout=_LOCK_WAIT_SECONDS)
    except Exception:
        # Redis is configured but cannot be reached. Going on without the lock
        # could let two containers print passwords of which only one works.
        app.logger.exception("Bootstrap admin lock is unavailable")
        return BootstrapAdminResult(created=False, reason=REASON_LOCK_UNAVAILABLE)
    if not acquired:
        return BootstrapAdminResult(created=False, reason=REASON_BUSY)
    configured_password = str(app.config.get("BOOTSTRAP_ADMIN_PASSWORD") or "")
    creator_granted_now = False
    try:
        # One transaction: an account is never left without its roles, so a
        # failed run is retried on the next start instead of being skipped.
        with app_context_scope(app), unit_of_work():
            operators = _active_operators()
            if operators:
                result = _replace_unused_password(operators, configured_password)
            else:
                result, creator_granted_now = _create_admin_account(
                    app, configured_password
                )
        if result.username:
            announce(result)
    finally:
        # An expired lock must not turn a committed creation into a failure.
        with contextlib.suppress(Exception):
            lock.release()

    if result.username:
        app.logger.info(
            "security_event=bootstrap_admin_%s target_user_bid=%s",
            result.reason,
            result.user_bid,
        )
    if creator_granted_now:
        # Same follow-up as any other creator grant, such as trial credits. The
        # account already works, so a failure here must not fail the command.
        try:
            run_creator_granted_post_auth(
                app,
                user_id=result.user_bid,
                source=BOOTSTRAP_POST_AUTH_SOURCE,
                login_context="admin",
                created_new_user=True,
            )
        except Exception:
            app.logger.exception(
                "Bootstrap admin post-auth failed: user_id=%s", result.user_bid
            )
    return result
