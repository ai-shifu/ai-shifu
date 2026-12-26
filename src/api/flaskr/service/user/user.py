# user service
# written by yfge
#


"""Implement user account and authentication operations."""

import hashlib
import re
import uuid

from flask import Flask
from flaskr.api.wechat import get_wechat_access_token
from flaskr.common.shifu_context import without_shifu_context
from flaskr.dao import db, uow
from flaskr.dao.uow import app_context_scope, unit_of_work
from flaskr.service.billing.api import (
    resolve_checkout_creator_bid,
    resolve_provider_credential_context,
)
from flaskr.service.common.dtos import USER_STATE_UNREGISTERED, UserToken
from flaskr.service.common.models import raise_error
from flaskr.service.common.oss_utils import (
    OSS_PROFILE_DEFAULT,
    create_oss_bucket,
    get_image_content_type,
    get_oss_config,
    warm_up_cdn,
)
from flaskr.service.common.storage import (
    STORAGE_PROVIDER_LOCAL,
    STORAGE_PROVIDER_OSS,
    StorageUploadResult,
    get_local_storage_path,
    upload_to_storage,
)
from flaskr.service.user.models import UserConversion

from .repository import (
    build_user_info_from_aggregate,
    create_user_entity,
    ensure_user_aggregate,
    find_credential,
    get_user_entity_by_bid,
    load_user_aggregate,
    update_user_entity_fields,
    upsert_wechat_credentials,
)
from .utils import generate_token

# generate temp user for anonymous user
# written by yfge


def generate_temp_user(
    app: Flask,
    temp_id: str,
    user_source: object = "web",
    wx_code: object = None,
    language: object = "en-US",
) -> UserToken:
    """Generate temp user."""

    def generate_committed_token(user_id: str) -> str:
        """Persist a guest token; it joins the surrounding unit of work."""
        with unit_of_work():
            return generate_token(app, user_id=user_id)

    with app_context_scope(app), unit_of_work():
        convert_user = UserConversion.query.filter(
            UserConversion.conversion_id == temp_id,
            UserConversion.conversion_source == user_source,
        ).first()
        wx_app_id = wx_openid = wx_unionid = ""
        if wx_code:
            wx_app_id, wx_openid, wx_unionid = _exchange_wechat_code(app, wx_code)
        wx_open_identifier, wx_union_identifier = _wechat_identifiers(
            wx_app_id, wx_openid, wx_unionid
        )
        if not convert_user:
            if wx_openid != "":
                credential = find_credential(
                    provider_name="wechat", identifier=wx_open_identifier
                )
                if credential:
                    aggregate = load_user_aggregate(credential.user_bid)
                    if aggregate:
                        return UserToken(
                            build_user_info_from_aggregate(aggregate),
                            token=generate_committed_token(aggregate.user_bid),
                        )
            user_id = uuid.uuid4().hex
            new_convert_user = UserConversion(
                user_id=user_id,
                conversion_uuid=temp_id,
                conversion_id=temp_id,
                conversion_source=user_source,
                conversion_status=0,
            )
            db.session.add(new_convert_user)
            new_entity = create_user_entity(
                user_bid=user_id,
                identify=user_id,
                nickname="",
                language=language,
                state=USER_STATE_UNREGISTERED,
            )
            if wx_openid:
                upsert_wechat_credentials(
                    app,
                    user_bid=new_entity.user_bid,
                    open_id=wx_openid,
                    union_id=wx_unionid,
                    open_identifier=wx_open_identifier,
                    union_identifier=wx_union_identifier,
                    verified=True,
                )
            aggregate = load_user_aggregate(user_id)
            if not aggregate:
                raise_error("USER.USER_NOT_FOUND")
            token = generate_committed_token(user_id)
            return UserToken(build_user_info_from_aggregate(aggregate), token=token)
        if wx_openid != "":
            credential = find_credential(
                provider_name="wechat", identifier=wx_open_identifier
            )
            if credential:
                aggregate = load_user_aggregate(credential.user_bid)
                if aggregate:
                    return UserToken(
                        build_user_info_from_aggregate(aggregate),
                        token=generate_committed_token(aggregate.user_bid),
                    )

        aggregate, _ = ensure_user_aggregate(app, user_bid=convert_user.user_id)
        if wx_openid:
            upsert_wechat_credentials(
                app,
                user_bid=aggregate.user_bid,
                open_id=wx_openid,
                union_id=wx_unionid,
                open_identifier=wx_open_identifier,
                union_identifier=wx_union_identifier,
                verified=True,
            )
        refreshed = load_user_aggregate(convert_user.user_id)
        if not refreshed:
            raise_error("USER.USER_NOT_FOUND")
        token = generate_committed_token(refreshed.user_bid)
        return UserToken(build_user_info_from_aggregate(refreshed), token=token)


def update_user_open_id(app: Flask, user_id: str, wx_code: str) -> str:
    """Update user open ID."""
    app.logger.info("auth_event=wechat_openid_exchange_started")
    with app_context_scope(app), unit_of_work():
        aggregate = load_user_aggregate(user_id)
        if not aggregate:
            app.logger.error("user not found")
            return ""

        wx_app_id, wx_openid, wx_unionid = _exchange_wechat_code(app, wx_code)
        if not wx_openid:
            return ""

        wx_open_identifier, wx_union_identifier = _wechat_identifiers(
            wx_app_id, wx_openid, wx_unionid
        )
        # Compare within the same WeChat app: an open ID this account holds for
        # another app is a different binding, not a stale copy of this one.
        if aggregate.wechat_open_id_for_app(wx_app_id, strict=True) != wx_openid:
            upsert_wechat_credentials(
                app,
                user_bid=aggregate.user_bid,
                open_id=wx_openid,
                union_id=wx_unionid,
                open_identifier=wx_open_identifier,
                union_identifier=wx_union_identifier,
                verified=True,
            )
            app.logger.info("auth_event=wechat_openid_binding_updated")
        return wx_openid


def _domain_wechat_credentials(app: Flask) -> tuple[str, str] | None:
    """Use a complete verified OAuth integration or the platform credentials."""
    creator_bid = resolve_checkout_creator_bid(app)
    if not creator_bid:
        return None
    context = resolve_provider_credential_context(
        app, creator_bid=creator_bid, provider="wechat_oauth"
    )
    if context is None:
        return None
    app_id = str(context.public_config.get("app_id") or "").strip()
    app_secret = str(context.secret_config.get("app_secret") or "").strip()
    if not app_id or not app_secret:
        message = "Incomplete WeChat OAuth integration"
        raise RuntimeError(message)
    return app_id, app_secret


def _exchange_wechat_code(app: Flask, code: str) -> tuple[str, str, str]:
    """Use one app for both the code exchange and the stored identifier."""
    with without_shifu_context():
        credentials = _domain_wechat_credentials(app)
        data = get_wechat_access_token(app, code, credentials=credentials) or {}
    app_id = credentials[0] if credentials else ""
    return app_id, str(data.get("openid") or ""), str(data.get("unionid") or "")


def _wechat_identifiers(app_id: str, open_id: str, union_id: str) -> tuple[str, str]:
    """Scope custom-app subjects while preserving platform-app identifiers."""
    if not app_id:
        return open_id, union_id
    return (
        f"{app_id}:{open_id}" if open_id else "",
        f"{app_id}:{union_id}" if union_id else "",
    )


def _previous_avatar_key(old_url: str, uploaded: StorageUploadResult) -> str | None:
    """Recognize a prior upload in the same account namespace and storage location."""
    if not old_url or old_url == uploaded.url:
        return None
    directory, _, leaf = old_url.rpartition("/")
    if not re.fullmatch(r"[0-9a-f]{32}", leaf):
        return None
    if not uploaded.url.endswith("/" + uploaded.object_key):
        return None
    # Both URL builders append the server-selected, owner-scoped object key.
    # Legacy, external, and other accounts' URLs are display references only.
    if directory != uploaded.url.rpartition("/")[0]:
        return None
    return f"{uploaded.object_key.rpartition('/')[0]}/{leaf}"


def _delete_avatar_object(
    app: Flask, uploaded: StorageUploadResult, object_key: str
) -> None:
    """Best-effort deletion from the provider that owns this avatar object."""
    try:
        if uploaded.provider == STORAGE_PROVIDER_LOCAL:
            get_local_storage_path(OSS_PROFILE_DEFAULT, object_key).unlink(
                missing_ok=True
            )
        elif uploaded.provider == STORAGE_PROVIDER_OSS:
            config = get_oss_config(OSS_PROFILE_DEFAULT)
            if config.bucket != uploaded.bucket:
                return
            bucket = create_oss_bucket(config)
            if bucket.object_exists(object_key):
                bucket.delete_object(object_key)
    except Exception as exc:
        app.logger.warning("Avatar cleanup failed: %s", type(exc).__name__)


def upload_user_avatar(app: Flask, user_id: str, avatar: object) -> str:
    """Replace the account's avatar and clean up only its own stored objects."""
    uow.require_transaction_owner("upload_user_avatar", app)
    with app_context_scope(app):
        with unit_of_work():
            entity = get_user_entity_by_bid(user_id)
            if not entity:
                raise_error("USER.USER_NOT_FOUND")
            owner_id = entity.user_bid

        namespace = hashlib.sha256(owner_id.encode("utf-8")).hexdigest()
        result = upload_to_storage(
            app,
            file_content=avatar,
            object_key=f"avatars/{namespace}/{uuid.uuid4().hex}",
            content_type=get_image_content_type(avatar.filename),
            profile=OSS_PROFILE_DEFAULT,
            warm_up=False,
        )
        try:
            with unit_of_work():
                # Another upload may have finished while this file was in transit.
                entity = get_user_entity_by_bid(owner_id, for_update=True)
                if not entity:
                    raise_error("USER.USER_NOT_FOUND")
                old_key = _previous_avatar_key(entity.avatar, result)
                update_user_entity_fields(entity, avatar=result.url)
                if old_key:
                    uow.on_commit(lambda: _delete_avatar_object(app, result, old_key))
                if result.provider == STORAGE_PROVIDER_OSS:

                    def warm_up() -> None:
                        config = get_oss_config(OSS_PROFILE_DEFAULT)
                        if not warm_up_cdn(app, result.url, config):
                            app.logger.warning("Avatar CDN warm-up failed")

                    uow.on_commit(warm_up)
        except Exception:
            _delete_avatar_object(app, result, result.object_key)
            raise

        return result.url
