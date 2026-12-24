"""Verify guest-account reuse, WeChat binding, and avatar storage cleanup."""

import uuid
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest
from flaskr.api import wechat
from flaskr.common.shifu_context import (
    clear_shifu_context,
    get_shifu_creator_bid,
    set_shifu_context,
)
from flaskr.dao import db
from flaskr.service.common.storage import StorageUploadResult
from flaskr.service.user import repository, user
from flaskr.service.user.models import AuthCredential, UserConversion, UserToken
from flaskr.service.user.models import UserInfo as UserEntity


@pytest.fixture
def identity(app: object) -> Iterator[SimpleNamespace]:
    with app.test_request_context():
        context = SimpleNamespace(user_bid=uuid.uuid4().hex, temp_id=uuid.uuid4().hex)
        repository.create_user_entity(
            user_bid=context.user_bid, identify=context.user_bid
        )
        db.session.commit()
        yield context
        db.session.rollback()
        guest_ids = [
            row.user_id
            for row in UserConversion.query.filter_by(
                conversion_id=context.temp_id
            ).all()
        ]
        account_ids = [context.user_bid, *guest_ids]
        UserToken.query.filter(UserToken.user_id.in_(account_ids)).delete(
            synchronize_session=False
        )
        AuthCredential.query.filter(AuthCredential.user_bid.in_(account_ids)).delete(
            synchronize_session=False
        )
        UserConversion.query.filter_by(conversion_id=context.temp_id).delete()
        UserEntity.query.filter(UserEntity.user_bid.in_(account_ids)).delete(
            synchronize_session=False
        )
        db.session.commit()


def test_guest_identifier_reuses_account_and_issues_a_distinct_session(
    app: object, identity: SimpleNamespace
) -> None:
    first = user.generate_temp_user(app, identity.temp_id, language="fr-FR")
    second = user.generate_temp_user(app, identity.temp_id, language="en-US")
    assert first.userInfo.user_id == second.userInfo.user_id
    assert first.token != second.token
    assert second.userInfo.language == "fr-FR"
    assert UserConversion.query.filter_by(conversion_id=identity.temp_id).count() == 1
    assert UserToken.query.filter_by(user_id=first.userInfo.user_id).count() == 2


@pytest.mark.parametrize("signed_in", [False, True])
@pytest.mark.parametrize("domain_owner", ["", "school"])
def test_wechat_exchange_and_binding_use_the_same_checkout_app(
    app: object,
    identity: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    signed_in: bool,
    domain_owner: str,
) -> None:
    def scoped_config(key: str, default: str) -> str:
        owner = get_shifu_creator_bid() or "platform"
        return {
            "WECHAT_APP_ID": f"{owner}-app",
            "WECHAT_APP_SECRET": f"{owner}-secret",
        }.get(key, default)

    monkeypatch.setattr(wechat, "get_config", scoped_config)
    # A configured platform app must not override custom-domain credentials.
    monkeypatch.setitem(
        app.config, "WECHAT_APP_ID", "platform-app" if domain_owner else ""
    )
    monkeypatch.setitem(
        app.config, "WECHAT_APP_SECRET", "platform-secret" if domain_owner else ""
    )
    monkeypatch.setattr(user, "resolve_checkout_creator_bid", lambda _app: domain_owner)
    integration = Mock(
        return_value=SimpleNamespace(
            public_config={"app_id": "school-app"},
            secret_config={"app_secret": "school-secret"},
        )
    )
    monkeypatch.setattr(user, "resolve_provider_credential_context", integration)
    exchange = Mock(
        return_value=SimpleNamespace(
            status_code=200,
            json=lambda: {"openid": "test-open", "unionid": "test-union"},
        )
    )
    monkeypatch.setattr(wechat.requests, "get", exchange)
    set_shifu_context("shared-course", "course-owner")
    try:
        if signed_in:
            user_bid = identity.user_bid
            user.update_user_open_id(app, user_bid, "test-code")
        else:
            login = user.generate_temp_user(app, identity.temp_id, wx_code="test-code")
            user_bid = login.userInfo.user_id
        assert get_shifu_creator_bid() == "course-owner"
    finally:
        clear_shifu_context()
    exchange.assert_called_once()
    query = parse_qs(urlsplit(exchange.call_args.args[0]).query)
    expected = domain_owner or "platform"
    assert query["appid"] == [f"{expected}-app"]
    assert query["secret"] == [f"{expected}-secret"]
    if domain_owner:
        integration.assert_called_once_with(
            app, creator_bid="school", provider="wechat_oauth"
        )
    else:
        integration.assert_not_called()
    prefix = "school-app:" if domain_owner else ""
    assert {
        row.identifier
        for row in repository.list_credentials(
            user_bid=user_bid, provider_name="wechat"
        )
    } == {f"{prefix}test-open", f"{prefix}test-union"}


@pytest.mark.parametrize("existing_conversion", [False, True])
def test_wechat_login_reuses_bound_account_even_when_guest_conversion_differs(
    app: object,
    identity: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    existing_conversion: bool,
) -> None:
    repository.upsert_wechat_credentials(
        app,
        user_bid=identity.user_bid,
        open_id="bound-open-id",
        union_id="bound-union-id",
        open_identifier="creator-app:bound-open-id",
        union_identifier="creator-app:bound-union-id",
    )
    db.session.commit()
    if existing_conversion:
        user.generate_temp_user(app, identity.temp_id)
    monkeypatch.setattr(
        user,
        "get_wechat_access_token",
        Mock(return_value={"openid": "bound-open-id", "unionid": "bound-union-id"}),
    )
    monkeypatch.setattr(
        user, "_domain_wechat_credentials", lambda _app: ("creator-app", "secret")
    )
    result = user.generate_temp_user(
        app, identity.temp_id, wx_code="authorization-code"
    )
    assert result.userInfo.user_id == identity.user_bid
    assert result.userInfo.wx_openid == "bound-open-id"
    assert result.token


@pytest.mark.parametrize("existing_conversion", [False, True])
@pytest.mark.parametrize(
    ("domain_owner", "expected_app"), [("", ""), ("school", "school-app")]
)
def test_wechat_login_binds_a_new_subject_to_the_guest_account(
    app: object,
    identity: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    existing_conversion: bool,
    domain_owner: str,
    expected_app: str,
) -> None:
    previous = (
        user.generate_temp_user(app, identity.temp_id) if existing_conversion else None
    )
    monkeypatch.setattr(
        user,
        "get_wechat_access_token",
        Mock(return_value={"openid": "fresh-open", "unionid": "fresh-union"}),
    )
    monkeypatch.setattr(
        user,
        "_domain_wechat_credentials",
        lambda _app: (expected_app, "secret") if domain_owner else None,
    )
    result = user.generate_temp_user(
        app, identity.temp_id, wx_code="authorization-code"
    )
    if previous:
        assert result.userInfo.user_id == previous.userInfo.user_id
    credentials = repository.list_credentials(
        user_bid=result.userInfo.user_id, provider_name="wechat"
    )
    prefix = f"{expected_app}:" if expected_app else ""
    assert {credential.identifier for credential in credentials} == {
        f"{prefix}fresh-open",
        f"{prefix}fresh-union",
    }
    assert (
        repository.load_user_aggregate(result.userInfo.user_id).wechat_union_id_for_app(
            expected_app
        )
        == "fresh-union"
    )


@pytest.mark.parametrize("provider_result", [None, {}])
def test_guest_creation_survives_wechat_response_without_subjects(
    app: object,
    identity: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    provider_result: object,
) -> None:
    monkeypatch.setattr(
        user, "get_wechat_access_token", Mock(return_value=provider_result)
    )
    result = user.generate_temp_user(
        app, identity.temp_id, wx_code="authorization-code"
    )
    assert result.token
    assert repository.list_credentials(user_bid=result.userInfo.user_id) == []


def test_update_wechat_binding_requires_existing_account(
    app: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    exchange = Mock()
    monkeypatch.setattr(user, "get_wechat_access_token", exchange)
    assert user.update_user_open_id(app, "missing-account", "authorization-code") == ""
    exchange.assert_not_called()


@pytest.mark.parametrize("provider_result", [None, {}, {"openid": ""}])
def test_update_wechat_binding_does_not_create_empty_credentials(
    app: object,
    identity: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    provider_result: object,
) -> None:
    monkeypatch.setattr(
        user, "get_wechat_access_token", Mock(return_value=provider_result)
    )
    assert user.update_user_open_id(app, identity.user_bid, "authorization-code") == ""
    assert repository.list_credentials(user_bid=identity.user_bid) == []


def test_update_wechat_binding_is_idempotent_and_scoped_to_creator_app(
    app: object, identity: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        user,
        "get_wechat_access_token",
        Mock(return_value={"openid": "updated-open", "unionid": "updated-union"}),
    )
    monkeypatch.setattr(
        user, "_domain_wechat_credentials", lambda _app: ("creator-app", "secret")
    )
    assert (
        user.update_user_open_id(app, identity.user_bid, "authorization-code")
        == "updated-open"
    )
    first_ids = [
        credential.credential_bid
        for credential in repository.list_credentials(user_bid=identity.user_bid)
    ]
    assert (
        user.update_user_open_id(app, identity.user_bid, "authorization-code")
        == "updated-open"
    )
    assert [
        credential.credential_bid
        for credential in repository.list_credentials(user_bid=identity.user_bid)
    ] == first_ids
    assert (
        repository.load_user_aggregate(identity.user_bid).wechat_open_id_for_app(
            "creator-app"
        )
        == "updated-open"
    )


def test_platform_binding_is_saved_even_with_the_same_subject_on_another_app(
    app: object, identity: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository.upsert_wechat_credentials(
        app,
        user_bid=identity.user_bid,
        open_id="same-subject",
        open_identifier="creator-app:same-subject",
        union_id=None,
    )
    db.session.commit()
    monkeypatch.setattr(
        user, "get_wechat_access_token", Mock(return_value={"openid": "same-subject"})
    )
    monkeypatch.setattr(user, "_domain_wechat_credentials", lambda _app: None)
    user.update_user_open_id(app, identity.user_bid, "authorization-code")
    assert {
        credential.identifier
        for credential in repository.list_credentials(user_bid=identity.user_bid)
    } == {"creator-app:same-subject", "same-subject"}


def test_wechat_configuration_errors_are_not_silently_replaced_by_platform_app(
    app: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(user, "resolve_checkout_creator_bid", lambda _app: "teacher")
    resolver = Mock(side_effect=RuntimeError("integration unavailable"))
    monkeypatch.setattr(user, "resolve_provider_credential_context", resolver)
    with pytest.raises(RuntimeError, match="integration unavailable"):
        user._domain_wechat_credentials(app)
    resolver.assert_called_once_with(
        app, creator_bid="teacher", provider="wechat_oauth"
    )


@pytest.mark.parametrize(
    ("app_id", "secret"), [("school-app", ""), ("", "school-secret")]
)
def test_incomplete_wechat_config_never_uses_platform_secrets(
    app: object,
    identity: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    app_id: str,
    secret: str,
) -> None:
    monkeypatch.setattr(user, "resolve_checkout_creator_bid", lambda _app: "school")
    monkeypatch.setattr(
        user,
        "resolve_provider_credential_context",
        Mock(
            return_value=SimpleNamespace(
                public_config={"app_id": app_id}, secret_config={"app_secret": secret}
            )
        ),
    )
    exchange = Mock()
    monkeypatch.setattr(user, "get_wechat_access_token", exchange)
    set_shifu_context("shared-course", "course-owner")
    try:
        with pytest.raises(RuntimeError, match="Incomplete WeChat OAuth integration"):
            user.update_user_open_id(app, identity.user_bid, "test-code")
        assert get_shifu_creator_bid() == "course-owner"
    finally:
        clear_shifu_context()
    exchange.assert_not_called()
    assert repository.list_credentials(user_bid=identity.user_bid) == []


@pytest.mark.parametrize("base", ["/api/storage/default", "https://cdn.example.com"])
def test_previous_avatar_cleanup_requires_same_owner_and_storage(base: str) -> None:
    namespace = "avatars/owner-a"
    leaf = "1" * 32
    key = f"{namespace}/{'2' * 32}"
    uploaded = StorageUploadResult("local", f"{base}/{key}", "", key)
    assert user._previous_avatar_key(f"{base}/{namespace}/{leaf}", uploaded) == (
        f"{namespace}/{leaf}"
    )
    for reference in (
        "",
        uploaded.url,
        f"{base}/{leaf}",  # Legacy uploads have no account namespace.
        f"{base}/avatars/owner-b/{leaf}",
        f"/api/storage/courses/{namespace}/{leaf}",
        f"https://other.example.com/{namespace}/{leaf}",
        f"{base}/{namespace}/external-image.png",
    ):
        assert user._previous_avatar_key(reference, uploaded) is None


def test_local_avatar_cleanup_removes_only_the_issued_default_object(
    app: object, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    uploaded = StorageUploadResult("local", "", "", "avatars/owner/issued")
    avatar = tmp_path / "avatar.png"
    avatar.write_bytes(b"image")
    resolver = Mock(return_value=avatar)
    monkeypatch.setattr(user, "get_local_storage_path", resolver)
    user._delete_avatar_object(app, uploaded, uploaded.object_key)
    assert not avatar.exists()
    resolver.assert_called_once_with("default", "avatars/owner/issued")
    user._delete_avatar_object(app, uploaded, uploaded.object_key)


def test_avatar_cleanup_errors_do_not_mask_the_original_upload_failure(
    app: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        user,
        "get_local_storage_path",
        Mock(side_effect=ValueError("storage unavailable")),
    )
    local = StorageUploadResult("local", "", "", "issued-key")
    user._delete_avatar_object(app, local, local.object_key)
    monkeypatch.setattr(
        user, "get_oss_config", Mock(side_effect=RuntimeError("storage unavailable"))
    )
    remote = StorageUploadResult("oss", "", "avatars", "issued-key")
    user._delete_avatar_object(app, remote, remote.object_key)


@pytest.mark.parametrize("configured_bucket", ["avatars", "other"])
@pytest.mark.parametrize("exists", [False, True])
def test_orphaned_oss_avatar_is_removed_when_the_object_exists(
    app: object, monkeypatch: pytest.MonkeyPatch, exists: bool, configured_bucket: str
) -> None:
    bucket = Mock()
    bucket.object_exists.return_value = exists
    monkeypatch.setattr(
        user,
        "get_oss_config",
        Mock(return_value=SimpleNamespace(bucket=configured_bucket)),
    )
    monkeypatch.setattr(user, "create_oss_bucket", Mock(return_value=bucket))
    uploaded = StorageUploadResult("oss", "", "avatars", "orphan")
    user._delete_avatar_object(app, uploaded, uploaded.object_key)
    if exists and configured_bucket == uploaded.bucket:
        bucket.delete_object.assert_called_once_with("orphan")
    else:
        bucket.delete_object.assert_not_called()
