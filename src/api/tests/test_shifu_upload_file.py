"""Check that a legacy image reference cannot select an upload destination."""

import uuid
from io import BytesIO
from pathlib import Path

import pytest
from flask import Flask
from flask.testing import FlaskClient
from flaskr.dao import db
from flaskr.dao.uow import unit_of_work
from flaskr.service.config import config_overrides
from flaskr.service.resource.models import Resource
from flaskr.service.user.repository import create_user_entity
from flaskr.service.user.utils import generate_token
from PIL import Image


def _png(color: str) -> bytes:
    stream = BytesIO()
    Image.new("RGB", (3, 3), color).save(stream, "PNG")
    return stream.getvalue()


def _account(app: Flask) -> tuple[str, str]:
    bid = uuid.uuid4().hex
    with app.app_context(), unit_of_work():
        create_user_entity(
            user_bid=bid, identify=bid + "@test.local", nickname=bid, state=1
        )
        return bid, generate_token(app, bid)


@pytest.mark.parametrize("same_user", [True, False])
@pytest.mark.parametrize("query", [True, False])
def test_legacy_id_keeps_old_image_and_creates_new_url(
    app: Flask, test_client: FlaskClient, tmp_path: Path, same_user: bool, query: bool
) -> None:
    owner, first_token = _account(app)
    uploader, second_token = (owner, first_token) if same_user else _account(app)

    def upload(token: str, color: str, key: str = "") -> str:
        fields = {"resource_id": key} if key else {}
        response = test_client.post(
            "/api/shifu/upfile",
            headers={"Token": token},
            query_string=fields if query else {},
            data={
                "file": (BytesIO(_png(color)), "cover.png"),
                **({} if query else fields),
            },
        ).get_json(force=True)
        assert response["code"] == 0
        return response["data"]

    with config_overrides(
        {"LOCAL_STORAGE_ROOT": str(tmp_path), "STORAGE_PROVIDER": "local"}
    ):
        first = upload(first_token, "red")
        second = upload(second_token, "blue", first.rsplit("/", 1)[-1])
        unused = uuid.uuid4().hex
        third = upload(second_token, "green", unused)
        assert len({first, second, third}) == 3
        assert not (tmp_path / "courses" / unused).exists()
        for url, color in [(first, "red"), (second, "blue"), (third, "green")]:
            assert test_client.get(url).data == _png(color)

    with app.app_context(), unit_of_work():
        assert Resource.query.filter_by(resource_id=unused).first() is None
        for url, user in [(first, owner), (second, uploader), (third, uploader)]:
            row = Resource.query.filter_by(url=url).one()
            assert row.resource_id == row.oss_name == url.rsplit("/", 1)[-1]
            assert row.created_by == row.updated_by == user
            db.session.delete(row)
