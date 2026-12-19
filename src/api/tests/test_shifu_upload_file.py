"""Exercise signed-in course image writes and independent public reads."""

import hashlib
import os
import uuid
from collections.abc import Iterator
from contextlib import nullcontext
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import BinaryIO
from unittest.mock import Mock

import pytest
from flask import Flask
from flask.testing import FlaskClient
from flaskr.dao import db
from flaskr.dao.uow import unit_of_work
from flaskr.service.common import oss_utils
from flaskr.service.common.models import ERROR_CODE
from flaskr.service.config import config_overrides
from flaskr.service.resource.models import Resource
from flaskr.service.shifu.models import AiCourseAuth, DraftShifu, PublishedOutlineItem
from flaskr.service.shifu.utils import get_shifu_res_url
from flaskr.service.user.repository import create_user_entity
from flaskr.service.user.utils import generate_token
from PIL import Image
from sqlalchemy import event
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import ORMExecuteState, Session

DENIED = ERROR_CODE["server.shifu.noPermission"]


def png(color: str) -> bytes:
    stream = BytesIO()
    Image.new("RGB", (3, 3), color).save(stream, "PNG")
    return stream.getvalue()


@dataclass(frozen=True)
class Account:
    """A signed-in test account."""

    bid: str
    token: str


def sign_in(app: Flask, *, creator: bool = True) -> Account:
    bid = uuid.uuid4().hex
    with app.app_context(), unit_of_work():
        user = create_user_entity(
            user_bid=bid, identify=bid + "@test.local", nickname=bid, state=1
        )
        user.is_creator = creator
        return Account(bid, generate_token(app, bid))


@pytest.fixture
def owner(app: Flask, tmp_path: Path) -> Iterator[Account]:
    user = sign_in(app)
    with config_overrides(
        {"LOCAL_STORAGE_ROOT": str(tmp_path), "STORAGE_PROVIDER": "local"}
    ):
        yield user
    with app.app_context(), unit_of_work():
        Resource.query.filter_by(created_by=user.bid).delete()


def upload(
    client: FlaskClient,
    user: Account,
    key: str | None = None,
    *,
    query: bool = False,
    color: str = "red",
    name: str = "image.png",
) -> dict:
    fields = {} if key is None else {"resource_id": key}
    response = client.post(
        "/api/shifu/upfile",
        headers={"Token": user.token},
        query_string=fields if query else {},
        data={"file": (BytesIO(png(color)), name), **({} if query else fields)},
    )
    return response.get_json(force=True)


def snapshot(app: Flask, key: str) -> list[dict]:
    with app.app_context():
        return [
            dict(row)
            for row in db.session.execute(
                db.select(Resource.__table__)
                .where(Resource.resource_id == key)
                .order_by(Resource.id)
            ).mappings()
        ]


@pytest.mark.parametrize(("account", "query"), [("learner", False), ("editor", True)])
def test_another_account_cannot_replace(
    app: Flask, test_client: FlaskClient, owner: Account, account: str, query: bool
) -> None:
    url = upload(test_client, owner)["data"]
    key = url.split("/")[-1]
    before = snapshot(app, key)
    other = sign_in(app, creator=account != "learner")
    result = upload(test_client, other, key, query=query, color="blue")
    assert result["code"] == DENIED
    assert snapshot(app, key) == before
    assert test_client.get(url).data == png("red")


@pytest.mark.parametrize("existing", [False, True])
def test_unknown_id_cannot_create_a_claim(
    app: Flask, test_client: FlaskClient, owner: Account, tmp_path: Path, existing: bool
) -> None:
    key = uuid.uuid4().hex
    path = tmp_path / "courses" / key
    if existing:
        path.parent.mkdir()
        path.write_bytes(png("blue"))
    assert upload(test_client, owner, key)["code"] == DENIED
    assert snapshot(app, key) == []
    if existing:
        assert test_client.get(f"/api/storage/courses/{key}").data == png("blue")
    else:
        assert not path.exists()


def test_owner_corrects_shared_file_twice(
    app: Flask, test_client: FlaskClient, owner: Account, tmp_path: Path
) -> None:
    url = upload(test_client, owner)["data"]
    key = url.split("/")[-1]
    (original,) = snapshot(app, key)
    for color in ("blue", "green"):
        result = upload(
            test_client,
            owner,
            key,
            query=color == "green",
            color=color,
            name=f"{color}.png",
        )
        assert result["code"] == 0
        assert result["data"] == url
        assert test_client.get(url).data == png(color)
        (row,) = snapshot(app, key)
        assert row["id"] == original["id"]
        assert row["created_by"] == row["updated_by"] == owner.bid
        assert row["created_at"] == original["created_at"]
        assert row["name"] == f"{color}.png"
        assert not list((tmp_path / ".course-image-recovery").glob("*"))


@pytest.mark.parametrize(
    "change",
    [
        {"is_deleted": 1},
        {"status": 1},
        {"type": 2},
        {"image_origin": None, "image_sha256": None},
        {"oss_bucket": "other"},
        {"oss_name": "other"},
        {"url": "/other"},
        {"image_write_token": "busy"},
        {"updated_by": "other"},
        {"image_sha256": None},
        "duplicate",
        "alias",
        "different-file",
        "missing-file",
        "symlink",
    ],
)
def test_uncertain_records_never_write(
    app: Flask,
    test_client: FlaskClient,
    owner: Account,
    tmp_path: Path,
    change: dict | str,
) -> None:
    url = upload(test_client, owner)["data"]
    key = url.split("/")[-1]
    path = tmp_path / "courses" / key
    with app.app_context(), unit_of_work():
        if isinstance(change, dict):
            Resource.query.filter_by(resource_id=key).update(change)
        elif change in ("duplicate", "alias"):
            (row,) = snapshot(app, key)
            del row["id"]
            if change == "alias":
                row["resource_id"] = uuid.uuid4().hex
            db.session.add(Resource(**row))
        elif change == "different-file":
            path.write_bytes(png("green"))
        elif change == "missing-file":
            path.unlink()
        else:
            path.rename(tmp_path / "other")
            path.symlink_to(tmp_path / "other")
    before = snapshot(app, key)
    public = test_client.get(url)
    assert upload(test_client, owner, key, color="blue")["code"] == DENIED
    assert snapshot(app, key) == before
    assert test_client.get(url).data == public.data
    assert path.exists() == (change != "missing-file")


def test_conflicting_inputs_and_changed_root_are_rejected(
    app: Flask, test_client: FlaskClient, owner: Account, tmp_path: Path
) -> None:
    url = upload(test_client, owner)["data"]
    key = url.split("/")[-1]
    before = snapshot(app, key)
    response = test_client.post(
        "/api/shifu/upfile?resource_id=",
        headers={"Token": owner.token},
        data={"file": (BytesIO(png("blue")), "a.png"), "resource_id": key},
    )
    assert response.get_json(force=True)["code"] == DENIED
    assert len(list((tmp_path / "courses").iterdir())) == 1
    other = tmp_path / "elsewhere" / "courses" / key
    other.parent.mkdir(parents=True)
    other.write_bytes(png("red"))
    with config_overrides({"LOCAL_STORAGE_ROOT": str(other.parent.parent)}):
        assert upload(test_client, owner, key, color="blue")["code"] == DENIED
    assert other.read_bytes() == png("red")
    assert snapshot(app, key) == before
    assert test_client.get(url).data == png("red")


def test_authorized_change_reaches_draft_copy_and_published_lesson(
    app: Flask, test_client: FlaskClient, owner: Account
) -> None:
    url = upload(test_client, owner)["data"]
    key = url.split("/")[-1]
    recipient = sign_in(app)
    bid, copy_bid = uuid.uuid4().hex, uuid.uuid4().hex
    content = f"![diagram]({url})"
    with app.app_context(), unit_of_work():
        db.session.add_all(
            [
                DraftShifu(
                    shifu_bid=bid, created_user_bid=recipient.bid, avatar_res_bid=key
                ),
                DraftShifu(
                    shifu_bid=copy_bid,
                    created_user_bid=recipient.bid,
                    avatar_res_bid=key,
                ),
                PublishedOutlineItem(shifu_bid=bid, content=content),
                AiCourseAuth(course_id=bid, user_id=recipient.bid, auth_type="[1,2,4]"),
            ]
        )

    def check_views(color: str) -> None:
        with app.app_context():
            covers = DraftShifu.query.filter(
                DraftShifu.shifu_bid.in_([bid, copy_bid])
            ).all()
            assert len(covers) == 2
            for course in covers:
                assert course.created_user_bid == recipient.bid
                assert course.avatar_res_bid == key
                assert get_shifu_res_url(course.avatar_res_bid) == url
            assert (
                PublishedOutlineItem.query.filter_by(shifu_bid=bid).one().content
                == content
            )
        assert test_client.get(url).data == png(color)

    assert upload(test_client, recipient, key, color="blue")["code"] == DENIED
    check_views("red")
    separate = upload(test_client, recipient, "", color="green")["data"]
    assert separate != url
    assert test_client.get(separate).data == png("green")
    check_views("red")
    assert upload(test_client, owner, key, color="blue")["data"] == url
    check_views("blue")
    assert test_client.get(separate).data == png("green")


def test_url_import_always_creates_a_fresh_image(
    test_client: FlaskClient, owner: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote = "https://images.example/diagram.png"

    def fetch(*_args: object, **_kwargs: object) -> object:
        return nullcontext(
            SimpleNamespace(
                status=200,
                headers={"Content-Type": "image/png"},
                content=png("red"),
                url=remote,
            )
        )

    monkeypatch.setattr("flaskr.service.shifu.funcs.SafeOutboundClient.request", fetch)
    urls = [
        test_client.post(
            "/api/shifu/url-upfile",
            headers={"Token": owner.token},
            json={"url": remote},
        ).get_json(force=True)["data"]
        for _ in range(2)
    ]
    assert urls[0] != urls[1]
    assert (
        upload(test_client, owner, urls[0].split("/")[-1], color="blue")["data"]
        == urls[0]
    )
    assert test_client.get(urls[0]).data == png("blue")
    assert test_client.get(urls[1]).data == png("red")


class Bucket:
    """Keep OSS requests and bytes isolated from live credentials and services."""

    def __init__(self) -> None:
        """Start with an empty bucket and no CDN requests."""
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.etags: dict[str, str] = {}
        self.private: set[str] = set()
        self.puts: list[str] = []
        self.pending: list[object] = []
        self.generation = 0
        self.warm = Mock()
        self.stage_outage = False
        self.lose_reply = False
        self.defer_put = False
        self.defer_copy = False
        self.lose_copy_reply = False

    def object_exists(self, key: str) -> bool:
        return key in self.objects

    def get_object(self, key: str) -> SimpleNamespace:
        data, content_type = self.objects[key]
        return SimpleNamespace(
            read=BytesIO(data).read, headers={"Content-Type": content_type}
        )

    def _store(self, key: str, data: tuple[bytes, str]) -> str:
        self.generation += 1
        etag = f"{self.generation:032x}"
        self.puts.append(key)
        self.objects[key] = data
        self.etags[key] = etag
        return etag

    def put_object(self, key: str, stream: BinaryIO, headers: dict) -> SimpleNamespace:
        data = stream.read(), headers["Content-Type"]
        # Keep staging fault injection independent of the private backup PUT.
        if headers.get("x-oss-object-acl") == "private":
            self._store(key, data)
            self.private.add(key)
            return SimpleNamespace(versionid=None)
        if self.stage_outage:
            raise TimeoutError

        def apply() -> str:
            return self._store(key, data)

        # A lost reply can mean the PUT is already stored, or that it is still
        # in flight and may land after the caller has restored the original.
        if self.defer_put:
            self.defer_put = False
            self.pending.append(apply)
            raise TimeoutError
        etag = apply()
        if self.lose_reply:
            self.lose_reply = False
            raise TimeoutError
        return SimpleNamespace(etag=etag)

    def delete_object(self, key: str) -> None:
        self.private.discard(key)
        self.objects.pop(key, None)
        self.etags.pop(key, None)

    def copy_object(
        self,
        source_bucket: str,
        source_key: str,
        target_key: str,
        headers: dict | None = None,
    ) -> None:
        del source_bucket
        headers = headers or {}

        def apply() -> None:
            etag = self.etags.get(source_key)
            if etag is None:
                raise FileNotFoundError(source_key)
            match = headers.get("x-oss-copy-source-if-match")
            if match is not None and match != etag:
                message = "precondition failed"
                raise OSError(message)
            self._store(target_key, self.objects[source_key])

        if self.defer_copy:
            self.defer_copy = False
            self.pending.append(apply)
            raise TimeoutError
        apply()
        if self.lose_copy_reply:
            self.lose_copy_reply = False
            raise TimeoutError

    def release_pending(self) -> None:
        """Apply writes whose replies were lost and which the server still accepts."""
        pending, self.pending = self.pending, []
        for apply in pending:
            try:
                apply()
            except (FileNotFoundError, OSError):
                continue


@pytest.fixture
def oss(monkeypatch: pytest.MonkeyPatch) -> Iterator[Bucket]:
    bucket = Bucket()
    monkeypatch.setattr(oss_utils, "create_oss_bucket", lambda _config: bucket)
    monkeypatch.setattr(oss_utils, "warm_up_cdn", bucket.warm)
    with config_overrides(
        {
            "STORAGE_PROVIDER": "oss",
            "ALIBABA_CLOUD_OSS_COURSES_BUCKET": "shared",
            "ALIBABA_CLOUD_OSS_BUCKET": "shared",
            "ALIBABA_CLOUD_OSS_COURSES_ENDPOINT": "oss.example",
            "ALIBABA_CLOUD_OSS_COURSES_URL": "https://cdn.example",
            "ALIBABA_CLOUD_OSS_COURSES_ACCESS_KEY_ID": "test",
            "ALIBABA_CLOUD_OSS_COURSES_ACCESS_KEY_SECRET": "test",
        }
    ):
        yield bucket


def test_oss_denials_do_not_write_or_refresh(
    app: Flask, test_client: FlaskClient, owner: Account, oss: Bucket
) -> None:
    url = upload(test_client, owner)["data"]
    key = url.split("/")[-1]
    before = snapshot(app, key)
    assert upload(test_client, sign_in(app), key)["code"] == DENIED
    for bad in (
        " ",
        "learner-images/a.png",
        "creator-branding/b.png",
        uuid.uuid4().hex,
    ):
        assert upload(test_client, owner, bad)["code"] == DENIED
    for changes in (
        {"STORAGE_PROVIDER": "local"},
        {"ALIBABA_CLOUD_OSS_COURSES_ENDPOINT": "different.example"},
        {"ALIBABA_CLOUD_OSS_COURSES_BUCKET": "new"},
        {"ALIBABA_CLOUD_OSS_COURSES_URL": "https://new.example"},
        {"ALIBABA_CLOUD_OSS_COURSES_ACCESS_KEY_ID": ""},
    ):
        with config_overrides(changes):
            assert upload(test_client, owner, key, color="green")["code"] == DENIED
    assert snapshot(app, key) == before
    assert oss.objects == {key: (png("red"), "image/png")}
    assert oss.puts == [key]
    oss.warm.assert_called_once()

    for color in ("green", "blue"):
        assert upload(test_client, owner, key, color=color)["data"] == url
        assert oss.objects == {key: (png(color), "image/png")}
    assert oss.warm.call_count == 3
    with app.app_context(), unit_of_work():
        Resource.query.filter_by(resource_id=key).update(
            {"image_origin": None, "image_sha256": None}
        )
    # Moving avatars out of a shared bucket cannot prove a legacy row's origin.
    published = dict(oss.objects)
    with config_overrides({"ALIBABA_CLOUD_OSS_BUCKET": "avatars"}):
        assert upload(test_client, owner, key)["code"] == DENIED
    assert oss.objects == published == {key: (png("blue"), "image/png")}
    assert oss.warm.call_count == 3


def fail_metadata_commit(session: Session) -> None:
    if any(
        isinstance(row, Resource) and row.name == "new.png" for row in session.dirty
    ):
        message = "metadata commit failed"
        raise RuntimeError(message)


@pytest.mark.parametrize(
    "failure",
    [
        "local-write",
        "local-commit",
        "oss-write",
        "oss-backup-outage",
        "oss-stage-outage",
        "oss-copy",
        "oss-commit",
    ],
)
def test_failed_replacement_restores_bytes_and_metadata(
    app: Flask,
    test_client: FlaskClient,
    owner: Account,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    failure: str,
) -> None:
    bucket = request.getfixturevalue("oss") if failure.startswith("oss") else None
    url = upload(test_client, owner)["data"]
    key = url.split("/")[-1]
    before = snapshot(app, key)

    with monkeypatch.context() as patch:
        if failure == "local-write":
            patch.setattr(Path, "replace", Mock(side_effect=OSError("disk full")))
        if failure == "oss-write":
            bucket.lose_reply = True
        if failure == "oss-backup-outage":
            patch.setattr(bucket, "put_object", Mock(side_effect=TimeoutError))
        if failure == "oss-stage-outage":
            patch.setattr(bucket, "stage_outage", True)
        if failure == "oss-copy":
            bucket.lose_copy_reply = True
        if failure.endswith("commit"):
            event.listen(Session, "before_commit", fail_metadata_commit)
        try:
            result = upload(test_client, owner, key, color="blue", name="new.png")
        finally:
            if failure.endswith("commit"):
                event.remove(Session, "before_commit", fail_metadata_commit)
    assert result["code"] != 0
    assert snapshot(app, key) == before
    if bucket:
        assert bucket.objects == {key: (png("red"), "image/png")}
        bucket.warm.assert_called_once()
    else:
        assert test_client.get(url).data == png("red")
        assert list((tmp_path / "courses").iterdir()) == [tmp_path / "courses" / key]
        assert not list((tmp_path / ".course-image-recovery").glob("*"))
    assert upload(test_client, owner, key, color="green")["data"] == url


@pytest.mark.parametrize("provider", ["local", "oss"])
def test_failed_restore_keeps_private_original_and_blocks_retry(
    app: Flask,
    test_client: FlaskClient,
    owner: Account,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    provider: str,
) -> None:
    bucket = request.getfixturevalue("oss") if provider == "oss" else None
    url = upload(test_client, owner)["data"]
    key = url.split("/")[-1]
    original = png("red")

    error = Mock()
    monkeypatch.setattr(app.logger, "error", error)
    if bucket:
        copy = bucket.copy_object

        def fail_copy(src: str, staged: str, dest: str, headers: dict) -> None:
            if bucket.objects[staged][0] == original:
                message = "restore copy failed"
                raise OSError(message)
            copy(src, staged, dest, headers)

        monkeypatch.setattr(bucket, "copy_object", fail_copy)
    else:
        rename = Path.replace

        def fail_rename(staged: Path, dest: Path) -> Path:
            if staged.read_bytes() == original:
                message = "restore rename failed"
                raise OSError(message)
            return rename(staged, dest)

        monkeypatch.setattr(Path, "replace", fail_rename)

    event.listen(Session, "before_commit", fail_metadata_commit)
    try:
        result = upload(test_client, owner, key, color="blue", name="new.png")
    finally:
        event.remove(Session, "before_commit", fail_metadata_commit)
    assert result["code"] != 0
    (row,) = snapshot(app, key)
    token = row["image_write_token"]
    assert token
    assert token not in str(result)
    assert any(call.args[1:] == (provider, key) for call in error.call_args_list)
    assert row["image_sha256"] == hashlib.sha256(original).hexdigest()
    assert upload(test_client, owner, key, color="green")["code"] == DENIED
    backup = f".course-image-recovery/{key}.{token}"
    if bucket:
        assert bucket.objects[key][0] == png("blue")
        assert backup in bucket.private
        assert bucket.objects[backup] == (original, "image/png")
    else:
        assert test_client.get(url).data == png("blue")
        assert (tmp_path / backup).read_bytes() == original
        assert (tmp_path / backup).stat().st_mode & 0o077 == 0
        assert test_client.get(f"/api/storage/{backup}").status_code == 400


def test_unavailable_private_directory_aborts_before_overwrite(
    app: Flask, test_client: FlaskClient, owner: Account, tmp_path: Path
) -> None:
    url = upload(test_client, owner)["data"]
    key = url.split("/")[-1]
    before = snapshot(app, key)
    directory = tmp_path / ".course-image-recovery"
    directory.symlink_to(tmp_path / "courses", target_is_directory=True)
    assert upload(test_client, owner, key, color="blue")["code"] != 0
    assert test_client.get(url).data == png("red")
    assert snapshot(app, key) == before
    directory.unlink()
    assert upload(test_client, owner, key, color="green")["data"] == url


@pytest.mark.parametrize("late", [False, True])
def test_unconfirmed_backup_is_traceable_after_retry(
    app: Flask,
    test_client: FlaskClient,
    owner: Account,
    oss: Bucket,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    late: bool,
) -> None:
    url = upload(test_client, owner)["data"]
    key = url.split("/")[-1]
    before = snapshot(app, key)
    put = oss.put_object
    attempts = []

    def lose_reply(name: str, stream: BinaryIO, headers: dict) -> None:
        attempts.append(name)
        saved = BytesIO(stream.read())
        if late:
            oss.pending.append(lambda: put(name, saved, headers))
        else:
            put(name, saved, headers)
        raise TimeoutError

    with monkeypatch.context() as patch:
        patch.setattr(oss, "put_object", lose_reply)
        result = upload(test_client, owner, key, color="blue")
    assert result["code"] != 0
    assert snapshot(app, key) == before
    assert oss.objects[key][0] == png("red")
    (backup,) = attempts
    assert backup not in str(result)
    assert any(
        backup in record.getMessage() and "unconfirmed" in record.getMessage()
        for record in caplog.records
    )
    assert upload(test_client, owner, key, color="green")["data"] == url
    oss.release_pending()
    assert oss.private == {backup}
    assert oss.objects[backup][0] == png("red")
    assert oss.objects[key][0] == png("green")


def test_oss_backup_cleanup_failure_does_not_undo_commit(
    app: Flask,
    test_client: FlaskClient,
    owner: Account,
    oss: Bucket,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = upload(test_client, owner)["data"]
    key = url.split("/")[-1]
    delete = oss.delete_object
    warning = Mock()
    monkeypatch.setattr(app.logger, "warning", warning)

    def fail_cleanup(name: str) -> None:
        if name in oss.private:
            raise TimeoutError
        delete(name)

    monkeypatch.setattr(oss, "delete_object", fail_cleanup)
    assert upload(test_client, owner, key, color="blue")["data"] == url
    assert oss.objects[key][0] == png("blue")
    (backup,) = oss.private
    assert oss.objects[backup][0] == png("red")
    assert any(call.args[1:] == ("oss", key) for call in warning.call_args_list)
    (row,) = snapshot(app, key)
    assert row["image_write_token"] is None
    assert row["image_sha256"] == hashlib.sha256(png("blue")).hexdigest()


@pytest.mark.parametrize("source_read", [False, True])
def test_unresolved_oss_copy_keeps_original_even_if_restore_returned(
    app: Flask,
    test_client: FlaskClient,
    owner: Account,
    oss: Bucket,
    monkeypatch: pytest.MonkeyPatch,
    source_read: bool,
) -> None:
    url = upload(test_client, owner)["data"]
    key = url.split("/")[-1]
    if source_read:
        copy = oss.copy_object

        def publish_late(src: str, staged: str, dest: str, headers: dict) -> None:
            # The provider has already read the source when the client times out.
            assert src == "shared"
            assert headers["x-oss-copy-source-if-match"] == oss.etags[staged]
            accepted = oss.objects[staged]
            oss.pending.append(lambda: oss._store(dest, accepted))
            monkeypatch.setattr(oss, "copy_object", copy)
            raise TimeoutError

        monkeypatch.setattr(oss, "copy_object", publish_late)
    else:
        oss.defer_copy = True
        delete = oss.delete_object

        def fail_first_delete(_name: str) -> None:
            monkeypatch.setattr(oss, "delete_object", delete)
            raise TimeoutError

        monkeypatch.setattr(oss, "delete_object", fail_first_delete)
    assert upload(test_client, owner, key, color="blue")["code"] != 0
    assert oss.objects[key][0] == png("red")
    assert upload(test_client, owner, key, color="green")["code"] == DENIED
    oss.release_pending()
    assert oss.objects[key][0] == png("blue")
    (row,) = snapshot(app, key)
    token = row["image_write_token"]
    assert token
    assert oss.objects[f".course-image-recovery/{key}.{token}"][0] == png("red")
    assert upload(test_client, owner, key, color="green")["code"] == DENIED


@pytest.mark.parametrize("outcome", ["committed", "rolled-back", "other-writer"])
def test_lost_claim_reply_releases_only_own_claim_before_writing(
    app: Flask,
    test_client: FlaskClient,
    owner: Account,
    oss: Bucket,
    monkeypatch: pytest.MonkeyPatch,
    outcome: str,
) -> None:
    url = upload(test_client, owner)["data"]
    key = url.split("/")[-1]
    other = uuid.uuid4().hex
    commit = Session.commit
    interrupted = False

    def lose_claim_reply(session: Session) -> None:
        nonlocal interrupted
        if interrupted or not session.scalar(
            db.select(Resource.image_write_token).where(Resource.resource_id == key)
        ):
            commit(session)
            return
        interrupted = True
        if outcome == "committed":
            commit(session)
        elif outcome == "other-writer":
            session.rollback()
            with db.engine.begin() as connection:
                connection.execute(
                    db.update(Resource)
                    .where(Resource.resource_id == key)
                    .values(image_write_token=other)
                )
        raise TimeoutError

    with monkeypatch.context() as patch:
        patch.setattr(Session, "commit", lose_claim_reply)
        result = upload(test_client, owner, key, color="blue")
    assert interrupted
    assert result["code"] != 0
    assert oss.puts == [key]
    assert oss.objects[key][0] == png("red")
    (row,) = snapshot(app, key)
    if outcome == "other-writer":
        assert row["image_write_token"] == other
    else:
        assert row["image_write_token"] is None
        assert upload(test_client, owner, key, color="green")["data"] == url


@pytest.mark.parametrize("provider", ["local", "oss"])
def test_lost_commit_reply_checks_current_claim_before_restoring(
    app: Flask,
    test_client: FlaskClient,
    owner: Account,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    provider: str,
    request: pytest.FixtureRequest,
) -> None:
    bucket = request.getfixturevalue("oss") if provider == "oss" else None
    url = upload(test_client, owner)["data"]
    key = url.split("/")[-1]
    if bucket:
        bucket.warm.reset_mock()
    commit = Session.commit
    reply_lost = False
    recovery_reads = []

    def lose_finalization_reply(session: Session) -> None:
        nonlocal reply_lost
        finalizing = any(
            isinstance(row, Resource) and row.name == "new.png" for row in session.dirty
        )
        commit(session)
        if finalizing:
            reply_lost = True
            raise TimeoutError

    def record_recovery_read(state: ORMExecuteState) -> None:
        # SQLite ignores row locks. Inspect the actual recovery query for MySQL.
        if reply_lost and state.is_select and state.bind_mapper is Resource.__mapper__:
            recovery_reads.append(str(state.statement.compile(dialect=mysql.dialect())))

    with monkeypatch.context() as patch:
        patch.setattr(Session, "commit", lose_finalization_reply)
        event.listen(Session, "do_orm_execute", record_recovery_read)
        try:
            result = upload(test_client, owner, key, color="blue", name="new.png")
        finally:
            event.remove(Session, "do_orm_execute", record_recovery_read)

    assert reply_lost
    assert result["code"] != 0
    assert recovery_reads
    assert "LOCK IN SHARE MODE" in recovery_reads[0]
    (row,) = snapshot(app, key)
    assert row["image_write_token"] is None
    assert row["image_sha256"] == hashlib.sha256(png("blue")).hexdigest()
    assert row["name"] == "new.png"
    if bucket:
        assert bucket.objects == {key: (png("blue"), "image/png")}
        bucket.warm.assert_called_once()
        assert bucket.warm.call_args.args[1] == url
    else:
        assert test_client.get(url).data == png("blue")
        assert not list((tmp_path / ".course-image-recovery").glob("*"))
    assert upload(test_client, owner, key, color="green")["data"] == url


@pytest.mark.parametrize(
    "ordering", ["completed", "put-after-restore", "copy-after-restore"]
)
def test_lost_oss_reply_cannot_replace_the_restored_original(
    app: Flask,
    test_client: FlaskClient,
    owner: Account,
    oss: Bucket,
    ordering: str,
) -> None:
    url = upload(test_client, owner)["data"]
    key = url.split("/")[-1]
    before = snapshot(app, key)
    if ordering == "put-after-restore":
        oss.defer_put = True
    elif ordering == "copy-after-restore":
        oss.defer_copy = True
    else:
        oss.lose_reply = True

    result = upload(test_client, owner, key, color="blue", name="new.png")
    oss.release_pending()

    assert result["code"] != 0
    assert oss.objects[key] == (png("red"), "image/png")
    if ordering == "copy-after-restore":
        # The caller cannot know whether the provider already read the source.
        assert snapshot(app, key)[0]["image_write_token"]
        assert upload(test_client, owner, key, color="green")["code"] == DENIED
        return
    assert snapshot(app, key) == before
    assert upload(test_client, owner, key, color="green")["data"] == url
    assert oss.objects[key][0] == png("green")


def test_local_cleanup_after_rename_matches_the_published_bytes(
    app: Flask,
    test_client: FlaskClient,
    owner: Account,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = upload(test_client, owner)["data"]
    key = url.split("/")[-1]
    real_rmdir = os.rmdir

    def fail_staging_cleanup(path: object, *args: object, **kwargs: object) -> None:
        if Path(os.fsdecode(path)).name.startswith("tmp"):
            message = "staging cleanup failed"
            raise OSError(message)
        real_rmdir(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "rmdir", fail_staging_cleanup)
        result = upload(test_client, owner, key, color="blue", name="new.png")

    served = test_client.get(url).data
    (row,) = snapshot(app, key)
    assert served == png("blue")
    assert row["image_sha256"] == hashlib.sha256(served).hexdigest()
    assert row["image_write_token"] is None
    assert result["code"] == 0
    assert upload(test_client, owner, key, color="green")["data"] == url
    assert test_client.get(url).data == png("green")


def test_no_other_account_can_inherit_the_record(
    app: Flask, test_client: FlaskClient, owner: Account
) -> None:
    url = upload(test_client, owner)["data"]
    key = url.split("/")[-1]
    other = sign_in(app)
    with app.app_context(), unit_of_work():
        Resource.query.filter_by(resource_id=key).update(
            {"created_by": other.bid, "updated_by": other.bid}
        )
    assert upload(test_client, other, key, color="blue")["code"] == DENIED
    assert test_client.get(url).data == png("red")


@pytest.mark.parametrize("provider", ["local", "oss"])
def test_competing_overwrite_cannot_change_a_claimed_snapshot(
    app: Flask,
    test_client: FlaskClient,
    owner: Account,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    provider: str,
) -> None:
    bucket = request.getfixturevalue("oss") if provider == "oss" else None
    url = upload(test_client, owner)["data"]
    key = url.split("/")[-1]
    from flaskr.service.common.storage import CourseImageTarget

    snapshot_image = CourseImageTarget.snapshot
    competing = []

    def overlap(target: CourseImageTarget, stream: BinaryIO) -> str:
        mime = snapshot_image(target, stream)
        monkeypatch.setattr(CourseImageTarget, "snapshot", snapshot_image)
        # Identical bytes with a different extension change only the OSS type.
        color = "red" if bucket else "green"
        competing.append(
            upload(app.test_client(), owner, key, color=color, name="other.gif")
        )
        return mime

    monkeypatch.setattr(CourseImageTarget, "snapshot", overlap)
    event.listen(Session, "before_commit", fail_metadata_commit)
    try:
        result = upload(test_client, owner, key, color="blue", name="new.png")
    finally:
        event.remove(Session, "before_commit", fail_metadata_commit)
    assert result["code"] != 0
    assert [entry["code"] for entry in competing] == [DENIED]
    (row,) = snapshot(app, key)
    assert row["name"] == "image.png"
    assert row["image_write_token"] is None
    if bucket:
        assert bucket.objects == {key: (png("red"), "image/png")}
    else:
        assert test_client.get(url).data == png("red")


@pytest.mark.parametrize("provider", ["local", "oss"])
def test_fresh_upload_never_reuses_an_existing_object(
    app: Flask,
    test_client: FlaskClient,
    owner: Account,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
) -> None:
    bucket = request.getfixturevalue("oss") if provider == "oss" else None
    url = upload(test_client, owner)["data"]
    key = url.split("/")[-1]
    before = snapshot(app, key)
    monkeypatch.setattr(
        "flaskr.service.shifu.funcs.uuid", SimpleNamespace(uuid4=lambda: uuid.UUID(key))
    )
    assert upload(test_client, owner, color="blue")["code"] != 0
    assert snapshot(app, key) == before
    if bucket:
        assert bucket.puts == [key]
        assert bucket.objects[key][0] == png("red")
    else:
        assert test_client.get(url).data == png("red")
