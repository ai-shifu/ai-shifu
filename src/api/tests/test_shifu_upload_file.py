"""Check ownership and storage location when replacing a historical course image."""

from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from flaskr.dao import db
from flaskr.dao.uow import unit_of_work
from flaskr.service.common import storage
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.service.resource.models import Resource
from flaskr.service.shifu import funcs
from werkzeug.datastructures import FileStorage


def _legacy_row(owner: str, key: str) -> Resource:
    return Resource(
        resource_id=key,
        name="old.png",
        type=0,
        oss_bucket="",
        oss_name=key,
        url=storage.build_local_storage_url("courses", key),
        status=0,
        is_deleted=0,
        created_by=owner,
        updated_by=owner,
    )


def _replace(app: object, owner: str, key: str) -> str:
    file = FileStorage(stream=BytesIO(b"updated course image"), filename="new.png")
    return funcs.upload_file(app, owner, key, file)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("is_deleted", 1),
        ("created_by", ""),
        ("oss_name", "learner-images/another-image.png"),
        ("url", "/api/storage/default/other-object"),
        ("oss_bucket", "previous-provider"),
    ],
)
def test_unverifiable_legacy_resource_is_left_intact(
    app: object, monkeypatch: pytest.MonkeyPatch, field: str, value: str | int
) -> None:
    owner, key = uuid4().hex, uuid4().hex
    with app.app_context(), unit_of_work():
        row = _legacy_row(owner, key)
        setattr(row, field, value)
        db.session.add(row)
    monkeypatch.setattr(storage, "_resolve_provider", lambda _profile: "local")
    backend = Mock()
    monkeypatch.setattr(storage, "_upload_to_local", backend)

    with pytest.raises(AppError) as error:
        _replace(app, owner, key)
    assert error.value.code == ERROR_CODE["server.shifu.noPermission"]
    backend.assert_not_called()


@pytest.mark.parametrize(
    "same_id", [True, False], ids=["duplicate-id", "duplicate-key"]
)
def test_multiple_records_cannot_authorize_a_replacement(
    app: object, monkeypatch: pytest.MonkeyPatch, same_id: bool
) -> None:
    owner, key = uuid4().hex, uuid4().hex
    with app.app_context(), unit_of_work():
        duplicate = _legacy_row(uuid4().hex, key)
        if not same_id:
            duplicate.resource_id = uuid4().hex
        db.session.add_all([_legacy_row(owner, key), duplicate])
    storage_write = Mock()
    monkeypatch.setattr(funcs, "upload_to_storage", storage_write)

    with pytest.raises(AppError) as error:
        _replace(app, owner, key)
    assert error.value.code == ERROR_CODE["server.shifu.noPermission"]
    storage_write.assert_not_called()


def test_legacy_local_alias_cannot_authorize_a_replacement(
    app: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, key = uuid4().hex, uuid4().hex
    with app.app_context(), unit_of_work():
        alias = _legacy_row(uuid4().hex, uuid4().hex)
        alias.oss_name = f"./{key}"
        alias.url = storage.build_local_storage_url("courses", alias.oss_name)
        db.session.add_all([_legacy_row(owner, key), alias])
    monkeypatch.setattr(storage, "_resolve_provider", lambda _profile: "local")
    backend = Mock()
    monkeypatch.setattr(storage, "_upload_to_local", backend)

    with pytest.raises(AppError) as error:
        _replace(app, owner, key)
    assert error.value.code == ERROR_CODE["server.shifu.noPermission"]
    backend.assert_not_called()


def test_only_the_owner_can_replace_an_unambiguous_local_legacy_image(
    app: object, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owner, key = uuid4().hex, uuid4().hex
    with app.app_context(), unit_of_work():
        row = _legacy_row(owner, key)
        url = row.url
        db.session.add(row)
    monkeypatch.setattr(storage, "_resolve_provider", lambda _profile: "local")
    monkeypatch.setattr(storage, "get_local_storage_root", lambda: tmp_path)
    path = tmp_path / "courses" / key
    path.parent.mkdir()
    path.write_bytes(b"original course image")

    with pytest.raises(AppError) as denied:
        _replace(app, uuid4().hex, key)
    assert denied.value.code == ERROR_CODE["server.shifu.noPermission"]
    assert path.read_bytes() == b"original course image"
    with app.app_context():
        stored = Resource.query.filter_by(resource_id=key).one()
        assert (stored.name, stored.updated_by) == ("old.png", owner)

    assert _replace(app, owner, key) == url
    assert path.read_bytes() == b"updated course image"


@pytest.mark.parametrize(
    ("namespaced", "old_bucket", "default_bucket", "allowed"),
    [
        (True, "current", "current", True),
        (False, "current", "current", False),
        (False, "current", "different", True),
        (True, "retired", "different", False),
    ],
    ids=["owned-course-namespace", "shared-flat-key", "dedicated-flat-key", "moved"],
)
def test_oss_course_replacement_requires_the_owned_key_and_bucket(
    app: object,
    monkeypatch: pytest.MonkeyPatch,
    namespaced: bool,
    old_bucket: str,
    default_bucket: str,
    allowed: bool,
) -> None:
    owner, key = uuid4().hex, uuid4().hex
    object_key = f"course-resources/{key}" if namespaced else key
    config = SimpleNamespace(bucket="current", base_url="https://storage.example")
    url = f"{config.base_url}/{object_key}"
    with app.app_context(), unit_of_work():
        row = _legacy_row(owner, key)
        row.oss_bucket = old_bucket
        row.oss_name = object_key
        row.url = url
        db.session.add(row)
    monkeypatch.setattr(funcs, "get_config", lambda _key: default_bucket)
    monkeypatch.setattr(storage, "_resolve_provider", lambda _profile: "oss")
    monkeypatch.setattr(storage, "get_oss_config", lambda _profile: config)
    backend = Mock(return_value=(url, config.bucket))
    monkeypatch.setattr(storage, "upload_to_oss", backend)

    if allowed:
        assert _replace(app, owner, key) == url
        assert backend.call_args.kwargs["config"] is config
        assert backend.call_args.kwargs["file_id"] == object_key
    else:
        with pytest.raises(AppError) as error:
            _replace(app, owner, key)
        assert error.value.code == ERROR_CODE["server.shifu.noPermission"]
        backend.assert_not_called()
