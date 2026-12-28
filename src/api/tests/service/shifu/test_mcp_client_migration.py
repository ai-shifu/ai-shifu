"""Exercise the offline upgrade of the previous release's MCP registrations."""

import hashlib
import json
from unittest.mock import Mock

import pytest
from flask import Flask
from flaskr.service.shifu.cli import register_shifu_commands
from flaskr.service.shifu.mcp import oauth
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import ResponseError

SITE = "https://school.test"
CALLBACK = "https://school.workbuddy.cn/return"
COMMAND = ["console", "shifu", "persist-mcp-clients"]


def _old_key(name: str, uris: list[str]) -> str:
    # Follow the previous release's registration and key formats independently.
    raw = json.dumps([name, sorted(set(uris))]).encode()
    client = hashlib.sha256(raw).hexdigest()
    digest = hashlib.sha256(client.encode()).hexdigest()
    return f"{SITE}/api/mcp:client:{digest}"


@pytest.fixture
def console() -> Flask:
    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        SECRET_KEY="isolated-test-site",
        MCP_PUBLIC_ORIGIN=SITE,
        MCP_OAUTH_WORKBUDDY_REDIRECT_HOSTS="*.workbuddy.cn",
        MCP_OAUTH_REDIRECT_URIS="https://example.test/callback",
    )
    register_shifu_commands(app.cli.group("console")(lambda: None), app)
    return app


@pytest.mark.parametrize(
    ("callback", "host_rule"),
    [
        (CALLBACK, "*.workbuddy.cn"),
        ("https://school.workbuddy.cn./return", "school.workbuddy.cn."),
    ],
)
def test_only_live_legacy_registrations_lose_their_expiry(
    console: Flask,
    mock_redis_client: object,
    monkeypatch: pytest.MonkeyPatch,
    callback: str,
    host_rule: str,
) -> None:
    console.config["MCP_OAUTH_WORKBUDDY_REDIRECT_HOSTS"] = host_rule
    cache = mock_redis_client
    name = "WorkBuddy Connector"
    uris = [callback, "https://retired.test/return"]
    key = _old_key(name, uris)
    value = json.dumps({"name": name, "uris": uris})
    ordinary = ["https://example.test/callback"]
    other = _old_key("", ordinary)
    cache.setex(key, 600, value)
    cache.setex(other, 600, json.dumps({"name": "", "uris": ordinary}))
    # A new signed client mirror has the same value under a different key.
    signed = oauth._signed_client_id(console, name, uris)
    untouched = {
        oauth._key(console, "client", signed): value,
        key.replace(SITE, "https://other.test"): value,
        key.replace(":client:", ":refresh:"): value,
        _old_key("invalid", uris): "{",
        _old_key("malformed", uris): '{"uris":[{}],"name":"malformed"}',
        _old_key("unapproved", [callback]): json.dumps(
            {"name": "unapproved", "uris": [callback]}
        ),
    }
    for candidate, contents in untouched.items():
        cache.setex(candidate, 600, contents)
    wrong_type = _old_key("wrong-type", uris)
    gone = _old_key("expired", uris)
    keys = [k.encode() for k in (key, other, *untouched, wrong_type, gone)]
    scan = Mock(return_value=keys)
    monkeypatch.setattr(cache, "scan_iter", scan, raising=False)
    read = cache.get

    def get(candidate: str) -> object:
        if candidate == wrong_type:
            message = "WRONGTYPE Operation against a key"
            raise ResponseError(message)
        return read(candidate)

    monkeypatch.setattr(cache, "get", get)
    runner = console.test_cli_runner()
    for args, eligible, persisted in [
        (["--dry-run"], 2, 0),
        ([], 2, 2),
        ([], 0, 0),
    ]:
        result = runner.invoke(args=[*COMMAND, *args])
        assert result.exit_code == 0, result.output
        assert scan.call_args.kwargs["match"] == f"{SITE}/api/mcp:client:*"
        assert json.loads(result.output) == {
            "scanned": len(keys),
            "eligible": eligible,
            "persisted": persisted,
        }
        assert cache.get(key) == value.encode()
        for candidate in (key, other):
            if args:
                assert cache.ttl(candidate) >= 0
            else:
                assert cache.ttl(candidate) == -1
        for candidate in untouched:
            assert cache.ttl(candidate) >= 0
        assert cache.get(gone) is None


def test_cli_reports_cache_failure_without_exposing_details(
    console: Flask, mock_redis_client: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        mock_redis_client,
        "scan_iter",
        Mock(side_effect=RedisConnectionError("sensitive detail")),
        raising=False,
    )
    result = console.test_cli_runner().invoke(args=COMMAND)
    assert result.exit_code == 1
    assert "sensitive detail" not in result.output
    assert "Redis" in result.output
