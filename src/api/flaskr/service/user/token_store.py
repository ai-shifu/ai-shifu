"""Define token lookup and persistence provider contracts."""

from __future__ import annotations

import contextlib
import datetime as dt
from dataclasses import dataclass
from typing import TYPE_CHECKING

from flaskr.common.cache_provider import cache
from flaskr.dao import db, uow
from flaskr.service.common.session_attribution import discard_session_skill_attribution
from flaskr.service.user.models import UserToken as UserTokenModel
from flaskr.service.user.repository import lock_user_for_auth
from flaskr.util.datetime import now_utc

if TYPE_CHECKING:
    from flask import Flask


@dataclass(frozen=True)
class TokenLookupResult:
    """Capture a stored token and its expiration state."""

    user_id: str


@dataclass(frozen=True)
class SessionMetadata:
    """Describe where a session came from, so its owner can recognise it.

    Every field is display-only and recorded once, when the session is created.
    None of it takes part in deciding whether a token is valid.
    """

    session_bid: str = ""
    source: str = ""
    device_name: str = ""
    device_os: str = ""
    created_ip: str = ""


class TokenStoreProvider:
    """Cache-backed token store.

    - Always persists tokens to the database so the system can run without Redis.
    - Uses the configured cache provider (Redis when available, otherwise in-memory)
      as an accelerator for token lookups and sliding expiration.
    """

    def __init__(self) -> None:
        """Bind the shared cache provider used for token lookup acceleration."""
        self._cache = cache

    def _cache_key(self, app: Flask, token: str) -> str:
        prefix = app.config.get("REDIS_KEY_PREFIX_USER", "ai-shifu:user:")
        return f"{prefix}{token}"

    def discard_uncommitted(self, app: Flask, token: str) -> None:
        """Remove cache state when the transaction that owns a token fails."""
        with contextlib.suppress(Exception):
            self._cache.delete(self._cache_key(app, token))
            self._cache.delete(self._refresh_marker_key(app, token))

    def save(
        self,
        app: Flask,
        *,
        user_id: str,
        token: str,
        ttl_seconds: int,
        metadata: SessionMetadata | None = None,
    ) -> None:
        """Persist the current token value and how its session began."""
        if not user_id or not token:
            return

        # Share the account lock with password changes and resets. They revoke
        # sessions committed before the replacement and serialize later saves.
        lock_user_for_auth(user_id)
        ttl_seconds = int(ttl_seconds)
        now = now_utc()
        expires_at = now + dt.timedelta(seconds=ttl_seconds)

        record = (
            UserTokenModel.query.filter(UserTokenModel.token == token)
            .order_by(UserTokenModel.id.desc())
            .first()
        )
        if record is None:
            record = UserTokenModel(
                user_id=user_id,
                token=token,
                token_type=0,
                token_expired_at=expires_at,
            )
            if metadata is not None:
                # Creation metadata describes where the session began and
                # must not be replaced by a later save of the same token.
                record.session_bid = metadata.session_bid
                record.source = metadata.source
                record.device_name = metadata.device_name
                record.device_os = metadata.device_os
                record.created_ip = metadata.created_ip
            db.session.add(record)
        else:
            record.user_id = user_id
            record.token_expired_at = expires_at

        def populate_cache() -> None:
            try:
                self._cache.set(self._cache_key(app, token), user_id, ex=ttl_seconds)
            except Exception:
                # Cache failures should not block login flows.
                return

        # Authentication flows own their transaction. Do not expose a token in
        # cache when that transaction later rolls back.
        uow.on_commit(populate_cache)

    def revoke_all(self, app: Flask, *, user_id: str) -> int:
        """Delete every session in the caller's transaction and evict on commit."""
        records = (
            UserTokenModel.query.filter_by(user_id=user_id).with_for_update().all()
        )
        tokens = [record.token for record in records if record.token]
        for record in records:
            db.session.delete(record)

        def evict_revoked_sessions() -> None:
            for token in tokens:
                # Durable rows are authoritative even when an eviction fails.
                for key in (
                    self._cache_key(app, token),
                    self._refresh_marker_key(app, token),
                ):
                    try:
                        self._cache.delete(key)
                    except Exception:
                        app.logger.warning(
                            "could not evict a recovered account session"
                        )
                discard_session_skill_attribution(app, token=token)

        uow.on_commit(evict_revoked_sessions)
        return len(records)

    def _refresh_marker_key(self, app: Flask, token: str) -> str:
        return f"{self._cache_key(app, token)}:row"

    def _refresh_row_periodically(
        self, app: Flask, *, token: str, user_id: str, ttl_seconds: int
    ) -> bool | None:
        """Keep the stored expiry from falling behind a cache-served session.

        A cache hit renews only the cache entry, so a session in constant use
        would keep working while its row aged out. Anything reading the rows --
        the session list, and revoking every other session -- would then miss
        exactly the sessions that are most active.

        Writing the row on every hit would undo the point of the cache, so a
        marker with half the lifetime bounds this to one write per half-window.
        """
        marker = self._refresh_marker_key(app, token)
        with contextlib.suppress(Exception):
            if self._cache.get(marker):
                return True

        expires_at = now_utc() + dt.timedelta(seconds=ttl_seconds)
        try:
            # Authentication runs before the request handler and read-only
            # requests do not commit the scoped ORM session. Persist the sliding
            # expiry in its own transaction so teardown cannot roll it back.
            with db.engine.begin() as connection:
                result = connection.execute(
                    UserTokenModel.__table__.update()
                    .where(
                        UserTokenModel.token == token,
                        UserTokenModel.user_id == user_id,
                    )
                    .values(token_expired_at=expires_at)
                )
                if result.rowcount < 1:
                    return False
        except Exception:
            app.logger.warning("could not refresh token row expiry")
            return None

        with contextlib.suppress(Exception):
            self._cache.set(marker, "1", ex=max(1, ttl_seconds // 2))
        return True

    def get_and_refresh(
        self, app: Flask, *, token: str, expected_user_id: str, ttl_seconds: int
    ) -> TokenLookupResult | None:
        """Validate a token and return its user lookup result.

        Cache hits renew only the cache TTL. Database hits extend the persisted expiry
        and repopulate the cache.
        """
        if not token or not expected_user_id:
            return None

        ttl_seconds = int(ttl_seconds)
        cache_key = self._cache_key(app, token)

        # A cache outage must fall through to the database lookup below.
        with contextlib.suppress(Exception):
            cached_user_id = self._cache.getex(cache_key, ex=ttl_seconds)
            if isinstance(cached_user_id, bytes):
                cached_user_id = cached_user_id.decode("utf-8")
            if cached_user_id:
                if str(cached_user_id) == expected_user_id:
                    # Session revocation and account cancellation both delete the
                    # durable token row. Treat it as the source of truth on cache hits
                    # so a failed Redis eviction cannot keep either session alive.
                    durable_session = (
                        UserTokenModel.query.filter(
                            UserTokenModel.token == token,
                            UserTokenModel.user_id == expected_user_id,
                        )
                        .order_by(UserTokenModel.id.desc())
                        .first()
                    )
                    expires_at = getattr(durable_session, "token_expired_at", None)
                    if (
                        durable_session is None
                        or expires_at is None
                        or expires_at <= now_utc()
                    ):
                        with contextlib.suppress(Exception):
                            self._cache.delete(cache_key)
                            self._cache.delete(self._refresh_marker_key(app, token))
                        return None
                    refresh_result = self._refresh_row_periodically(
                        app,
                        token=token,
                        user_id=expected_user_id,
                        ttl_seconds=ttl_seconds,
                    )
                    # A missing row means the session was revoked between the
                    # validation query and the refresh write. Database errors are
                    # different: expiry renewal is best-effort and must not turn a
                    # valid request into a logout.
                    if refresh_result is False:
                        return None
                    return TokenLookupResult(user_id=expected_user_id)
                # Defensive: token should never map to a different user id.
                self._cache.delete(cache_key)

        now = now_utc()
        record = (
            UserTokenModel.query.filter(
                UserTokenModel.token == token,
                UserTokenModel.user_id == expected_user_id,
            )
            .order_by(UserTokenModel.id.desc())
            .first()
        )
        if record is None:
            return None

        expires_at = getattr(record, "token_expired_at", None)
        if expires_at is None or expires_at <= now:
            return None

        new_expires_at = now + dt.timedelta(seconds=ttl_seconds)
        with db.session.begin_nested():
            record.token_expired_at = new_expires_at

        with contextlib.suppress(Exception):
            self._cache.set(cache_key, expected_user_id, ex=ttl_seconds)

        return TokenLookupResult(user_id=expected_user_id)


token_store = TokenStoreProvider()
