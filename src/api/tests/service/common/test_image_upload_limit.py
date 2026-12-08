"""Cover image request caps and the shared upload attempt budget."""

from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from flask import Flask
from flask.testing import FlaskClient
from flaskr import dao
from flaskr.common.cache_provider import InMemoryCacheProvider, cache
from flaskr.service.common import image_upload_limit
from flaskr.service.common.image_upload_limit import (
    IMAGE_MULTIPART_OVERHEAD,
    IMAGE_UPLOAD_MAX_BYTES,
)
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.service.shifu import funcs
from flaskr.service.shifu import route as shifu_routes
from flaskr.service.shifu.mcp import catalog
from sqlalchemy import event
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

COURSE = "/api/shifu/upfile"
COURSE_URL = "/api/shifu/url-upfile"
AVATAR = "/api/user/upload_avatar"
HEADERS = {"Token": "upload-test-token"}
LIMIT_CODE = ERROR_CODE["server.common.unknownError"]


def test_redis_free_workers_share_hourly_upload_budget(
    app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    account = uuid4().hex
    clock = SimpleNamespace(value=3600)
    monkeypatch.setattr(dao, "get_redis_client", lambda: None)
    monkeypatch.setattr(image_upload_limit, "get_redis_client", lambda: None)
    monkeypatch.setattr(
        image_upload_limit, "time", SimpleNamespace(time=lambda: clock.value)
    )
    monkeypatch.setattr(image_upload_limit, "UPLOADS_PER_HOUR", 1)

    first_worker_cache = InMemoryCacheProvider()
    second_worker_cache = InMemoryCacheProvider()
    monkeypatch.setattr(cache, "_fallback", first_worker_cache)
    with app.test_request_context():
        image_upload_limit.reserve_image_upload(app, account, purpose="course")

    monkeypatch.setattr(cache, "_fallback", second_worker_cache)
    with app.test_request_context():
        with pytest.raises(AppError, match="Image upload limit reached"):
            image_upload_limit.reserve_image_upload(app, account, purpose="course")

        clock.value += image_upload_limit.SECONDS_PER_HOUR
        image_upload_limit.reserve_image_upload(app, account, purpose="course")


def test_redis_free_counter_rolls_back_a_failed_reservation(
    app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    account = uuid4().hex
    monkeypatch.setattr(image_upload_limit, "get_redis_client", lambda: None)
    monkeypatch.setattr(image_upload_limit, "time", SimpleNamespace(time=lambda: 3600))
    monkeypatch.setattr(image_upload_limit, "UPLOADS_PER_HOUR", 1)

    def fail_counter_read(
        _connection: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        if statement.startswith("SELECT") and "sys_image_upload_counters" in statement:
            raise SQLAlchemyError

    with app.test_request_context():
        engine = dao.db.engine
        event.listen(engine, "before_cursor_execute", fail_counter_read)
        try:
            with pytest.raises(AppError, match="Service error, please try again later"):
                image_upload_limit.reserve_image_upload(app, account, purpose="course")
        finally:
            event.remove(engine, "before_cursor_execute", fail_counter_read)

    with app.test_request_context():
        image_upload_limit.reserve_image_upload(app, account, purpose="course")


@pytest.fixture
def upload_account(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Use an isolated counter, a fixed clock, and an authenticated test account."""
    user = SimpleNamespace(
        user_id=uuid4().hex, is_creator=True, is_operator=False, language="en-US"
    )
    monkeypatch.setattr("flaskr.route.user.validate_user", lambda *_: user)
    monkeypatch.setattr(image_upload_limit, "get_redis_client", lambda: None)
    monkeypatch.setattr(image_upload_limit, "time", SimpleNamespace(time=lambda: 3600))
    return user


@pytest.mark.usefixtures("upload_account")
@pytest.mark.parametrize(("url", "field"), [(COURSE, "file"), (AVATAR, "avatar")])
def test_image_file_byte_boundary(
    test_client: FlaskClient, monkeypatch: pytest.MonkeyPatch, url: str, field: str
) -> None:
    received_sizes = []

    def store(*args: object) -> str:
        received_sizes.append(len(args[-1].read()))
        return "/api/storage/test.png"

    monkeypatch.setattr(shifu_routes, "upload_file", store)
    monkeypatch.setattr("flaskr.route.user.upload_user_avatar", store)

    def submit(size: int) -> dict:
        return test_client.post(
            url,
            headers=HEADERS,
            data={field: (BytesIO(b"x" * size), "pictured.png")},
        ).get_json()

    assert submit(IMAGE_UPLOAD_MAX_BYTES)["code"] == 0
    assert submit(IMAGE_UPLOAD_MAX_BYTES + 1)["code"] == 413
    assert received_sizes == [IMAGE_UPLOAD_MAX_BYTES]


@pytest.mark.parametrize(
    ("url", "limit"),
    [
        (COURSE, IMAGE_UPLOAD_MAX_BYTES + IMAGE_MULTIPART_OVERHEAD),
        (AVATAR, IMAGE_UPLOAD_MAX_BYTES + IMAGE_MULTIPART_OVERHEAD),
        (COURSE_URL, 64 * 1024),
    ],
)
def test_oversized_body_is_rejected_before_read_or_authentication(
    test_client: FlaskClient, monkeypatch: pytest.MonkeyPatch, url: str, limit: int
) -> None:
    monkeypatch.setattr(
        "flaskr.route.user.validate_user",
        lambda *_: pytest.fail("Oversized upload reached authentication"),
    )
    body = BytesIO()
    environment = EnvironBuilder(path=url, method="POST", headers=HEADERS).get_environ()
    environment["wsgi.input"] = body
    environment["CONTENT_LENGTH"] = str(limit + 1)
    response = test_client.open(Request(environment))
    assert response.get_json()["code"] == 413
    assert response.headers["Cache-Control"] == "no-store"
    assert body.tell() == 0


def test_image_budget_shares_course_attempts_and_isolates_other_users_and_avatar(
    app: object,
    test_client: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
    upload_account: SimpleNamespace,
) -> None:
    file_upload = Mock(return_value="course-image")
    url_upload = Mock(return_value="course-import")
    avatar_upload = Mock(return_value="avatar-image")
    monkeypatch.setattr(shifu_routes, "upload_file", file_upload)
    monkeypatch.setattr(shifu_routes, "upload_url", url_upload)
    monkeypatch.setattr("flaskr.route.user.upload_user_avatar", avatar_upload)
    monkeypatch.setattr(catalog, "app", lambda: app)
    monkeypatch.setattr(catalog, "user", lambda: upload_account.user_id)
    monkeypatch.setattr(funcs, "upload_url", url_upload)

    def multipart(url: str, field: str) -> int:
        return test_client.post(
            url, headers=HEADERS, data={field: (BytesIO(b"image"), "photo.png")}
        ).get_json()["code"]

    for _ in range(image_upload_limit.UPLOADS_PER_HOUR - 1):
        assert multipart(COURSE, "file") == 0
    assert (
        catalog.upload_image_url("https://images.example/photo.png") == "course-import"
    )
    assert multipart(COURSE, "file") == LIMIT_CODE
    refused = test_client.post(
        COURSE_URL, headers=HEADERS, json={"url": "https://images.example/photo.png"}
    )
    assert refused.get_json()["code"] == LIMIT_CODE
    assert "Image upload limit reached" in refused.get_json()["message"]
    with pytest.raises(AppError) as error:
        catalog.upload_image("photo.png", "before-decoding")
    assert error.value.code == LIMIT_CODE
    url_upload.assert_called_once()
    assert file_upload.call_count == image_upload_limit.UPLOADS_PER_HOUR - 1

    assert multipart(AVATAR, "avatar") == 0
    upload_account.user_id = "another-upload-account"
    assert multipart(COURSE, "file") == 0
    for _ in range(image_upload_limit.UPLOADS_PER_HOUR):
        assert multipart(AVATAR, "avatar") == 0
    assert multipart(AVATAR, "avatar") == LIMIT_CODE
    assert multipart(COURSE, "file") == 0
