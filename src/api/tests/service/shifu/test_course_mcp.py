"""Exercise the external client contract with a real course DB and isolated auth cache."""

import base64
import hashlib
import json
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
import requests
from flask import Flask
from flask.testing import FlaskClient
from flaskr.dao import db
from flaskr.dao.uow import unit_of_work
from flaskr.service.common.models import ERROR_CODE
from flaskr.service.user.repository import create_user_entity
from flaskr.service.user.utils import generate_token
from sqlalchemy import inspect
from werkzeug.test import TestResponse

ConnectedSite = tuple[FlaskClient, str, str]

BASE = "https://school.test"
CALLBACK = "https://host.test/callback"
VERIFIER = "a" * 64
MCP = "/api/mcp"


@pytest.fixture
def connected_site(app: Flask, monkeypatch: pytest.MonkeyPatch) -> ConnectedSite:
    monkeypatch.setitem(app.config, "MCP_OAUTH_REDIRECT_URIS", CALLBACK)
    monkeypatch.setitem(app.config, "HOST_URL", BASE)
    # SQLite permits one writer. In production the moderation service records
    # its audit in an independent MySQL transaction; isolate that external side effect.
    monkeypatch.setattr(
        "flaskr.service.check_risk.funcs.record_check_result", lambda *_a, **_k: 1
    )
    owner = uuid4().hex
    with app.app_context(), unit_of_work():
        user = create_user_entity(
            user_bid=owner, identify=owner + "@test.local", nickname=owner, state=1
        )
        user.is_creator = True
        token = generate_token(app, owner)
    return app.test_client(), owner, token


def grant(
    client: FlaskClient,
    token: str,
    scope: str = "courses:read courses:write",
    approve: bool = True,
    *,
    callback: str = CALLBACK,
    client_name: str = "",
    display_client: str = "host.test",
    replay_code: bool = False,
    registered_id: str | None = None,
) -> tuple[str, dict] | None:
    def post(url: str, **kwargs: object) -> TestResponse:
        return client.post(url, base_url=BASE, **kwargs)

    cid = registered_id
    if cid is None:
        registration = post(
            MCP + "/oauth/register",
            json={"redirect_uris": [callback], "client_name": client_name},
        )
        assert registration.status_code == 201, registration.json
        cid = registration.json["client_id"]
    auth = client.get(
        MCP + "/oauth/authorize",
        base_url=BASE,
        query_string={
            "client_id": cid,
            "redirect_uri": callback,
            "response_type": "code",
            "resource": BASE + MCP,
            "scope": scope,
            "state": "saved-state",
            "code_challenge_method": "S256",
            "code_challenge": base64.urlsafe_b64encode(
                hashlib.sha256(VERIFIER.encode()).digest()
            )
            .decode()
            .rstrip("="),
        },
    )
    assert auth.status_code == 302, auth.json
    ticket = parse_qs(urlsplit(auth.location).query)["request"][0]
    consent = MCP + "/oauth/consent?request=" + ticket
    details = client.get(consent, base_url=BASE, headers={"Token": token})
    assert details.status_code == 200
    assert details.json == {"client": display_client, "scope": scope}
    decision = post(
        consent, json={"approve": approve}, headers={"Origin": BASE, "Token": token}
    )
    assert decision.status_code == 200, decision.json
    redirect_url = urlsplit(decision.json["redirect_uri"])
    assert redirect_url._replace(query="") == urlsplit(callback)._replace(query="")
    redirect = parse_qs(redirect_url.query)
    assert redirect["state"] == ["saved-state"]
    if not approve:
        assert redirect["error"] == ["access_denied"]
        return None
    data = {
        "client_id": cid,
        "code": redirect["code"][0],
        "redirect_uri": callback,
        "resource": BASE + MCP,
        "grant_type": "authorization_code",
        "code_verifier": VERIFIER,
    }
    assert (
        post(MCP + "/oauth/token", data={**data, "code_verifier": "b" * 64}).status_code
        == 400
    )
    tokens = post(MCP + "/oauth/token", data=data)
    assert tokens.status_code == 200, tokens.json
    assert tokens.headers["Pragma"] == "no-cache"
    if replay_code:
        assert post(MCP + "/oauth/token", data=data).status_code == 400
    return cid, tokens.json


def rpc(
    client: FlaskClient, token: str, tool_name: str, **arguments: object
) -> TestResponse:
    return client.post(
        MCP,
        base_url=BASE,
        headers={"Authorization": "Bearer " + token},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        },
    )


def output(response: TestResponse) -> dict | list | str:
    assert response.status_code == 200, response.json
    result = response.json["result"]
    assert not result["isError"], result
    return json.loads(result["content"][0]["text"])


def sample() -> dict:
    return {
        "shifu": {
            "title": "Course with two lessons",
            "course_prompt": "Teach with examples.",
        },
        "outline_items": [
            {"outline_item_bid": "c", "title": "Chapter"},
            {
                "outline_item_bid": "a",
                "parent_bid": "c",
                "title": "First",
                "content": "First teaching prompt",
            },
            {
                "outline_item_bid": "b",
                "parent_bid": "c",
                "title": "Second",
                "content": "Second teaching prompt",
            },
        ],
    }


def test_oauth_rotation_revocation_and_scopes(connected_site: ConnectedSite) -> None:
    client, _, token = connected_site
    assert client.post(MCP, base_url=BASE).status_code == 401
    assert (
        client.get("/.well-known/oauth-protected-resource/api/mcp", base_url=BASE).json[
            "resource"
        ]
        == BASE + MCP
    )
    assert (
        client.post(
            MCP + "/oauth/register",
            base_url=BASE,
            json={"redirect_uris": ["https://unknown.test/cb"]},
        ).status_code
        == 400
    )
    grant(client, token, approve=False)
    cid, tokens = grant(client, token, scope="courses:read")
    access = tokens["access_token"]
    assert rpc(client, access, "create_empty_course", namex="Test").status_code == 403
    output(rpc(client, access, "list_courses"))
    rotation = {
        "client_id": cid,
        "grant_type": "refresh_token",
        "resource": BASE + MCP,
        "refresh_token": tokens["refresh_token"],
    }
    assert (
        client.post(
            MCP + "/oauth/token",
            data={**rotation, "resource": "https://other.test/api/mcp"},
            base_url=BASE,
        ).status_code
        == 400
    )
    fresh = client.post(MCP + "/oauth/token", data=rotation, base_url=BASE).json
    assert fresh["refresh_token"] != tokens["refresh_token"]
    assert (
        client.post(MCP + "/oauth/token", data=rotation, base_url=BASE).status_code
        == 400
    )
    assert rpc(client, fresh["access_token"], "list_courses").status_code == 401
    cid, tokens = grant(client, token)
    client.post(
        MCP + "/oauth/revoke",
        data={"client_id": cid, "token": tokens["refresh_token"]},
        base_url=BASE,
    )
    assert rpc(client, tokens["access_token"], "list_courses").status_code == 401


def test_separate_accounts_cannot_read_other_courses(
    connected_site: ConnectedSite, app: Flask
) -> None:
    client, _, token = connected_site
    _, tokens = grant(client, token)
    other = uuid4().hex
    with app.app_context(), unit_of_work():
        identity = create_user_entity(
            user_bid=other, identify=other + "@test.local", state=1
        )
        identity.is_creator = True
        other_token = generate_token(app, other)
    other_bid = client.put(
        "/api/shifu/shifus",
        base_url=BASE,
        json={"name": "Private", "description": "Private draft"},
        headers={"Token": other_token},
    ).json["data"]["bid"]
    assert "course_permission_denied" in rpc(
        client, tokens["access_token"], "get_course", shifu_bid=other_bid
    ).get_data(as_text=True)
    _, other_grant = grant(client, other_token)
    assert (
        output(
            rpc(client, other_grant["access_token"], "get_course", shifu_bid=other_bid)
        )["detail"]["bid"]
        == other_bid
    )


def test_discovery_and_course_edits(connected_site: ConnectedSite) -> None:
    client, owner, web_token = connected_site
    _, grant_data = grant(
        client, web_token, scope="courses:read courses:write courses:publish"
    )
    access = grant_data["access_token"]
    headers = {"Authorization": "Bearer " + access}

    def request_rpc(method: str, params: dict) -> dict:
        return client.post(
            MCP,
            base_url=BASE,
            headers=headers,
            json={"jsonrpc": "2.0", "id": 17, "method": method, "params": params},
        ).json["result"]

    assert (
        request_rpc("initialize", {"protocolVersion": "2025-06-18"})["protocolVersion"]
        == "2025-06-18"
    )
    names = {entry["name"] for entry in request_rpc("tools/list", {})["tools"]}
    assert {
        "get_connection",
        "update_lesson",
        "get_course_snapshot",
        "create_empty_course",
        "query_learning_data",
    } <= names
    assert {"create_course_draft", "import_course_content"}.isdisjoint(names)
    assert output(rpc(client, access, "get_connection"))["user_id"] == owner

    def call(tool_name: str, **args: object) -> dict | list | str:
        return output(rpc(client, access, tool_name, **args))

    bid = call("create_empty_course", name="Course with two lessons")["bid"]

    def course(tool_name: str, **args: object) -> dict | list | str:
        return call(tool_name, shifu_bid=bid, **args)

    (default_chapter,) = course("get_course")["outlines"]
    (default_lesson,) = default_chapter["children"]
    chapter = default_chapter["bid"]
    a = default_lesson["bid"]
    course("edit_outline", outline_bid=chapter, name="Chapter")
    course("edit_outline", outline_bid=a, name="First")
    b = course("add_outline", name="Second", parent_bid=chapter)["bid"]
    for lesson_bid, content in (
        (a, "First teaching prompt"),
        (b, "Second teaching prompt"),
    ):
        baseline = course("get_draft_revision", outline_bid=lesson_bid)["revision"]
        course(
            "update_lesson",
            outline_bid=lesson_bid,
            content=content,
            base_revision=baseline,
        )
        web_body = client.get(
            f"/api/shifu/shifus/{bid}/outlines/{lesson_bid}/mdflow",
            base_url=BASE,
            headers={"Token": web_token},
        ).json
        assert web_body["code"] == 0, web_body
        assert content in json.dumps(web_body)

    snapshot = course("get_course_snapshot")
    assert snapshot["account"] == owner
    assert [item["content"] for item in snapshot["lessons"].values()] == [
        "First teaching prompt",
        "Second teaching prompt",
    ]
    rev = course("get_draft_revision", outline_bid=a)["revision"]
    course("update_lesson", outline_bid=a, content="Edited lesson", base_revision=rev)
    assert course("get_lesson", outline_bid=a)["lesson"] == "Edited lesson"
    assert (
        course("get_lesson_history", outline_bid=a, revision=rev)["content"]
        == "First teaching prompt"
    )
    course("edit_outline", outline_bid=a, name="Renamed", access="normal", hidden=True)
    course("reorder_outlines", order=[b, a])
    after = course("get_course")["outlines"][0]["children"]
    assert [n["bid"] for n in after] == [b, a]
    assert after[1]["name"] == "Renamed"
    assert after[1]["is_hidden"]
    assert after[1]["type"] == "normal"
    temp_node = course("add_outline", name="Temporary", parent_bid=chapter)["bid"]
    course("delete_outline", outline_bid=temp_node)
    course("update_course", description="updated")
    assert course("get_course")["detail"]["description"] == "updated"
    assert call("find_courses", keyword="two lessons")[0]["bid"] == bid
    exported = course("export_course")
    assert any(n.get("content") == "Edited lesson" for n in exported["outline_items"])
    course("set_listen_mode", enabled=False)
    course("publish_course")
    assert (
        call("list_courses")["data"][0]["published_title"] == "Course with two lessons"
    )
    course("set_course_archive", archived=True)
    assert call("list_courses")["total"] == 0
    assert call("list_courses", archived=True)["data"][0]["bid"] == bid
    course("set_course_archive", archived=False)
    assert call("list_courses")["data"][0]["bid"] == bid


def test_mcp_preflights_moderation_and_reads_parent_body(
    connected_site: ConnectedSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    from flaskr.dao.uow import in_unit_of_work
    from flaskr.service.shifu import (
        shifu_draft_funcs,
        shifu_mdflow_funcs,
        shifu_outline_funcs,
    )
    from flaskr.service.shifu.mcp import catalog

    client, _, web_token = connected_site
    _, tokens = grant(client, web_token)
    access = tokens["access_token"]
    bid = output(rpc(client, access, "create_empty_course", name="Review test"))["bid"]
    checks = []

    def require_unlocked(_app: Flask, key: str, _user: str, content: str) -> None:
        assert not in_unit_of_work()
        checks.append((key, content))

    for module in (catalog, shifu_draft_funcs, shifu_mdflow_funcs, shifu_outline_funcs):
        monkeypatch.setattr(module, "check_text_with_risk_control", require_unlocked)

    output(
        rpc(
            client,
            access,
            "update_course",
            shifu_bid=bid,
            description="Reviewed update",
        )
    )
    body = "An introduction retained after adding a child."
    chapter = output(
        rpc(client, access, "add_outline", shifu_bid=bid, name="Chapter", content=body)
    )["bid"]
    output(
        rpc(
            client,
            access,
            "add_outline",
            shifu_bid=bid,
            name="Child",
            parent_bid=chapter,
        )
    )
    snapshot = output(rpc(client, access, "get_course_snapshot", shifu_bid=bid))
    assert snapshot["lessons"][chapter]["content"] == body
    assert [key for key, content in checks if content == body] == [chapter]
    assert sum(key == bid and "Reviewed update" in text for key, text in checks) == 1


def test_course_patch_rechecks_baseline_after_moderation(
    connected_site: ConnectedSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    from flaskr.dao.uow import in_unit_of_work
    from flaskr.service.shifu import shifu_draft_funcs
    from flaskr.service.shifu.mcp import catalog

    client, _, web_token = connected_site
    _, tokens = grant(client, web_token)
    access = tokens["access_token"]
    bid = output(rpc(client, access, "create_empty_course", name="Original draft"))[
        "bid"
    ]
    revision = output(rpc(client, access, "get_draft_revision", shifu_bid=bid))[
        "revision"
    ]

    def save_intervening_edit(app: Flask, course: str, user: str, _text: str) -> None:
        assert not in_unit_of_work()
        shifu_draft_funcs.save_shifu_draft_info(
            app,
            user,
            course,
            "Newer draft",
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            BASE,
        )

    monkeypatch.setattr(catalog, "check_text_with_risk_control", save_intervening_edit)
    stale = rpc(
        client,
        access,
        "update_course",
        shifu_bid=bid,
        name="Stale draft",
        base_revision=revision,
    )
    assert stale.json["result"]["content"][0]["text"] == "revision_conflict"
    assert (
        output(rpc(client, access, "get_course", shifu_bid=bid))["detail"]["name"]
        == "Newer draft"
    )


def test_public_grant_store_outage_is_retryable(
    connected_site: ConnectedSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    from flaskr.service.shifu.mcp import oauth
    from redis.exceptions import ConnectionError as RedisConnectionError

    def offline(*_args: object, **_kwargs: object) -> None:
        msg = "offline"
        raise RedisConnectionError(msg)

    monkeypatch.setattr(oauth._db(), "set", offline)
    result = connected_site[0].post(
        MCP + "/oauth/register", base_url=BASE, json={"redirect_uris": [CALLBACK]}
    )
    assert result.status_code == 503
    assert result.json == {"error": "temporarily_unavailable"}


def test_replayed_authorization_code_revokes_issued_credentials(
    connected_site: ConnectedSite,
) -> None:
    client, _, token = connected_site
    client_id, tokens = grant(client, token, replay_code=True)
    assert rpc(client, tokens["access_token"], "list_courses").status_code == 401
    refresh = client.post(
        MCP + "/oauth/token",
        base_url=BASE,
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": client_id,
            "resource": BASE + MCP,
        },
    )
    assert refresh.status_code == 400
    assert refresh.json == {"error": "invalid_grant"}


def test_registration_budget_and_temporary_compatibility_cache(
    connected_site: ConnectedSite,
    monkeypatch: pytest.MonkeyPatch,
    mock_redis_client: object,
) -> None:
    from flaskr.service.shifu.mcp import oauth

    client, _, _ = connected_site
    monkeypatch.setattr(oauth, "NEW_CLIENTS_PER_WINDOW", 1)

    def register(name: str) -> TestResponse:
        return client.post(
            MCP + "/oauth/register",
            base_url=BASE,
            json={"redirect_uris": [CALLBACK], "client_name": name},
        )

    first = register("First")
    assert first.status_code == 201
    assert register("First").json["client_id"] == first.json["client_id"]
    assert register("Second").status_code == 429
    client_key = oauth._key(client.application, "client", first.json["client_id"])
    assert 0 < mock_redis_client.ttl(client_key) <= oauth.REGISTRATION_CACHE_TTL


@pytest.mark.parametrize("login_day", [0, 29, 31])
def test_repeated_registration_on_mixed_replicas_keeps_signed_id(
    connected_site: ConnectedSite,
    monkeypatch: pytest.MonkeyPatch,
    mock_redis_client: object,
    login_day: int,
) -> None:
    from flaskr.service.shifu.mcp import oauth

    client, _, token = connected_site
    app = client.application
    name = "Example"
    monkeypatch.setattr(oauth, "NEW_CLIENTS_PER_WINDOW", 1)
    signed, tokens = grant(client, token, client_name=name)
    signed_key = oauth._key(app, "client", signed)
    start = mock_redis_client._now()
    if login_day:
        # A fresh login can happen before or after the temporary copy expires.
        now = start + login_day * 86400
        monkeypatch.setattr(mock_redis_client, "_now", lambda: now)
        _, tokens = grant(client, token, registered_id=signed)
        now = start + 32 * 86400
        assert not mock_redis_client.exists(signed_key)
    else:
        mock_redis_client.setex(signed_key, 60, mock_redis_client.get(signed_key))

    # An older replica registers the same client during the rolling upgrade.
    legacy = hashlib.sha256(json.dumps([name, [CALLBACK]]).encode()).hexdigest()
    legacy_key = oauth._key(app, "client", legacy)
    record = json.dumps({"name": name, "uris": [CALLBACK]})
    mock_redis_client.setex(legacy_key, 60, record)
    repeated = client.post(
        MCP + "/oauth/register",
        base_url=BASE,
        json={"client_name": name, "redirect_uris": [CALLBACK]},
    )
    assert repeated.status_code == 201
    assert repeated.json["client_id"] == signed
    assert 60 < mock_redis_client.ttl(signed_key) <= oauth.REGISTRATION_CACHE_TTL
    assert mock_redis_client.ttl(legacy_key) == -1
    refreshed = client.post(
        MCP + "/oauth/token",
        base_url=BASE,
        data={
            "grant_type": "refresh_token",
            "client_id": repeated.json["client_id"],
            "refresh_token": tokens["refresh_token"],
            "resource": BASE + MCP,
        },
    )
    assert refreshed.status_code == 200
    # Both IDs still authorize after all temporary markers have expired.
    monkeypatch.setattr(mock_redis_client, "_now", lambda: start + 365 * 86400)
    assert not mock_redis_client.exists(oauth._key(app, "signed-grant", signed))
    assert grant(client, token, registered_id=signed)
    assert grant(client, token, registered_id=legacy)


def test_client_id_outlives_grants_and_stays_bound_to_requested_callbacks(
    connected_site: ConnectedSite,
    monkeypatch: pytest.MonkeyPatch,
    mock_redis_client: object,
) -> None:
    from flaskr.service.shifu.mcp import oauth

    client, _, token = connected_site
    app = client.application
    first, second, extra = (f"https://connector.test/return/{i}" for i in range(3))
    monkeypatch.setitem(
        app.config, "MCP_OAUTH_REDIRECT_URIS", f"{first},{second},{extra}"
    )

    def register(uris: list[str], name: str) -> str:
        response = client.post(
            MCP + "/oauth/register",
            base_url=BASE,
            json={
                "client_name": name,
                "redirect_uris": uris,
                "token_endpoint_auth_method": "none",
            },
        )
        assert response.status_code == 201, response.json
        assert "client_secret" not in response.json
        return response.json["client_id"]

    cid = register([first, second], "one")
    assert register([second, first], "one") == cid
    assert register([first, second], "two") != cid
    assert register([first], "one") != cid
    cache_key = oauth._key(app, "client", cid)
    # During a rolling upgrade the previous API reads this record.
    cached = json.loads(mock_redis_client.get(cache_key))
    assert cached["name"] == "one"
    assert set(cached["uris"]) == {first, second}

    def authorize(uri: str, client_id: str = cid) -> TestResponse:
        return client.get(
            MCP + "/oauth/authorize",
            base_url=BASE,
            query_string={
                "client_id": client_id,
                "redirect_uri": uri,
                "response_type": "code",
            },
        )

    for malformed in (cid + "extra", cid[:-5], "unknown", "a" * 1400):
        denied = authorize(first, malformed)
        assert denied.status_code == 400
        assert denied.location is None
    denied = authorize(extra)
    assert denied.status_code == 400
    assert denied.location is None
    # Missing PKCE and resource still fail on a registered callback.
    assert parse_qs(urlsplit(authorize(first).location).query)["error"] == [
        "invalid_request"
    ]

    def connect(uri: str) -> dict:
        _, tokens = grant(
            client,
            token,
            callback=uri,
            display_client="connector.test",
            registered_id=cid,
            scope="courses:read",
        )
        assert rpc(client, tokens["access_token"], "list_courses").status_code == 200
        assert (
            rpc(
                client, tokens["access_token"], "create_empty_course", name="denied"
            ).status_code
            == 403
        )
        return tokens

    old = connect(first)
    later = (
        mock_redis_client._now()
        + max(oauth.REGISTRATION_CACHE_TTL, oauth.REFRESH_TTL)
        + 1
    )
    monkeypatch.setattr(mock_redis_client, "_now", lambda: later)
    assert not mock_redis_client.exists(cache_key)
    assert rpc(client, old["access_token"], "list_courses").status_code == 401

    def refresh(tokens: dict) -> TestResponse:
        return client.post(
            MCP + "/oauth/token",
            base_url=BASE,
            data={
                "grant_type": "refresh_token",
                "client_id": cid,
                "refresh_token": tokens["refresh_token"],
                "resource": BASE + MCP,
            },
        )

    assert refresh(old).status_code == 400
    monkeypatch.setitem(app.config, "MCP_OAUTH_REDIRECT_URIS", f"{second},{extra}")
    assert authorize(first).status_code == 400
    current = connect(second)
    monkeypatch.setitem(app.config, "MCP_PUBLIC_ORIGIN", "https://other.test")
    assert authorize(second).status_code == 400
    monkeypatch.setitem(app.config, "MCP_PUBLIC_ORIGIN", BASE)
    monkeypatch.setitem(app.config, "MCP_OAUTH_REDIRECT_URIS", extra)
    assert authorize(second).status_code == 400
    assert rpc(client, current["access_token"], "list_courses").status_code == 401
    assert refresh(current).status_code == 400


@pytest.mark.parametrize(
    ("name", "callback", "display", "host_rule"),
    [
        ("Custom client", CALLBACK, "host.test", ""),
        ("Local", "http://127.0.0.1:2345/cb", "127.0.0.1:2345", ""),
        (
            "CodeBuddy",
            "https://school.workbuddy.cn./one",
            "school.workbuddy.cn.",
            "school.workbuddy.cn.",
        ),
        (
            "CodeBuddy",
            "https://sub.cloud.workbuddy.cn/oauth/one",
            "sub.cloud.workbuddy.cn",
            "*.workbuddy.cn",
        ),
        (
            "WorkBuddy Connector",
            "workbuddy://workbuddy/mcp/custom-mcp%3Aai-shifu/oauth/callback",
            "WorkBuddy",
            "",
        ),
    ],
)
@pytest.mark.parametrize("legacy", [False, True], ids=["new", "legacy"])
def test_allowlisted_clients_reauthorize_after_idle_period(
    connected_site: ConnectedSite,
    monkeypatch: pytest.MonkeyPatch,
    mock_redis_client: object,
    name: str,
    callback: str,
    display: str,
    host_rule: str,
    legacy: bool,
) -> None:
    from flaskr.service.shifu.mcp import oauth

    client, _, token = connected_site
    app = client.application
    other = "https://other.test/cb"
    monkeypatch.setitem(
        app.config,
        "MCP_OAUTH_REDIRECT_URIS",
        other if host_rule else f"{callback},{other}",
    )
    monkeypatch.setitem(app.config, "MCP_OAUTH_REDIRECT_HOSTS", host_rule)
    if legacy:
        # Use the exact ID and multi-callback JSON written by the previous API.
        uris = [callback, other]
        cid = hashlib.sha256(json.dumps([name, sorted(uris)]).encode()).hexdigest()
        key = oauth._key(app, "client", cid)
        mock_redis_client.setex(key, 60, json.dumps({"name": name, "uris": uris}))
        assert grant(
            client, token, callback=callback, display_client=display, registered_id=cid
        )
        assert mock_redis_client.ttl(key) == -1
        # An older replica can still renew the timeout during a rolling upgrade.
        mock_redis_client.setex(key, 60, mock_redis_client.get(key))
        again = client.post(
            MCP + "/oauth/register",
            base_url=BASE,
            json={"client_name": name, "redirect_uris": list(reversed(uris))},
        )
        assert again.json["client_id"] == cid
        assert mock_redis_client.ttl(key) == -1
    else:
        cid, _ = grant(
            client, token, callback=callback, client_name=name, display_client=display
        )
        key = oauth._key(app, "client", cid)

    later = mock_redis_client._now() + 365 * 86400
    monkeypatch.setattr(mock_redis_client, "_now", lambda: later)
    assert bool(mock_redis_client.exists(key)) == legacy
    assert grant(
        client, token, registered_id=cid, callback=callback, display_client=display
    )
    # A different allowed URL under the same domain must still fail.
    wrong = (
        callback.replace("one", "two") if host_rule else "https://unregistered.test/cb"
    )
    monkeypatch.setitem(app.config, "MCP_OAUTH_REDIRECT_URIS", wrong)
    denied = client.get(
        MCP + "/oauth/authorize",
        base_url=BASE,
        query_string={"client_id": cid, "redirect_uri": wrong, "response_type": "code"},
    )
    assert denied.status_code == 400
    assert denied.location is None


def test_existing_workbuddy_grants_do_not_require_new_consent(
    connected_site: ConnectedSite,
    mock_redis_client: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from flaskr.service.shifu.mcp import oauth

    client, user, _ = connected_site
    app = client.application
    name = "WorkBuddy Connector"
    callback = "workbuddy://workbuddy/mcp/custom-mcp%3Aai-shifu/oauth/callback"
    monkeypatch.setitem(app.config, "MCP_OAUTH_REDIRECT_URIS", callback)
    cid = hashlib.sha256(json.dumps([name, [callback]]).encode()).hexdigest()
    # The user already consented on the previous API. No registration, login
    # or /authorize request on the upgraded API should be needed.
    grant_data = {
        "client": cid,
        "client_name": name,
        "user": user,
        "scope": "courses:read",
        "resource": BASE + MCP,
        "redirect": callback,
        "family": "old-family",
    }
    for kind, handle in (
        ("access", "old-access"),
        ("refresh", "old-refresh"),
        ("family", "old-family"),
    ):
        mock_redis_client.setex(
            oauth._key(app, kind, handle),
            600,
            json.dumps({} if kind == "family" else grant_data),
        )
    assert rpc(client, "old-access", "list_courses").status_code == 200
    refreshed = client.post(
        MCP + "/oauth/token",
        base_url=BASE,
        data={
            "client_id": cid,
            "grant_type": "refresh_token",
            "resource": BASE + MCP,
            "refresh_token": "old-refresh",
        },
    )
    assert refreshed.status_code == 200
    access = refreshed.json["access_token"]
    assert rpc(client, access, "list_courses").status_code == 200
    assert rpc(client, access, "create_empty_course", name="denied").status_code == 403
    monkeypatch.setitem(app.config, "MCP_OAUTH_REDIRECT_URIS", CALLBACK)
    assert rpc(client, access, "list_courses").status_code == 401


def test_missing_registration_requires_fresh_client_before_login(
    connected_site: ConnectedSite,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _, token = connected_site
    name = "WorkBuddy Connector"
    callback = "workbuddy://workbuddy/mcp/custom-mcp%3Aai-shifu/oauth/callback"
    monkeypatch.setitem(client.application.config, "MCP_OAUTH_REDIRECT_URIS", callback)
    # The previous site issued this ID, but its registration expired before upgrade.
    old = hashlib.sha256(json.dumps([name, [callback]]).encode()).hexdigest()
    rejected = client.get(
        MCP + "/oauth/authorize",
        base_url=BASE,
        query_string={
            "client_id": old,
            "redirect_uri": callback,
            "response_type": "code",
            "code_challenge_method": "S256",
            "code_challenge": "a" * 43,
            "resource": BASE + MCP,
        },
        headers={"Token": token},
    )
    assert rejected.status_code == 400
    assert rejected.json == {"error": "invalid_client"}
    assert rejected.location is None

    # A host can re-register, then ask the same signed-in user for consent.
    cid, tokens = grant(
        client, token, callback=callback, client_name=name, display_client="WorkBuddy"
    )
    assert cid != old
    assert rpc(client, tokens["access_token"], "list_courses").status_code == 200


def test_registration_checks_every_callback_and_auth_method(
    connected_site: ConnectedSite,
) -> None:
    client, _, _ = connected_site

    def register(uris: list[str], method: str = "none") -> TestResponse:
        return client.post(
            MCP + "/oauth/register",
            base_url=BASE,
            json={
                "redirect_uris": uris,
                "token_endpoint_auth_method": method,
            },
        )

    assert register([CALLBACK], "client_secret_basic").status_code == 400
    for invalid in (
        [],
        [CALLBACK] * 9,
        [CALLBACK, "https://other.test/cb"],
        [CALLBACK, None],
    ):
        assert register(invalid).status_code == 400


def test_authorize_redirects_only_validated_client_errors(
    connected_site: ConnectedSite,
) -> None:
    client, _, _ = connected_site
    registration = client.post(
        MCP + "/oauth/register", base_url=BASE, json={"redirect_uris": [CALLBACK]}
    )
    assert registration.status_code == 201
    client_id = registration.json["client_id"]
    params = {
        "client_id": client_id,
        "redirect_uri": CALLBACK,
        "response_type": "code",
        "resource": BASE + MCP,
        "scope": "courses:read",
        "state": "caller-state",
        "code_challenge_method": "S256",
        "code_challenge": base64.urlsafe_b64encode(
            hashlib.sha256(VERIFIER.encode()).digest()
        )
        .decode()
        .rstrip("="),
    }

    def authorize(**changes: str) -> TestResponse:
        return client.get(
            MCP + "/oauth/authorize", base_url=BASE, query_string={**params, **changes}
        )

    invalid_callback = authorize(redirect_uri="https://unregistered.example/callback")
    assert invalid_callback.status_code == 400
    assert invalid_callback.location is None
    bad_scope = authorize(scope="courses:unrecognized")
    assert bad_scope.status_code == 302
    callback = urlsplit(bad_scope.location)
    assert callback._replace(query="").geturl() == CALLBACK
    assert parse_qs(callback.query) == {
        "error": ["invalid_scope"],
        "state": ["caller-state"],
    }
    assert authorize().status_code == 302


def test_mcp_does_not_echo_an_unrecognized_tool_exception(
    connected_site: ConnectedSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace

    from flaskr.service.shifu.mcp.catalog import TOOLS, ToolError

    client, _, web_token = connected_site
    _, tokens = grant(client, web_token)

    def fail() -> None:
        detail = "internal diagnostic details"
        raise ToolError(detail)

    monkeypatch.setitem(
        TOOLS, "get_connection", replace(TOOLS["get_connection"], handler=fail)
    )
    response = rpc(client, tokens["access_token"], "get_connection")
    assert response.json["result"]["isError"]
    assert response.json["result"]["content"][0]["text"] == "course_operation_rejected"


def test_browser_oauth_discovery_and_preflight_use_exact_allowlist(
    connected_site: ConnectedSite, app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, _ = connected_site
    origin = "https://client.example"
    monkeypatch.setitem(app.config, "MCP_ALLOWED_ORIGINS", origin)
    headers = {"Origin": origin}
    for path in (
        MCP + "/oauth/protected-resource",
        "/.well-known/oauth-authorization-server/api/mcp/oauth",
    ):
        response = client.get(path, base_url=BASE, headers=headers)
        assert response.status_code == 200
        assert response.headers["Access-Control-Allow-Origin"] == origin
    for path in ("/oauth/register", "/oauth/token"):
        preflight = client.options(
            MCP + path,
            base_url=BASE,
            headers={
                **headers,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert preflight.status_code in {200, 204}
        assert preflight.headers["Access-Control-Allow-Origin"] == origin
        assert "POST" in preflight.headers["Access-Control-Allow-Methods"]
    unauthorised = client.get(
        MCP + "/oauth/protected-resource",
        base_url=BASE,
        headers={"Origin": "https://client.example.net"},
    )
    assert unauthorised.status_code == 403
    assert "Access-Control-Allow-Origin" not in unauthorised.headers


def test_independent_cli_and_mcp_round_trip(
    connected_site: ConnectedSite,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Both authoring paths can import and read a course without the MCP receipt table."""
    import importlib.util
    import os
    import sys

    script = os.environ.get("AI_SHIFU_TEST_CLI")
    if not script:
        pytest.skip(
            "Set AI_SHIFU_TEST_CLI to the course CLI to run the cross-repository test"
        )
    client, _, session = connected_site
    _, tokens = grant(client, session)
    access = tokens["access_token"]
    with client.application.app_context():
        assert "shifu_mcp_import_receipts" not in inspect(db.engine).get_table_names()

    def call(tool_name: str, **args: object) -> dict | list | str:
        return output(rpc(client, access, tool_name, **args))

    payload = sample()
    info = payload["shifu"]
    bid = call("create_empty_course", name=info["title"])["bid"]
    baseline = call("get_draft_revision", shifu_bid=bid)["revision"]
    call(
        "update_course",
        shifu_bid=bid,
        description="",
        system_prompt=info["course_prompt"],
        base_revision=baseline,
    )
    for root in call("get_course", shifu_bid=bid)["outlines"]:
        for child in root["children"]:
            call("delete_outline", shifu_bid=bid, outline_bid=child["bid"])
        call("delete_outline", shifu_bid=bid, outline_bid=root["bid"])

    chapter, *items = payload["outline_items"]
    chapter_bid = call("add_outline", shifu_bid=bid, name=chapter["title"])["bid"]
    for item in items:
        lesson_bid = call(
            "add_outline", shifu_bid=bid, name=item["title"], parent_bid=chapter_bid
        )["bid"]
        rev = call("get_draft_revision", shifu_bid=bid, outline_bid=lesson_bid)[
            "revision"
        ]
        call(
            "update_lesson",
            shifu_bid=bid,
            outline_bid=lesson_bid,
            content=item["content"],
            base_revision=rev,
        )
    monkeypatch.syspath_prepend(str(Path(script).parent))
    monkeypatch.setenv("AI_SHIFU_STANDALONE_CLI", "1")
    monkeypatch.setenv("AI_SHIFU_CONFIG_DIR", str(tmp_path / "profile"))
    monkeypatch.setenv("SHIFU_BASE_URL", BASE)
    monkeypatch.setenv("SHIFU_TOKEN", session)
    spec = importlib.util.spec_from_file_location("b1_cli_test", script)
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    monkeypatch.setattr(cli, "_maybe_check_for_updates", lambda: None)
    cli_transport = client.application.test_client(use_cookies=False)

    def local_send(
        _session: requests.Session,
        prepared: requests.PreparedRequest,
        **_options: object,
    ) -> requests.Response:
        assert prepared.url.startswith(BASE + "/")
        received = cli_transport.open(
            prepared.path_url,
            base_url=BASE,
            method=prepared.method,
            headers=dict(prepared.headers),
            data=prepared.body,
        )
        response = requests.Response()
        response.status_code = received.status_code
        response._content = received.data
        response.headers.update(received.headers)
        response.url = prepared.url
        return response

    monkeypatch.setattr(requests.Session, "send", local_send)
    workspace = tmp_path / "course"

    def run(*args: object) -> None:
        monkeypatch.setattr(sys, "argv", [script, *args])
        cli.main()

    run("pull", bid, "--course-dir", str(workspace))
    bodies = sorted(file.read_text() for file in (workspace / "lessons").glob("*.md"))
    assert bodies == ["First teaching prompt", "Second teaching prompt"]
    run("status", "--course-dir", str(workspace), "--exit-code")
    info["title"] = "Created using CLI"
    info["description"] = "Cross-entry test"
    course_file = tmp_path / "course.json"
    course_file.write_text(json.dumps(payload), encoding="utf-8")
    run("import", "--new", "--json-file", str(course_file))
    found = call("find_courses", keyword=info["title"])
    assert len(found) == 1
    assert found[0]["published_title"] is None
    cli_bid = found[0]["bid"]
    cli_course = call("get_course", shifu_bid=cli_bid)
    assert cli_course["detail"]["description"] == info["description"]
    (cli_chapter,) = cli_course["outlines"]
    assert cli_chapter["name"] == chapter["title"]
    assert [node["name"] for node in cli_chapter["children"]] == [
        item["title"] for item in items
    ]
    assert [
        call("get_lesson", shifu_bid=cli_bid, outline_bid=node["bid"])["lesson"]
        for node in cli_chapter["children"]
    ] == [item["content"] for item in items]


def test_refresh_after_access_expiry_and_browser_origins(
    connected_site: ConnectedSite,
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    mock_redis_client: object,
) -> None:
    from flaskr.service.shifu.mcp.oauth import ACCESS_TTL

    client, _, user_token = connected_site
    client_id, tokens = grant(client, user_token)
    now = mock_redis_client._now()
    monkeypatch.setattr(mock_redis_client, "_now", lambda: now + ACCESS_TTL + 1)
    expired = rpc(client, tokens["access_token"], "list_courses")
    assert expired.status_code == 401
    assert 'error="invalid_token"' in expired.headers["WWW-Authenticate"]
    refreshed = client.post(
        MCP + "/oauth/token",
        base_url=BASE,
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "resource": BASE + MCP,
            "client_id": client_id,
        },
    )
    assert refreshed.status_code == 200
    output(rpc(client, refreshed.json["access_token"], "list_courses"))
    allowed = "https://host.example"
    monkeypatch.setitem(app.config, "MCP_ALLOWED_ORIGINS", allowed)
    options = client.options(MCP, base_url=BASE, headers={"Origin": allowed})
    assert options.status_code == 204
    assert options.headers["Access-Control-Allow-Origin"] == allowed
    assert (
        client.options(
            MCP, base_url=BASE, headers={"Origin": "https://unregistered.example"}
        ).status_code
        == 403
    )


def test_oauth_refresh_reports_remaining_family_lifetime(
    connected_site: ConnectedSite,
    monkeypatch: pytest.MonkeyPatch,
    mock_redis_client: object,
) -> None:
    from flaskr.service.shifu.mcp.oauth import REFRESH_TTL

    client, _, user_token = connected_site
    now = mock_redis_client._now()
    monkeypatch.setattr(mock_redis_client, "_now", lambda: now)
    client_id, tokens = grant(client, user_token)
    remaining = 90
    monkeypatch.setattr(
        mock_redis_client, "_now", lambda: now + REFRESH_TTL - remaining
    )
    response = client.post(
        MCP + "/oauth/token",
        base_url=BASE,
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": client_id,
            "resource": BASE + MCP,
        },
    )

    assert response.status_code == 200, response.json
    assert response.json["expires_in"] == remaining
    output(rpc(client, response.json["access_token"], "list_courses"))
    monkeypatch.setattr(mock_redis_client, "_now", lambda: now + REFRESH_TTL + 1)
    assert rpc(client, response.json["access_token"], "list_courses").status_code == 401


def test_read_only_collaborator_cannot_edit(
    connected_site: ConnectedSite,
    app: Flask,
) -> None:
    from flaskr.service.shifu.models import AiCourseAuth

    client, _, session = connected_site
    _, owner_grant = grant(client, session)
    bid = output(
        rpc(
            client,
            owner_grant["access_token"],
            "create_empty_course",
            name="Shared test",
        )
    )["bid"]
    shared = uuid4().hex
    with app.app_context(), unit_of_work():
        user = create_user_entity(
            user_bid=shared, identify=shared + "@test.local", state=1
        )
        user.is_creator = True
        db.session.add(
            AiCourseAuth(course_id=bid, user_id=shared, status=1, auth_type='["view"]')
        )
        web_token = generate_token(app, shared)
    _, other = grant(client, web_token)
    assert (
        output(rpc(client, other["access_token"], "get_course", shifu_bid=bid))[
            "detail"
        ]["bid"]
        == bid
    )
    denied = rpc(
        client,
        other["access_token"],
        "update_course",
        shifu_bid=bid,
        name="Accidental change",
    )
    assert denied.json["result"]["isError"]
    assert (
        output(rpc(client, owner_grant["access_token"], "get_course", shifu_bid=bid))[
            "detail"
        ]["name"]
        == "Shared test"
    )


def test_mcp_rejects_same_account_stale_lesson_revision_only(
    connected_site: ConnectedSite,
) -> None:
    client, _, web_token = connected_site
    _, tokens = grant(client, web_token)
    access = tokens["access_token"]
    bid = output(rpc(client, access, "create_empty_course", name="Version check"))[
        "bid"
    ]
    draft = output(rpc(client, access, "get_course", shifu_bid=bid))
    node = draft["outlines"][0]["children"][0]["bid"]
    baseline = output(
        rpc(client, access, "get_draft_revision", shifu_bid=bid, outline_bid=node)
    )["revision"]
    rest = f"/api/shifu/shifus/{bid}/outlines/{node}/mdflow"

    def save_from_editor(
        content: str, recovery: bool = False, revision: int = baseline
    ) -> dict:
        response = client.post(
            f"{rest}/recover" if recovery else rest,
            base_url=BASE,
            headers={"Token": web_token},
            json={"data": content, "base_revision": revision},
        )
        assert response.status_code == 200
        return response.json

    saved = save_from_editor("A newer edit saved in the web editor")
    assert saved["code"] == 0
    recovery = save_from_editor("An old recovered edit", recovery=True)
    assert recovery["code"] == ERROR_CODE["server.shifu.draftConflict"]
    stale = rpc(
        client,
        access,
        "update_lesson",
        shifu_bid=bid,
        outline_bid=node,
        content="An edit prepared from the old revision",
        base_revision=baseline,
    )
    assert stale.json["result"]["isError"]
    assert stale.json["result"]["content"][0]["text"] == "revision_conflict"
    assert (
        output(rpc(client, access, "get_lesson", shifu_bid=bid, outline_bid=node))[
            "lesson"
        ]
        == "A newer edit saved in the web editor"
    )
    assert (
        save_from_editor(
            "Recovered edit based on the current draft",
            recovery=True,
            revision=saved["data"]["new_revision"],
        )["code"]
        == 0
    )
    assert (
        save_from_editor("The existing same-account REST save still works")["code"] == 0
    )


@pytest.mark.parametrize(
    ("provider_name", "model"), [("MiniMax", "speech-2.8-hd"), ("baidu", "")]
)
def test_listen_mode_uses_site_tts_defaults(
    provider_name: str, model: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from flaskr.service.shifu.mcp import catalog

    provider_key = provider_name.lower()
    monkeypatch.setattr(
        "flaskr.api.tts.get_all_provider_configs",
        lambda: {
            "providers": [
                {"name": provider_name, "voices": [{"value": "default-voice"}]}
            ],
            "model_options": [
                {"provider": provider_key, "model": model, "is_default": True}
            ],
        },
    )
    monkeypatch.setattr(catalog, "_patch", lambda _bid, fields, _revision: fields)

    settings = catalog.set_listen_mode("course", enabled=True)

    assert settings["tts_provider"] == provider_key
    assert settings["tts_model"] == model
    assert settings["tts_voice_id"] == "default-voice"


def _sample_png() -> bytes:
    from PIL import Image

    image = BytesIO()
    Image.new("RGB", (3, 3)).save(image, format="PNG")
    return image.getvalue()


def test_mcp_allows_base64_framing_only_for_course_images(
    connected_site: ConnectedSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, session = connected_site
    _, tokens = grant(client, session)
    access = tokens["access_token"]
    upload = Mock(return_value=BASE + "/asset/sample")
    monkeypatch.setattr("flaskr.service.shifu.mcp.catalog.upload_file", upload)
    # Keep the pixel count small while testing the full JSON request budget.
    image = _sample_png().ljust(10 * 1024 * 1024, b"\0")
    asset = base64.b64encode(image).decode()
    response = rpc(
        client, access, "upload_image", filename="sample.png", image_base64=asset
    )
    assert output(response) == upload.return_value
    assert upload.call_args.args[2].read() == image
    assert rpc(client, access, "find_courses", keyword=asset).json["code"] == 413


def test_mcp_checks_decoded_bytes_before_upload_or_cover_change(
    connected_site: ConnectedSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, session = connected_site
    _, tokens = grant(client, session)
    access = tokens["access_token"]
    bid = output(rpc(client, access, "create_empty_course", name="Image limit"))["bid"]
    image = _sample_png()
    monkeypatch.setitem(
        client.application.config, "COURSE_UPLOAD_MAX_BYTES", len(image)
    )
    upload = Mock(return_value=BASE + "/asset/sample")
    monkeypatch.setattr("flaskr.service.shifu.mcp.catalog.upload_file", upload)
    for tool, args in [("upload_image", {}), ("set_course_avatar", {"shifu_bid": bid})]:
        reply = rpc(
            client,
            access,
            tool,
            filename="sample.png",
            image_base64=base64.b64encode(image + b"\0").decode(),
            **args,
        )
        assert reply.json["result"]["isError"]
        assert reply.json["result"]["content"][0]["text"] == "image_too_large"
    upload.assert_not_called()
    retry = rpc(
        client,
        access,
        "upload_image",
        filename="sample.png",
        image_base64=base64.b64encode(image).decode(),
    )
    assert output(retry) == upload.return_value
    upload.assert_called_once()


def test_analytics_and_image_upload(
    connected_site: ConnectedSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from PIL import Image

    client, _, session = connected_site
    _, tokens = grant(
        client, session, scope="courses:read courses:write analytics:read"
    )
    access = tokens["access_token"]
    bid = output(rpc(client, access, "create_empty_course", name="Analytics sample"))[
        "bid"
    ]
    query = {"table": "shifu_draft_shifus", "select": ["title"], "limit": 10}
    assert output(
        rpc(client, access, "query_learning_data", shifu_bid=bid, query=query)
    )["rows"] == [["Analytics sample"]]
    assert (
        output(
            rpc(
                client,
                access,
                "get_credit_detail",
                shifu_bid=bid,
                filters={"limit": 10},
            )
        )["rows"]
        == []
    )
    assert rpc(
        client,
        access,
        "query_learning_data",
        shifu_bid=bid,
        query={**query, "shifu_bid": "other"},
    ).json["result"]["isError"]
    asset = base64.b64encode(_sample_png()).decode()
    monkeypatch.setattr(
        "flaskr.service.shifu.funcs.upload_to_storage",
        lambda _app, **kw: SimpleNamespace(
            bucket="test",
            object_key=kw["object_key"],
            url=BASE + "/asset/" + kw["object_key"],
        ),
    )
    uploaded = [
        output(
            rpc(
                client,
                access,
                "upload_image",
                filename="sample.png",
                image_base64=asset,
            )
        )
        for _ in range(2)
    ]
    assert uploaded[0] != uploaded[1]
    assert all(url.startswith(BASE + "/asset/") for url in uploaded)
    assert rpc(
        client, access, "upload_image", filename="broken.png", image_base64="invalid"
    ).json["result"]["isError"]
    webp = BytesIO()
    Image.new("RGB", (3, 3)).save(webp, format="WEBP")
    for tool, args in [("upload_image", {}), ("set_course_avatar", {"shifu_bid": bid})]:
        unsupported = rpc(
            client,
            access,
            tool,
            filename="unsupported.webp",
            image_base64=base64.b64encode(webp.getvalue()).decode(),
            **args,
        )
        assert (
            unsupported.json["result"]["content"][0]["text"]
            == "unsupported_image_format"
        )
    output(
        rpc(
            client,
            access,
            "set_course_avatar",
            shifu_bid=bid,
            filename="sample.png",
            image_base64=asset,
        )
    )


@pytest.mark.parametrize(
    ("hosts", "callback", "other"),
    [
        (
            "LOGIN.example.test,*.apps.test",
            "https://login.example.test:443/oauth",
            "https://login.example.test:443/other",
        ),
        (
            "*.apps.test",
            "https://a.b.apps.test/one",
            "https://a.b.apps.test/two",
        ),
        (
            "127.0.0.1",
            "http://127.0.0.1:43101/cb",
            "http://127.0.0.1:43102/cb",
        ),
        (
            "[::1]",
            "http://[::1]:43102/cb",
            "http://[::1]:43101/cb",
        ),
    ],
)
def test_callback_options_allow_registration_but_bind_the_exact_uri(
    connected_site: ConnectedSite,
    monkeypatch: pytest.MonkeyPatch,
    hosts: str,
    callback: str,
    other: str,
) -> None:
    client, _, token = connected_site
    config = client.application.config
    monkeypatch.setitem(config, "MCP_OAUTH_REDIRECT_URIS", "")
    assert client.post(MCP, base_url=BASE, json={}).status_code == 503
    monkeypatch.setitem(config, "MCP_OAUTH_REDIRECT_HOSTS", hosts)
    assert client.post(MCP, base_url=BASE, json={}).status_code == 401
    cid, tokens = grant(
        client,
        token,
        callback=callback,
        client_name="Example",
        display_client=urlsplit(callback).netloc,
    )
    assert rpc(client, tokens["access_token"], "list_courses").status_code == 200
    args = {"client_id": cid, "redirect_uri": other, "response_type": "code"}
    denied = client.get(MCP + "/oauth/authorize", base_url=BASE, query_string=args)
    assert denied.status_code == 400
    assert denied.location is None
    assert (
        client.post(
            MCP + "/oauth/register",
            base_url=BASE,
            json={
                "client_name": "Example",
                "redirect_uris": [other],
            },
        ).status_code
        == 201
    )

    # Keep the service on while withdrawing the original callback policy.
    monkeypatch.setitem(config, "MCP_OAUTH_REDIRECT_URIS", CALLBACK)
    monkeypatch.setitem(config, "MCP_OAUTH_REDIRECT_HOSTS", "")
    assert rpc(client, tokens["access_token"], "list_courses").status_code == 401
    assert (
        client.post(
            MCP + "/oauth/token",
            base_url=BASE,
            data={
                "client_id": cid,
                "grant_type": "refresh_token",
                "resource": BASE + MCP,
                "refresh_token": tokens["refresh_token"],
            },
        ).status_code
        == 400
    )


def test_callback_options_reject_untrusted_hosts_and_non_loopback_http(
    connected_site: ConnectedSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, _ = connected_site
    config = client.application.config

    def register(uri: str) -> TestResponse:
        return client.post(
            MCP + "/oauth/register", base_url=BASE, json={"redirect_uris": [uri]}
        )

    for uri in ("http://127.0.0.1:60123/cb", "https://login.example.test/cb"):
        assert register(uri).status_code == 400
    ipv4 = "http://127.0.0.1:60123/cb"
    ipv6 = "http://[::1]:60123/cb"
    monkeypatch.setitem(config, "MCP_OAUTH_REDIRECT_URIS", ipv4)
    assert register(ipv4).status_code == 201
    assert register("http://127.0.0.1:60124/cb").status_code == 400
    monkeypatch.setitem(config, "MCP_OAUTH_REDIRECT_URIS", CALLBACK)
    monkeypatch.setitem(config, "MCP_OAUTH_REDIRECT_HOSTS", "127.0.0.1")
    assert register(ipv6).status_code == 400
    monkeypatch.setitem(config, "MCP_OAUTH_REDIRECT_HOSTS", "[::1]")
    assert register(ipv4).status_code == 400
    monkeypatch.setitem(
        config,
        "MCP_OAUTH_REDIRECT_HOSTS",
        "login.example.test, *.apps.test, 127.0.0.1, [::1]",
    )
    for uri in (
        ipv4,
        ipv6,
        "https://demo.apps.test/cb",
        "https://demo.apps.test/retour-école",
    ):
        assert register(uri).status_code == 201
    for uri in (
        "https://demo.apps.test/\ud800",
        "https://apps.test/cb",
        "https://otherapps.test/cb",
        "https://a.apps.test.other.test/cb",
        "https://a.login.example.test/cb",
        "https://*.apps.test/cb",
        "https://a..apps.test/cb",
        "https://a.apps.test./cb",
        "https://@login.example.test/cb",
        "https://user@login.example.test/cb",
        "https://a.apps.test:8443/cb",
        "https://a.apps.test:/cb",
        "https://a.apps.test/cb#fragment",
        "https://a.apps.test/cb?state=1",
        "https://sub.workbuddy.cn/cb",
        "http://login.example.test/cb",
        "http://localhost:5000/cb",
        "http://127.0.0.1.other.test:8000/cb",
        "https://127.0.0.1/cb",
        "https://[::1]:443/cb",
        "http://127.0.0.1/cb",
        "http://127.0.0.1:00123/cb",
        "http://[::1]other:123/cb",
        "http://[::1]:0/cb",
        "http://127.0.0.1:65536/cb",
        "http://192.168.0.1:8000/cb",
        "workbuddy://workbuddy/mcp/example/oauth/callback",
    ):
        response = register(uri)
        assert response.status_code == 400, uri
        assert response.json == {"error": "invalid_redirect_uri"}


def test_callback_removed_while_consent_is_pending(
    connected_site: ConnectedSite,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _, token = connected_site
    config = client.application.config
    callback = "https://login.example.test/cb"
    monkeypatch.setitem(config, "MCP_OAUTH_REDIRECT_HOSTS", "login.example.test")
    reg = client.post(
        MCP + "/oauth/register", base_url=BASE, json={"redirect_uris": [callback]}
    )
    assert reg.status_code == 201
    auth = client.get(
        MCP + "/oauth/authorize",
        base_url=BASE,
        query_string={
            "client_id": reg.json["client_id"],
            "redirect_uri": callback,
            "resource": BASE + MCP,
            "response_type": "code",
            "code_challenge_method": "S256",
            "code_challenge": "a" * 43,
        },
    )
    ticket = parse_qs(urlsplit(auth.location).query)["request"][0]
    monkeypatch.setitem(config, "MCP_OAUTH_REDIRECT_HOSTS", "")
    result = client.post(
        MCP + "/oauth/consent?request=" + ticket,
        base_url=BASE,
        json={"approve": True},
        headers={"Token": token, "Origin": BASE},
    )
    assert result.status_code == 400
    assert "redirect_uri" not in result.json


def test_workbuddy_discovery_and_dynamic_callback(
    connected_site: ConnectedSite, app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, token = connected_site
    monkeypatch.setitem(app.config, "HOST_URL", "https://legacy.example")
    monkeypatch.setitem(app.config, "MCP_PUBLIC_ORIGIN", BASE)
    monkeypatch.setitem(app.config, "MCP_OAUTH_REDIRECT_URIS", "")
    monkeypatch.setitem(
        app.config,
        "MCP_OAUTH_REDIRECT_HOSTS",
        "*.workbuddy.cn,copilot.tencent.com",
    )
    challenge = client.post(MCP, base_url=BASE, json={})
    assert challenge.status_code == 401
    metadata_url = challenge.headers["WWW-Authenticate"].split('"')[1]
    resource = client.get(urlsplit(metadata_url).path, base_url=BASE).json
    assert resource["resource"] == BASE + MCP
    path = urlsplit(resource["authorization_servers"][0]).path
    issuer = client.get(path + "/.well-known/openid-configuration", base_url=BASE).json
    assert issuer["issuer"] == resource["authorization_servers"][0]
    assert (
        client.get("/.well-known/oauth-authorization-server" + path, base_url=BASE).json
        == issuer
    )

    callback = "https://sub.cloud.workbuddy.cn/oauth/callback"
    for name, uri in [
        ("CodeBuddy", callback + "?code=&state="),
        ("CodeBuddy", "https://workbuddy.cn.other.test/oauth/callback"),
        ("CodeBuddy", "https://sub.workbuddy.cn:444/oauth/callback"),
        ("CodeBuddy", "http://sub.workbuddy.cn/oauth/callback"),
    ]:
        response = client.post(
            MCP + "/oauth/register",
            base_url=BASE,
            json={"client_name": name, "redirect_uris": [uri]},
        )
        assert response.status_code == 400

    for name in ("WorkBuddy Connector", "Other client"):
        _, tokens = grant(
            client,
            token,
            callback=callback,
            client_name=name,
            display_client="sub.cloud.workbuddy.cn",
        )
        assert rpc(client, tokens["access_token"], "list_courses").status_code == 200


def test_workbuddy_desktop_requires_an_exact_configured_callback(
    connected_site: ConnectedSite, app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, token = connected_site
    callback = "workbuddy://workbuddy/mcp/custom-mcp%3Aai-shifu/oauth/callback"
    client_name = "WorkBuddy Connector"

    def register(uri: str, name: str) -> TestResponse:
        return client.post(
            MCP + "/oauth/register",
            base_url=BASE,
            json={"redirect_uris": [uri], "client_name": name},
        )

    assert register(callback, client_name).status_code == 400
    monkeypatch.setitem(
        app.config,
        "MCP_OAUTH_REDIRECT_URIS",
        callback + ",other-app://workbuddy/mcp/custom-mcp%3Aai-shifu/oauth/callback",
    )
    for uri, name in [
        (callback, "Other Client"),
        (callback.replace("ai-shifu", "other"), client_name),
        (callback.replace("workbuddy://", "other-app://"), client_name),
    ]:
        denied = register(uri, name)
        assert denied.status_code == 400
        assert denied.json["error"] == "invalid_redirect_uri"

    _, tokens = grant(
        client,
        token,
        callback=callback,
        client_name=client_name,
        display_client="WorkBuddy",
    )
    assert rpc(client, tokens["access_token"], "list_courses").status_code == 200
