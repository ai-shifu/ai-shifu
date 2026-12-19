"""Exercise Live credential admission against an isolated real Redis server."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from flask import Flask
from flaskr import dao
from flaskr.service.learn import live_follow_up_admission as admission
from flaskr.service.learn import live_follow_up_capacity as capacity
from flaskr.service.learn.live_transport import LiveAdmissionMode
from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

if TYPE_CHECKING:
    from collections.abc import Iterator
    from typing import BinaryIO


class RedisHarness:
    """Own one disposable Redis process, socket, and database for a test."""

    def __init__(self, binary: str, directory: Path) -> None:
        """Keep all process state inside the explicitly created directory."""
        self.binary = binary
        self.directory = directory
        self.socket = directory / "redis.sock"
        self.log_path = directory / "redis.log"
        self.process: subprocess.Popen[bytes] | None = None
        self.log: BinaryIO | None = None
        self.client = Redis(
            unix_socket_path=str(self.socket),
            socket_timeout=2,
            socket_connect_timeout=2,
            decode_responses=True,
        )

    def start(self) -> None:
        self.log = self.log_path.open("ab")
        self.process = subprocess.Popen(
            [
                self.binary,
                "--port",
                "0",
                "--unixsocket",
                str(self.socket),
                "--unixsocketperm",
                "700",
                "--save",
                "",
                "--appendonly",
                "no",
                "--maxmemory-policy",
                "noeviction",
                "--dir",
                str(self.directory),
            ],
            stdout=self.log,
            stderr=subprocess.STDOUT,
        )
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                pytest.fail(f"Isolated Redis exited: {self.log_path.read_text()}")
            try:
                if self.client.ping():
                    return
            except RedisConnectionError:
                time.sleep(0.01)
        pytest.fail(f"Isolated Redis did not start: {self.log_path.read_text()}")

    def stop(self) -> None:
        self.client.connection_pool.disconnect()
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        if self.log is not None:
            self.log.close()
            self.log = None


@pytest.fixture
def real_redis() -> Iterator[RedisHarness]:
    configured = os.environ.get("GEMINI_LIVE_TEST_REDIS_SERVER")
    binary = configured or shutil.which("redis-server")
    if not binary:
        if os.environ.get("GEMINI_LIVE_REQUIRE_REAL_REDIS") == "1":
            pytest.fail("Real Redis is required for Live admission tests")
        pytest.skip("Set GEMINI_LIVE_TEST_REDIS_SERVER or install redis-server")
    # Keep Unix socket paths short enough for both macOS and Linux.
    with tempfile.TemporaryDirectory(prefix="live-admission-", dir="/tmp") as temporary:
        harness = RedisHarness(binary, Path(temporary))
        try:
            harness.start()
            yield harness
        finally:
            harness.stop()


@pytest.fixture
def admission_app(real_redis: RedisHarness, monkeypatch: pytest.MonkeyPatch) -> Flask:
    application = Flask(__name__)
    application.config["REDIS_KEY_PREFIX"] = "live-admission-test:"
    monkeypatch.setattr(dao._redis_state, "client", real_redis.client)
    return application


def test_real_redis_lua_exposes_instance_generation_and_eviction_policy(
    real_redis: RedisHarness,
) -> None:
    result = real_redis.client.eval(
        """
        local server = redis.call('INFO', 'server')
        local memory = redis.call('INFO', 'memory')
        return {
            string.match(server, 'run_id:([^\\r\\n]+)'),
            string.match(memory, 'maxmemory_policy:([^\\r\\n]+)')
        }
        """,
        0,
    )
    assert result == [real_redis.client.info("server")["run_id"], "noeviction"]


def test_real_redis_restart_changes_instance_generation(
    real_redis: RedisHarness,
) -> None:
    original = real_redis.client.info("server")["run_id"]
    real_redis.stop()
    real_redis.start()
    assert real_redis.client.info("server")["run_id"] != original


def test_startup_readiness_initializes_once_without_reserving_credentials(
    admission_app: Flask,
    real_redis: RedisHarness,
) -> None:
    admission_app.config["GEMINI_LIVE_ENABLED"] = True
    client = real_redis.client
    first = admission.live_follow_up_readiness(admission_app)
    assert first == {"status": "warming", "retry_after_ms": 30000}
    keys = client.keys("*")
    assert len(keys) == 1
    marker = client.get(keys[0])
    with ThreadPoolExecutor(max_workers=6) as executor:
        results = list(
            executor.map(
                lambda _: admission.live_follow_up_readiness(admission_app), range(12)
            )
        )
    assert all(value == first for value in results)
    assert client.get(keys[0]) == marker
    assert client.keys("*") == keys
    # Simulate elapsed Redis time without sleeping through the recovery window.
    value = json.loads(marker)
    value["safe_after_ms"] = _now_ms(client) - 1
    client.set(keys[0], json.dumps(value))
    assert admission.live_follow_up_readiness(admission_app) == {"status": "ready"}
    assert _begin(admission_app, _request(client)).lease is not None


@pytest.mark.parametrize("policy", ["noeviction", "volatile-lru", "allkeys-lru"])
def test_readiness_accepts_eviction_policy_but_preserves_restart_guard(
    admission_app: Flask,
    real_redis: RedisHarness,
    policy: str,
) -> None:
    admission_app.config["GEMINI_LIVE_ENABLED"] = True
    client = real_redis.client
    client.config_set("maxmemory-policy", policy)
    assert admission.live_follow_up_readiness(admission_app)["status"] == "warming"
    key = client.keys("*")[0]
    marker = json.loads(client.get(key))
    marker["safe_after_ms"] = 0
    client.set(key, json.dumps(marker))
    assert admission.live_follow_up_readiness(admission_app)["status"] == "ready"
    assert _begin(admission_app, _request(client)).lease is not None
    real_redis.stop()
    real_redis.start()
    client.set(key, json.dumps(marker))
    assert admission.live_follow_up_readiness(admission_app)["status"] == "warming"
    assert json.loads(client.get(key))["generation"] != marker["generation"]


def test_disabled_or_missing_redis_does_not_block_startup(
    admission_app: Flask,
    real_redis: RedisHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert admission.live_follow_up_readiness(admission_app) == {"status": "disabled"}
    assert real_redis.client.dbsize() == 0
    admission_app.config["GEMINI_LIVE_ENABLED"] = True
    monkeypatch.setattr(dao._redis_state, "client", None)
    assert admission.live_follow_up_readiness(admission_app) == {
        "status": "unavailable",
        "retry_after_ms": 30000,
    }


def test_readiness_uses_bounded_isolated_socket_timeouts(
    admission_app: Flask,
    real_redis: RedisHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pool_class = admission.ConnectionPool
    created = []

    def pool(**kwargs: object) -> object:
        created.append(kwargs)
        return pool_class(**kwargs)

    monkeypatch.setattr(admission, "ConnectionPool", pool)
    assert (
        admission.live_follow_up_readiness(admission_app, enabled=True)["status"]
        == "warming"
    )
    assert created[0]["socket_connect_timeout"] == 1
    assert created[0]["socket_timeout"] == 1
    assert created[0]["retry_on_error"] == []
    assert real_redis.client.connection_pool.connection_kwargs["socket_timeout"] == 2


def _now_ms(client: Redis) -> int:
    seconds, micros = client.time()
    return seconds * 1000 + micros // 1000


def _request_id(timestamp_ms: int) -> str:
    random = uuid.uuid4().int
    value = (
        (timestamp_ms << 80)
        | (7 << 76)
        | (((random >> 64) & 0xFFF) << 64)
        | (2 << 62)
        | (random & ((1 << 62) - 1))
    )
    return str(uuid.UUID(int=value))


def _request(client: Redis, **changes: object) -> admission.AdmissionRequest:
    request = admission.AdmissionRequest(
        request_bid=_request_id(_now_ms(client)),
        user_bid="user-1",
        origin="https://learning.example",
        shifu_bid="course-1",
        outline_bid="outline-1",
        anchor_element_bid="anchor-1",
        preview_mode=False,
        learning_mode="listen",
        surface="listen_panel",
    )
    return replace(request, **changes)


def _begin(
    application: Flask,
    request: admission.AdmissionRequest,
    *,
    worker: str = "worker-1",
    rotation: bool = True,
    legacy: bool = False,
) -> admission.AdmissionResult:
    return admission.begin_admission(
        application,
        request,
        session_bid=uuid.uuid4().hex,
        rotation_enabled=rotation,
        legacy=legacy,
        worker_id=worker,
    )


def _keys(
    application: Flask,
    request: admission.AdmissionRequest,
    result: admission.AdmissionResult | None = None,
    *,
    worker: str = "worker-1",
) -> tuple[str, ...]:
    return admission._keys(
        application,
        request,
        worker_id=worker,
        session_bid=str(result.data["session_bid"]) if result else "fixture-session",
    )


def _seed_legacy_lease(
    application: Flask,
    client: Redis,
    *,
    user_bid: str,
    worker_id: str,
) -> None:
    """Persist a lease in the retired pre-V2 layout that admission still honors."""
    lease_id = uuid.uuid4().hex
    expiry_ms = _now_ms(client) + 900_000
    global_key, worker_key, user_key = capacity._lease_keys(
        application, user_bid=user_bid, worker_id=worker_id
    )
    client.zadd(global_key, {lease_id: expiry_ms / 1000})
    client.zadd(worker_key, {lease_id: expiry_ms / 1000})
    client.set(user_key, lease_id, pxat=expiry_ms)


def _read_json(client: Redis, key: str) -> dict[str, object]:
    raw = client.get(key)
    assert raw is not None
    return json.loads(raw)


def _successor(
    client: Redis,
    request: admission.AdmissionRequest,
    result: admission.AdmissionResult,
    **changes: object,
) -> admission.AdmissionRequest:
    return replace(
        request,
        request_bid=_request_id(_now_ms(client)),
        replace_session_bid=str(result.data["session_bid"]),
        expected_admission_revision=str(result.data["admission_revision"]),
        **changes,
    )


def _complete(
    application: Flask,
    request: admission.AdmissionRequest,
    result: admission.AdmissionResult,
) -> None:
    assert result.lease is not None
    assert admission.complete_admission(
        application, request, result, session_payload='{"fixture_binding": true}'
    )


def _retire(
    application: Flask,
    request: admission.AdmissionRequest,
    result: admission.AdmissionResult,
    *,
    last_committed_index: int = 1,
) -> None:
    admission.retire_admission(
        application,
        request,
        session_bid=str(result.data["session_bid"]),
        admission_revision=str(result.data["admission_revision"]),
        expires_at_ms=result.issued_at_ms + 900_000,
        last_committed_index=last_committed_index,
    )


@pytest.fixture
def ready_app(admission_app: Flask, real_redis: RedisHarness) -> Flask:
    request = _request(real_redis.client)
    result = _begin(admission_app, request)
    assert result.data["error_code"] == "admission_unavailable"
    marker_key = _keys(admission_app, request)[7]
    marker = _read_json(real_redis.client, marker_key)
    marker["safe_after_ms"] = 0
    real_redis.client.set(marker_key, json.dumps(marker))
    return admission_app


def test_missing_accounting_marker_quarantines_before_any_reservation(
    admission_app: Flask,
    real_redis: RedisHarness,
) -> None:
    request = _request(real_redis.client)
    result = _begin(admission_app, request)
    assert result.lease is None
    assert result.data["error_code"] == "admission_unavailable"
    assert 899_000 <= result.data["retry_after_ms"] <= 900_000
    keys = _keys(admission_app, request)
    assert real_redis.client.exists(*keys[:7]) == 0
    marker = _read_json(real_redis.client, keys[7])
    assert marker["generation"] == real_redis.client.info("server")["run_id"]


def test_reservation_uses_redis_time_and_exact_credential_deadline(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    request = _request(client)
    before = _now_ms(client)
    result = _begin(ready_app, request)
    after = _now_ms(client)
    assert result.lease is not None
    assert before <= result.issued_at_ms <= after
    assert result.deadline_ms == result.issued_at_ms + 15_000
    keys = _keys(ready_app, request, result)
    assert client.zscore(keys[11], keys[3]) == result.deadline_ms
    for key in keys[:3]:
        assert (
            client.zscore(key, result.lease.lease_id)
            == (result.issued_at_ms + 900_000) / 1000
        )
    assert (
        result.issued_at_ms + 900_000
        <= client.pexpiretime(keys[1])
        <= result.issued_at_ms + 900_001
    )
    assert 1_199_000 <= client.pttl(keys[4]) <= 1_200_000
    assert client.get(keys[9]) is None
    _complete(ready_app, request, result)
    assert client.get(keys[9]) == '{"fixture_binding": true}'


@pytest.mark.parametrize("existing_remaining_ms", [1_000, 1_200_000])
def test_worker_ledger_expiry_preserves_the_latest_lease(
    ready_app: Flask,
    real_redis: RedisHarness,
    existing_remaining_ms: int,
) -> None:
    client = real_redis.client
    request = _request(client)
    worker_key = _keys(ready_app, request)[1]
    existing_expiry = _now_ms(client) + existing_remaining_ms
    client.zadd(worker_key, {"previous-credential": existing_expiry / 1000})
    client.pexpireat(worker_key, existing_expiry)
    result = _begin(ready_app, request)
    assert result.lease is not None
    latest_score = max(
        score for _, score in client.zrange(worker_key, 0, -1, withscores=True)
    )
    expiry = client.pexpiretime(worker_key)
    assert latest_score * 1000 <= expiry <= latest_score * 1000 + 1
    assert client.zcard(worker_key) == 2
    # Rolling back the undisclosed newcomer must not delete an older credential.
    admission.fail_admission(ready_app, request, result, undisclosed=True)
    assert client.zscore(worker_key, result.lease.lease_id) is None
    assert client.zscore(worker_key, "previous-credential") == existing_expiry / 1000


def test_retired_worker_ledger_expires_without_another_admission(
    ready_app: Flask,
    real_redis: RedisHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = real_redis.client
    request = _request(client)
    # Shorten only the fixture credential lifetime; exercise real Redis TTL
    # expiration without a 15-minute test or another admission to prune the set.
    monkeypatch.setattr(admission, "LIVE_FOLLOW_UP_SESSION_MS", 100)
    result = _begin(ready_app, request, worker="retired-worker")
    assert result.lease is not None
    lease = result.lease
    worker_key = _keys(ready_app, request, worker="retired-worker")[1]
    assert client.zscore(worker_key, lease.lease_id) is not None
    assert 0 < client.pttl(worker_key) <= 101
    time.sleep(0.15)
    assert not client.exists(worker_key)


def test_exact_idempotent_duplicate_returns_metadata_without_new_risk_or_rate(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    request = _request(client)
    first = _begin(ready_app, request)
    second = _begin(ready_app, request, worker="another-worker")
    assert second.lease is None
    assert second.data == first.data
    _complete(ready_app, request, first)
    third = _begin(ready_app, request)
    assert third.lease is None
    assert third.data["operation_status"] == "issued"
    assert third.data["session_bid"] == first.data["session_bid"]
    assert set(third.data) == {
        "request_bid",
        "operation_status",
        "session_bid",
        "admission_revision",
        "ownership_current",
        "rotation_enabled",
    }
    keys = _keys(ready_app, request, first)
    assert [client.zcard(keys[index]) for index in (0, 1, 2, 5, 6)] == [1] * 5


@pytest.mark.parametrize(
    "changes",
    [
        {"origin": "https://another.example"},
        {"shifu_bid": "another-course"},
        {"outline_bid": "another-outline"},
        {"anchor_element_bid": "another-anchor"},
        {"preview_mode": True},
        {"learning_mode": "read"},
        {"expected_admission_revision": "mutated-revision"},
    ],
)
def test_same_request_id_rejects_mutated_immutable_binding(
    ready_app: Flask,
    real_redis: RedisHarness,
    changes: dict[str, object],
) -> None:
    request = _request(real_redis.client)
    _begin(ready_app, request)
    result = _begin(ready_app, replace(request, **changes))
    assert result.lease is None
    assert result.data["error_code"] == "operation_conflict"


def test_concurrent_initial_requests_have_one_logical_owner(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    # All courses and providers compete for the same account-wide owner.
    requests = [
        _request(real_redis.client, shifu_bid=f"course-{index % 2}")
        for index in range(12)
    ]
    with ThreadPoolExecutor(max_workers=12) as workers:
        results = list(
            workers.map(lambda request: _begin(ready_app, request), requests)
        )
    assert sum(result.lease is not None for result in results) == 1
    assert all(
        result.lease is not None or result.data["error_code"] == "ownership_conflict"
        for result in results
    )


def test_concurrent_predecessor_cas_has_one_winner_across_workers(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    original = _request(client)
    first = _begin(ready_app, original)
    _complete(ready_app, original, first)
    requests = [_successor(client, original, first) for _ in range(10)]
    with ThreadPoolExecutor(max_workers=10) as workers:
        results = list(
            workers.map(
                lambda pair: _begin(ready_app, pair[1], worker=f"worker-{pair[0]}"),
                enumerate(requests),
            )
        )
    assert sum(result.lease is not None for result in results) == 1
    assert all(
        result.lease is not None or result.data["error_code"] == "ownership_conflict"
        for result in results
    )
    assert client.zcard(_keys(ready_app, original, first)[0]) == 2


def test_refresh_discovers_and_cas_takes_over_without_old_page_state(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    original = _request(client)
    first = _begin(ready_app, original)
    _complete(ready_app, original, first)
    owner = admission.discover_admission_owner(
        ready_app,
        user_bid=original.user_bid,
        origin=original.origin,
        rotation_enabled=True,
    )
    assert set(owner) == {"operation_status", "admission_revision", "rotation_enabled"}
    assert owner["operation_status"] == "issued"
    requests = [
        replace(
            _request(client),
            takeover=True,
            expected_admission_revision=owner["admission_revision"],
        )
        for _ in range(5)
    ]
    with ThreadPoolExecutor(max_workers=5) as workers:
        results = list(
            workers.map(lambda request: _begin(ready_app, request), requests)
        )
    assert sum(result.lease is not None for result in results) == 1
    keys = _keys(ready_app, original, first)
    assert client.zcard(keys[0]) == 2
    assert client.zcard(keys[11]) == 1
    _retire(ready_app, original, first)
    assert client.zcard(keys[11]) == 1
    assert client.zcard(keys[0]) == 2


def test_eight_credentials_per_user_remain_counted_after_retirement(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    request = _request(client)
    first = None
    for index in range(8):
        # Isolate outstanding-token risk from the independently tested minute window.
        client.delete(_keys(ready_app, request)[5])
        result = _begin(ready_app, request, worker=f"worker-{index}")
        _complete(ready_app, request, result)
        _retire(ready_app, request, result)
        first = first or result
        request = _successor(client, request, result)
    rejected = _begin(ready_app, request, worker="worker-new")
    assert rejected.lease is None
    assert rejected.data["error_code"] == "capacity_exceeded"
    assert 899_000 <= rejected.data["retry_after_ms"] <= 900_000
    assert first is not None
    assert client.zcard(_keys(ready_app, request, first)[2]) == 8


def test_global_owner_slots_are_replaced_not_added_and_risk_limit_is_96(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    requests = [_request(client, user_bid=f"owner-{index}") for index in range(24)]
    results = [_begin(ready_app, request) for request in requests]
    for request, result in zip(requests, results, strict=True):
        _complete(ready_app, request, result)
    keys = _keys(ready_app, requests[0], results[0])
    client.delete(keys[6])  # Isolate logical capacity from the minute-rate limit.
    assert _begin(ready_app, _request(client)).data["error_code"] == "capacity_exceeded"
    successor = _successor(client, requests[0], results[0])
    assert _begin(ready_app, successor).lease is not None
    assert client.zcard(keys[11]) == 24
    assert client.zcard(keys[0]) == 25
    client.zadd(
        keys[0],
        {
            f"outstanding-{index}": (_now_ms(client) + 900000) / 1000
            for index in range(71)
        },
    )
    successor = _successor(client, requests[1], results[1])
    assert _begin(ready_app, successor).data["error_code"] == "capacity_exceeded"
    assert client.zcard(keys[0]) == 96


def test_abandoned_owner_slots_expire_without_releasing_credential_risk(
    ready_app: Flask,
    real_redis: RedisHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = real_redis.client
    requests = [_request(client, user_bid=f"abandoned-{index}") for index in range(24)]
    results = [_begin(ready_app, request) for request in requests]
    keys = _keys(ready_app, requests[0], results[0])
    for request, result in zip(requests, results, strict=True):
        owner_keys = _keys(ready_app, request, result)
        assert client.zscore(keys[11], owner_keys[3]) == result.deadline_ms
    # Advance only the atomic script's clock, keeping real Redis risk records.
    monkeypatch.setattr(
        admission,
        "_ADMISSION_SCRIPT",
        admission._ADMISSION_SCRIPT.replace(
            "local function read(key)", "now = now + 16000\nlocal function read(key)"
        ),
    )
    client.delete(keys[6])  # The global rate limit is independent of owner expiry.
    successor = _request(client, user_bid="healthy-successor")
    result = _begin(ready_app, successor)
    assert result.lease is not None
    assert client.zcard(keys[11]) == 1
    assert client.zcard(keys[0]) == 25
    _complete(ready_app, successor, result)
    successor_keys = _keys(ready_app, successor, result)
    assert client.zscore(keys[11], successor_keys[3]) == result.issued_at_ms + 900000
    for request, abandoned in zip(requests, results, strict=True):
        risk_keys = _keys(ready_app, request, abandoned)
        assert client.zscore(risk_keys[2], abandoned.lease.lease_id) is not None


def test_owner_discovery_is_origin_bound_and_non_mutating(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    request = _request(client)
    result = _begin(ready_app, request)
    owner = admission.discover_admission_owner(
        ready_app,
        user_bid=request.user_bid,
        origin=request.origin,
        rotation_enabled=True,
    )
    assert owner["operation_status"] == "pending"
    assert owner["retry_after_ms"] <= 500
    rejected = admission.discover_admission_owner(
        ready_app,
        user_bid=request.user_bid,
        origin="https://other.invalid",
        rotation_enabled=True,
    )
    assert rejected["error_code"] == "ownership_conflict"
    assert "admission_revision" not in rejected
    other = admission.discover_admission_owner(
        ready_app, user_bid="other-user", origin=request.origin, rotation_enabled=True
    )
    assert other["operation_status"] == "missing"
    assert client.zcard(_keys(ready_app, request, result)[0]) == 1


def test_takeover_waits_pending_deadline_and_cannot_bypass_rotation_off(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    request = _request(client)
    result = _begin(ready_app, request)
    takeover = replace(
        _request(client),
        takeover=True,
        expected_admission_revision=result.data["admission_revision"],
    )
    assert _begin(ready_app, takeover).data["error_code"] == "pending"
    assert (
        _begin(ready_app, takeover, rotation=False).data["error_code"]
        == "admission_unavailable"
    )
    keys = _keys(ready_app, request, result)
    head = _read_json(client, keys[3])
    head["deadline_ms"] = _now_ms(client) - 1
    client.set(keys[3], json.dumps(head), keepttl=True)
    newer = _begin(ready_app, takeover)
    assert newer.lease is not None
    assert (
        admission.complete_admission(ready_app, request, result, session_payload="{}")
        is False
    )
    assert client.zcard(keys[0]) == 2


def test_rotation_has_no_media_worker_quota(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    for index in range(6):
        assert _begin(ready_app, _request(client, user_bid=f"user-{index}")).lease
    admitted = _begin(ready_app, _request(client, user_bid="overflow-user"))
    assert admitted.lease is not None


def test_global_limit_is_twenty_four_outstanding_credentials(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    for index in range(24):
        result = _begin(
            ready_app,
            _request(client, user_bid=f"user-{index}"),
            worker=f"worker-{index // 6}",
        )
        assert result.lease is not None
    rejected = _begin(
        ready_app,
        _request(client, user_bid="overflow-user"),
        worker="new-worker",
    )
    assert rejected.lease is None
    assert rejected.data["error_code"] == "capacity_exceeded"


def test_undisclosed_failure_frees_only_its_risk_not_rolling_mint_rate(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    request = _request(client)
    first = _begin(ready_app, request)
    _complete(ready_app, request, first)
    second_request = _successor(client, request, first)
    second = _begin(ready_app, second_request)
    admission.fail_admission(ready_app, second_request, second, undisclosed=True)
    keys = _keys(ready_app, second_request, second)
    assert [client.zcard(keys[index]) for index in (0, 1, 2)] == [1, 1, 1]
    assert client.zscore(keys[0], first.lease.lease_id) is not None
    assert [client.zcard(keys[index]) for index in (5, 6)] == [2, 2]


@pytest.mark.parametrize("after_expired_owner", [False, True])
def test_rotation_disabled_retries_positively_undisclosed_failure(
    ready_app: Flask,
    real_redis: RedisHarness,
    *,
    after_expired_owner: bool,
) -> None:
    client = real_redis.client
    request = _request(client)
    if after_expired_owner:
        previous = _begin(ready_app, request, rotation=False)
        _complete(ready_app, request, previous)
        keys = _keys(ready_app, request, previous)
        expired_at = _now_ms(client) - 1
        for key in keys[:3]:
            client.zadd(key, {previous.lease.lease_id: expired_at / 1000})
        head = _read_json(client, keys[3])
        head["expires_at_ms"] = expired_at
        client.set(keys[3], json.dumps(head), keepttl=True)
        client.pexpireat(keys[8], expired_at)
        request = _successor(client, request, previous)

    failed = _begin(ready_app, request, rotation=False)
    assert failed.lease is not None
    admission.fail_admission(ready_app, request, failed, undisclosed=True)
    status = admission.admission_status(ready_app, request, rotation_enabled=False)
    assert status["operation_status"] == "failed"
    assert status["ownership_current"] is True
    keys = _keys(ready_app, request, failed)
    assert [client.zcard(key) for key in keys[:3]] == [0, 0, 0]
    assert _read_json(client, keys[3])["expires_at_ms"] > _now_ms(client)

    retried = _begin(ready_app, _successor(client, request, failed), rotation=False)
    assert retried.lease is not None
    assert [client.zcard(key) for key in keys[:3]] == [1, 1, 1]
    expected_attempts = 3 if after_expired_owner else 2
    assert client.zcard(keys[5]) == expected_attempts


def test_rotation_disabled_still_blocks_uncertain_failed_credential(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    request = _request(client)
    failed = _begin(ready_app, request, rotation=False)
    admission.fail_admission(ready_app, request, failed, undisclosed=False)
    retried = _begin(ready_app, _successor(client, request, failed), rotation=False)
    assert retried.lease is None
    assert retried.data["error_code"] == "capacity_exceeded"
    assert 899_000 <= retried.data["retry_after_ms"] <= 900_000
    keys = _keys(ready_app, request, failed)
    assert [client.zcard(keys[index]) for index in (0, 1, 2, 5)] == [1, 1, 1, 1]


def test_rotation_disabled_counts_other_live_risk_after_undisclosed_failure(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    original = _request(client)
    live = _begin(ready_app, original)
    _complete(ready_app, original, live)
    successor = _successor(client, original, live)
    failed = _begin(ready_app, successor)
    admission.fail_admission(ready_app, successor, failed, undisclosed=True)
    keys = _keys(ready_app, original, live)
    actual_risk_expiry = _now_ms(client) + 5_000
    for key in keys[:3]:
        client.zadd(key, {live.lease.lease_id: actual_risk_expiry / 1000})

    retried = _begin(ready_app, _successor(client, successor, failed), rotation=False)
    assert retried.lease is None
    assert retried.data["error_code"] == "capacity_exceeded"
    # Retry follows the remaining disclosed credential, not the retired failed
    # operation's original 15-minute deadline (whose risk was rolled back).
    assert 4_000 <= retried.data["retry_after_ms"] <= 5_000
    assert [client.zcard(keys[index]) for index in (0, 1, 2, 5)] == [1, 1, 1, 2]


def test_uncertain_issuance_keeps_risk_for_full_credential_lifetime(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    request = _request(real_redis.client)
    result = _begin(ready_app, request)
    admission.fail_admission(ready_app, request, result, undisclosed=False)
    keys = _keys(ready_app, request, result)
    assert [real_redis.client.zcard(keys[index]) for index in (0, 1, 2, 5, 6)] == [
        1
    ] * 5


@pytest.mark.parametrize("rotation", [False, True])
def test_user_rolling_rate_is_four_even_when_all_tokens_were_undisclosed(
    ready_app: Flask,
    real_redis: RedisHarness,
    *,
    rotation: bool,
) -> None:
    client = real_redis.client
    request = _request(client)
    for _ in range(4):
        result = _begin(ready_app, request, rotation=rotation)
        assert result.lease is not None
        admission.fail_admission(ready_app, request, result, undisclosed=True)
        request = _successor(client, request, result)
    rejected = _begin(ready_app, request, rotation=rotation)
    assert rejected.lease is None
    assert rejected.data["error_code"] == "capacity_exceeded"
    assert 59_000 <= rejected.data["retry_after_ms"] <= 60_000


def test_global_rolling_rate_is_twenty_four_across_users_and_workers(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    for index in range(24):
        request = _request(client, user_bid=f"user-{index}")
        result = _begin(ready_app, request, worker=f"worker-{index}")
        assert result.lease is not None
        admission.fail_admission(ready_app, request, result, undisclosed=True)
    rejected = _begin(
        ready_app, _request(client, user_bid="new-user"), worker="new-worker"
    )
    assert rejected.lease is None
    assert rejected.data["error_code"] == "capacity_exceeded"
    assert 59_000 <= rejected.data["retry_after_ms"] <= 60_000


def test_old_end_cannot_retire_successor_or_release_either_risk(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    original = _request(client)
    first = _begin(ready_app, original)
    _complete(ready_app, original, first)
    successor = _successor(client, original, first, anchor_element_bid="new-anchor")
    second = _begin(ready_app, successor)
    _complete(ready_app, successor, second)
    _retire(ready_app, original, first)
    assert admission.current_admission(
        ready_app,
        successor,
        session_bid=str(second.data["session_bid"]),
        admission_revision=str(second.data["admission_revision"]),
    )
    assert client.zcard(_keys(ready_app, original, first)[0]) == 2


def test_retired_pending_operation_cannot_be_resurrected_by_late_completion(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    request = _request(real_redis.client)
    result = _begin(ready_app, request)
    _retire(ready_app, request, result)
    assert (
        admission.complete_admission(
            ready_app,
            request,
            result,
            session_payload='{"late": true}',
        )
        is False
    )
    assert real_redis.client.get(_keys(ready_app, request, result)[9]) is None


def test_predecessor_replay_is_rejected_even_after_successor_also_ends(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    original = _request(client)
    first = _begin(ready_app, original)
    _complete(ready_app, original, first)
    _retire(ready_app, original, first)
    successor = _successor(client, original, first)
    second = _begin(ready_app, successor)
    _complete(ready_app, successor, second)
    _retire(ready_app, successor, second)
    replay = _begin(ready_app, _successor(client, original, first))
    assert replay.lease is None
    assert replay.data["error_code"] == "ownership_conflict"


@pytest.mark.parametrize("offset_ms", [-1_200_001, -120_001, 31_000])
def test_stale_or_future_request_id_never_reserves_or_recreates_tombstone(
    ready_app: Flask,
    real_redis: RedisHarness,
    offset_ms: int,
) -> None:
    client = real_redis.client
    request = _request(client, request_bid=_request_id(_now_ms(client) + offset_ms))
    result = _begin(ready_app, request)
    assert result.lease is None
    assert result.data["error_code"] == "stale_request"
    assert str(result.data["server_time"]).endswith("Z")
    keys = _keys(ready_app, request)
    assert client.exists(*keys[:7]) == 0


@pytest.mark.parametrize("offset_ms", [-119_000, 29_000])
def test_request_id_within_accepted_clock_window_can_reserve(
    ready_app: Flask,
    real_redis: RedisHarness,
    offset_ms: int,
) -> None:
    request = _request(
        real_redis.client,
        request_bid=_request_id(_now_ms(real_redis.client) + offset_ms),
    )
    assert _begin(ready_app, request).lease is not None


def test_expired_id_status_recovers_original_metadata_without_new_mint(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    request = _request(client)
    result = _begin(ready_app, request)
    _complete(ready_app, request, result)
    # Move the same completed fixture to an already-aged ID without waiting
    # two minutes. Its immutable target explicitly excludes request_bid.
    aged = replace(request, request_bid=_request_id(_now_ms(client) - 121_000))
    old_keys = _keys(ready_app, request, result)
    aged_keys = _keys(ready_app, aged, result)
    client.rename(old_keys[4], aged_keys[4])
    snapshot = {key: client.dump(key) for key in client.scan_iter()}
    status = admission.admission_status(ready_app, aged, rotation_enabled=True)
    assert status["operation_status"] == "issued"
    assert status["session_bid"] == result.data["session_bid"]
    assert status["ownership_current"] is True
    assert set(status) == {
        "request_bid",
        "operation_status",
        "session_bid",
        "admission_revision",
        "ownership_current",
        "rotation_enabled",
    }
    assert {key: client.dump(key) for key in client.scan_iter()} == snapshot


def test_missing_status_lookup_is_read_only_and_cannot_create_an_operation(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    request = _request(client)
    snapshot = {key: client.dump(key) for key in client.scan_iter()}
    status = admission.admission_status(ready_app, request, rotation_enabled=True)
    assert status == {
        "request_bid": request.request_bid,
        "operation_status": "missing",
        "ownership_current": False,
        "rotation_enabled": True,
    }
    assert {key: client.dump(key) for key in client.scan_iter()} == snapshot


def test_stale_operation_status_does_not_reveal_successor_identity(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    original = _request(client)
    first = _begin(ready_app, original)
    _complete(ready_app, original, first)
    successor = _successor(client, original, first)
    second = _begin(ready_app, successor)
    status = admission.admission_status(ready_app, original, rotation_enabled=True)
    assert status["ownership_current"] is False
    assert status["session_bid"] == first.data["session_bid"]
    assert str(second.data["session_bid"]) not in json.dumps(status)
    assert str(second.data["admission_revision"]) not in json.dumps(status)


def test_expired_pending_issuance_cannot_complete_but_explicit_successor_can_start(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    original = _request(client)
    first = _begin(ready_app, original)
    keys = _keys(ready_app, original, first)
    for index in (3, 4):
        record = _read_json(client, keys[index])
        record["deadline_ms"] = _now_ms(client) - 1
        client.set(keys[index], json.dumps(record), keepttl=True)
    status = admission.admission_status(ready_app, original, rotation_enabled=True)
    assert status["operation_status"] == "cancelled"
    assert (
        admission.complete_admission(
            ready_app,
            original,
            first,
            session_payload='{"late": true}',
        )
        is False
    )
    successor = _successor(client, original, first)
    second = _begin(ready_app, successor)
    assert second.lease is not None
    assert client.zcard(keys[0]) == 2


def test_still_pending_operation_rejects_distinct_successor_before_deadline(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    original = _request(real_redis.client)
    first = _begin(ready_app, original)
    second = _begin(ready_app, _successor(real_redis.client, original, first))
    assert second.lease is None
    assert second.data["error_code"] == "ownership_conflict"


def test_rotation_disabled_keeps_current_single_credential_contract(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    original = _request(real_redis.client)
    first = _begin(ready_app, original, rotation=False)
    _complete(ready_app, original, first)
    _retire(ready_app, original, first)
    second = _begin(
        ready_app,
        _successor(real_redis.client, original, first),
        rotation=False,
    )
    assert second.lease is None
    assert second.data["error_code"] == "capacity_exceeded"
    assert second.data["rotation_enabled"] is False


def test_rotation_disabled_still_counts_all_previously_issued_v2_risk(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    request = _request(client)
    for _ in range(3):
        result = _begin(ready_app, request)
        _complete(ready_app, request, result)
        request = _successor(client, request, result)
    keys = _keys(ready_app, request)
    rejected = _begin(ready_app, request, rotation=False)
    assert rejected.data["error_code"] == "capacity_exceeded"
    assert [client.zcard(keys[index]) for index in (0, 1, 2)] == [3] * 3


def test_old_client_cannot_use_rotation_to_bypass_single_credential_guard(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    original = _request(client)
    first = _begin(ready_app, original, legacy=True)
    _complete(ready_app, original, first)
    second = _begin(ready_app, _successor(client, original, first), legacy=True)
    assert second.lease is None
    assert second.data["error_code"] == "capacity_exceeded"


def test_existing_legacy_credential_blocks_v2_admission_for_same_user(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    request = _request(client)
    _seed_legacy_lease(
        ready_app, client, user_bid=request.user_bid, worker_id="legacy-worker"
    )
    result = _begin(ready_app, request)
    assert result.lease is None
    assert result.data["error_code"] == "capacity_exceeded"
    assert result.data["capacity_scopes"] == ["legacy_user_credential"]
    assert client.zcard(_keys(ready_app, request)[0]) == 1


def test_legacy_and_v2_share_existing_worker_and_global_risk_sets(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    for index in range(6):
        _seed_legacy_lease(
            ready_app,
            client,
            user_bid=f"legacy-user-{index}",
            worker_id="shared-worker",
        )
    result = _begin(ready_app, _request(client), worker="shared-worker", rotation=False)
    assert result.lease is None
    assert result.data["error_code"] == "capacity_exceeded"

    assert result.data["capacity_scopes"] == ["worker_credentials"]


def test_rolling_window_prunes_exactly_expired_attempts_before_admission(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    request = _request(client)
    keys = _keys(ready_app, request)
    expired_at = _now_ms(client) - 60_000
    client.zadd(
        keys[5], {f"past-user-attempt-{index}": expired_at for index in range(4)}
    )
    client.zadd(
        keys[6], {f"past-global-attempt-{index}": expired_at for index in range(24)}
    )
    result = _begin(ready_app, request)
    assert result.lease is not None
    assert client.zcard(keys[5]) == client.zcard(keys[6]) == 1


def test_busy_delay_accounts_for_every_blocking_risk_and_rate_quota(
    ready_app: Flask,
    real_redis: RedisHarness,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("INFO")
    client = real_redis.client
    request = _request(client)
    keys = _keys(ready_app, request)
    now = _now_ms(client)
    client.zadd(
        keys[0], {f"global-risk-{index}": (now + 90_000) / 1000 for index in range(96)}
    )
    client.zadd(
        keys[2], {f"user-risk-{index}": (now + 120_000) / 1000 for index in range(8)}
    )
    client.zadd(keys[5], {f"user-attempt-{index}": now for index in range(4)})
    result = _begin(ready_app, request)
    assert result.lease is None
    assert result.data["error_code"] == "capacity_exceeded"
    assert result.data["capacity_scopes"] == [
        "global_credentials",
        "user_credentials",
        "user_mint_rate",
    ]
    assert 119_000 <= result.data["retry_after_ms"] <= 120_000

    message = next(
        record.getMessage()
        for record in caplog.records
        if "Gemini Live capacity rejected" in record.getMessage()
    )
    for scope in result.data["capacity_scopes"]:
        assert scope in message
    assert str(result.data["retry_after_ms"]) in message
    assert request.user_bid not in message
    assert request.origin not in message


def test_retirement_receipt_survives_consumed_history_binding_and_keeps_cursor(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    request = _request(client)
    result = _begin(ready_app, request)
    _complete(ready_app, request, result)
    keys = _keys(ready_app, request, result)
    _retire(ready_app, request, result, last_committed_index=8)
    client.delete(keys[9])
    _retire(ready_app, request, result, last_committed_index=3)
    receipt = _read_json(client, keys[10])
    assert receipt["last_committed_index"] == 8
    assert receipt["session_bid"] == result.data["session_bid"]
    assert (
        client.pttl(keys[10]) >= result.issued_at_ms + 1_200_000 - _now_ms(client) - 10
    )
    assert client.pttl(keys[3]) >= client.pttl(keys[10])
    assert "fixture_binding" not in json.dumps(receipt)
    replacement = _begin(ready_app, _successor(client, request, result))
    assert replacement.lease is not None


def test_missing_marker_after_prior_issuance_never_means_empty_risk(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    request = _request(client)
    result = _begin(ready_app, request)
    _complete(ready_app, request, result)
    keys = _keys(ready_app, request, result)
    client.delete(keys[7])
    replacement = _begin(ready_app, _successor(client, request, result))
    assert replacement.lease is None
    assert replacement.data["error_code"] == "admission_unavailable"
    assert client.zcard(keys[0]) == 1
    assert replacement.data["retry_after_ms"] > 899_000


def test_total_accounting_loss_quarantines_even_if_no_risk_keys_survive(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    _begin(ready_app, _request(client))
    client.flushdb()
    result = _begin(ready_app, _request(client))
    assert result.lease is None
    assert result.data["error_code"] == "admission_unavailable"
    assert result.data["retry_after_ms"] > 899_000


def test_surviving_old_marker_after_redis_restart_triggers_generation_quarantine(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    request = _request(client)
    result = _begin(ready_app, request)
    keys = _keys(ready_app, request, result)
    marker = client.get(keys[7])
    old_generation = client.info("server")["run_id"]
    real_redis.stop()
    real_redis.start()
    client.set(keys[7], marker)
    replacement = _begin(ready_app, _request(client))
    assert replacement.lease is None
    assert replacement.data["error_code"] == "admission_unavailable"
    restored = _read_json(client, keys[7])
    assert restored["generation"] != old_generation
    assert restored["safe_after_ms"] > _now_ms(client) + 899_000


@pytest.mark.parametrize("policy", ["volatile-lru", "allkeys-lru"])
def test_evicting_redis_policy_still_records_credential_capacity(
    ready_app: Flask,
    real_redis: RedisHarness,
    policy: str,
) -> None:
    client = real_redis.client
    client.config_set("maxmemory-policy", policy)
    request = _request(client)
    result = _begin(ready_app, request)
    assert result.lease is not None
    expected_keys = _keys(ready_app, request)[:7]
    assert client.exists(*expected_keys) == len(expected_keys)
    duplicate = _begin(ready_app, request)
    assert duplicate.lease is None
    assert duplicate.data["session_bid"] == result.data["session_bid"]


def test_redis_unavailability_fails_closed_before_issuance(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    request = _request(real_redis.client)
    real_redis.stop()
    with pytest.raises(capacity.LiveFollowUpCapacityUnavailableError):
        _begin(ready_app, request)


def test_fresh_initial_after_retirement_advances_head_and_invalidates_old_receipt(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    original = _request(client)
    first = _begin(ready_app, original)
    _complete(ready_app, original, first)
    _retire(ready_app, original, first)
    fresh = _request(client, anchor_element_bid="new-anchor")
    second = _begin(ready_app, fresh)
    _complete(ready_app, fresh, second)
    assert second.data["admission_revision"] != first.data["admission_revision"]
    assert client.zcard(_keys(ready_app, fresh, second)[0]) == 2
    replay = _begin(ready_app, _successor(client, original, first))
    assert replay.lease is None
    assert replay.data["error_code"] == "ownership_conflict"


def test_expired_pending_head_allows_fresh_initial_without_lost_response_metadata(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    original = _request(client)
    first = _begin(ready_app, original)
    keys = _keys(ready_app, original, first)
    for index in (3, 4):
        record = _read_json(client, keys[index])
        record["deadline_ms"] = _now_ms(client) - 1
        client.set(keys[index], json.dumps(record), keepttl=True)
    fresh = _begin(ready_app, _request(client))
    assert fresh.lease is not None
    assert fresh.data["session_bid"] != first.data["session_bid"]
    assert client.zcard(keys[0]) == 2


@pytest.mark.parametrize(
    ("rotation", "legacy"), [(False, False), (False, True), (True, True)]
)
def test_recovery_gate_also_protects_flag_off_and_legacy_admission(
    admission_app: Flask,
    real_redis: RedisHarness,
    *,
    rotation: bool,
    legacy: bool,
) -> None:
    request = _request(real_redis.client)
    result = _begin(admission_app, request, rotation=rotation, legacy=legacy)
    assert result.lease is None
    assert result.data["error_code"] == "admission_unavailable"
    assert real_redis.client.exists(*_keys(admission_app, request)[:7]) == 0


@pytest.mark.parametrize("limit", [6, 24])
def test_concurrent_workers_cannot_overshoot_risk_and_mint_limits(
    ready_app: Flask,
    real_redis: RedisHarness,
    limit: int,
) -> None:
    client = real_redis.client
    requests = [
        _request(client, user_bid=f"user-{index}") for index in range(limit + 12)
    ]
    with ThreadPoolExecutor(max_workers=12) as workers:
        results = list(
            workers.map(
                lambda pair: _begin(
                    ready_app,
                    pair[1],
                    worker="shared-worker" if limit == 6 else f"worker-{pair[0]}",
                    rotation=limit != 6,
                ),
                enumerate(requests),
            )
        )
    assert sum(result.lease is not None for result in results) == limit
    assert all(
        result.lease is not None or result.data["error_code"] == "capacity_exceeded"
        for result in results
    )
    keys = _keys(ready_app, requests[0], worker="shared-worker")
    assert client.zcard(keys[0]) == limit
    assert client.zcard(keys[6]) == limit
    if limit == 6:
        assert client.zcard(keys[1]) == limit


def test_expired_risk_and_legacy_guard_allow_fresh_initial_without_old_receipt(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    original = _request(client)
    first = _begin(ready_app, original)
    _complete(ready_app, original, first)
    keys = _keys(ready_app, original, first)
    expired_at = _now_ms(client) - 1
    for key in keys[:3]:
        client.zadd(key, {first.lease.lease_id: expired_at / 1000})
    head = _read_json(client, keys[3])
    head["expires_at_ms"] = expired_at
    client.set(keys[3], json.dumps(head), keepttl=True)
    client.pexpireat(keys[8], expired_at)
    owner = admission.discover_admission_owner(
        ready_app,
        user_bid=original.user_bid,
        origin=original.origin,
        rotation_enabled=False,
    )
    assert owner["operation_status"] == "retired"
    second = _begin(ready_app, _request(client), rotation=False)
    assert second.lease is not None
    assert client.zcard(keys[0]) == 1
    assert client.zscore(keys[0], first.lease.lease_id) is None


def test_corrupt_accounting_marker_fails_closed_without_capacity_side_effects(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    request = _request(client)
    keys = _keys(ready_app, request)
    client.set(keys[7], "malformed fixture accounting")
    with pytest.raises(capacity.LiveFollowUpCapacityUnavailableError):
        _begin(ready_app, request)
    assert client.exists(*keys[:7]) == 0


@pytest.mark.parametrize(
    ("name", "key_index", "default", "score_unit"),
    [
        ("GEMINI_LIVE_GLOBAL_CREDENTIAL_LIMIT", 0, 96, "expiry_seconds"),
        ("GEMINI_LIVE_USER_CREDENTIAL_LIMIT", 2, 8, "expiry_seconds"),
        ("GEMINI_LIVE_ACTIVE_SESSION_LIMIT", 11, 24, "expiry_ms"),
        ("GEMINI_LIVE_USER_MINT_RATE_LIMIT", 5, 4, "rate"),
        ("GEMINI_LIVE_GLOBAL_MINT_RATE_LIMIT", 6, 24, "rate"),
    ],
)
@pytest.mark.parametrize("at_limit", [False, True])
def test_configured_capacity_accepts_old_boundary_and_rejects_new_boundary(
    ready_app: Flask,
    real_redis: RedisHarness,
    name: str,
    key_index: int,
    default: int,
    score_unit: str,
    *,
    at_limit: bool,
) -> None:
    """Environment overrides retain atomic capacity and retry-after behavior."""
    limit = default * 2
    ready_app.config[name] = str(limit)
    client = real_redis.client
    request = _request(client)
    now = _now_ms(client)
    score = now if score_unit == "rate" else now + 900_000
    if score_unit == "expiry_seconds":
        score /= 1000
    client.zadd(
        _keys(ready_app, request)[key_index],
        {f"reserved-{index}": score for index in range(limit if at_limit else default)},
    )
    result = _begin(ready_app, request, rotation=True)
    if at_limit:
        assert result.lease is None
        assert result.data["error_code"] == "capacity_exceeded"
        scopes = {
            0: "global_credentials",
            2: "user_credentials",
            11: "active_sessions",
            5: "user_mint_rate",
            6: "global_mint_rate",
        }
        assert result.data["capacity_scopes"] == [scopes[key_index]]
        assert result.data["retry_after_ms"] > 0
    else:
        assert result.lease is not None
        assert "capacity_scopes" not in result.data


@pytest.mark.parametrize("value", [0, -1, None, "", "invalid", "1.5", True])
def test_invalid_capacity_configuration_keeps_default_bounds(value: object) -> None:
    """Invalid overrides cannot remove credential or rate limits."""
    app = Flask(__name__)
    for argument, (name, default) in admission._CAPACITY_LIMITS.items():
        app.config[name] = value
        assert admission._capacity_limits(app)[argument] == default


def test_gpt_fresh_start_after_end_keeps_old_risk_but_releases_student(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    first_request = _request(client)
    first = admission.begin_admission(
        ready_app,
        first_request,
        session_bid="first",
        rotation_enabled=False,
        admission_mode=LiveAdmissionMode.SERVER_SESSION,
    )
    _complete(ready_app, first_request, first)
    other_device = _request(client, origin="https://second.example")
    app = ready_app
    assert (
        admission.begin_admission(
            app,
            other_device,
            session_bid="second",
            rotation_enabled=False,
            admission_mode=LiveAdmissionMode.SERVER_SESSION,
        ).data["error_code"]
        == "ownership_conflict"
    )

    _retire(app, first_request, first)
    assert (
        admission.discover_admission_owner(
            app,
            user_bid=other_device.user_bid,
            origin=other_device.origin,
            rotation_enabled=False,
        )["operation_status"]
        == "missing"
    )
    second = admission.begin_admission(
        app,
        other_device,
        session_bid="second",
        rotation_enabled=False,
        admission_mode=LiveAdmissionMode.SERVER_SESSION,
    )
    _complete(app, other_device, second)
    _retire(app, first_request, first)

    assert admission.current_admission(
        app,
        other_device,
        session_bid="second",
        admission_revision=str(second.data["admission_revision"]),
    )
    global_key = _keys(app, first_request)[0]
    assert client.zscore(global_key, first.lease.lease_id)


def test_gpt_replacements_charge_once_at_registration_and_age_individually(
    ready_app: Flask,
    real_redis: RedisHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = real_redis.client
    app = ready_app
    script = admission._ADMISSION_SCRIPT
    initial = _request(client)
    simulated_offset = 0

    def advance_to(minute: int) -> None:
        nonlocal simulated_offset
        simulated_offset = minute * 60_000
        monkeypatch.setattr(
            admission,
            "_ADMISSION_SCRIPT",
            script.replace(
                "local now = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)",
                f"local now = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000) + {simulated_offset}",
            ),
        )

    def create(
        target: admission.AdmissionRequest,
    ) -> admission.AdmissionResult:
        return admission.begin_admission(
            app,
            target,
            session_bid=uuid.uuid4().hex,
            rotation_enabled=False,
            register_on_connect=target.gpt_replace,
            admission_mode=LiveAdmissionMode.SERVER_SESSION,
            worker_id="gpt-worker",
        )

    def register(
        target: admission.AdmissionRequest, result: admission.AdmissionResult
    ) -> dict[str, object]:
        return admission.register_admission(
            app,
            target,
            session_bid=str(result.data["session_bid"]),
            admission_revision=str(result.data["admission_revision"]),
            rotation_enabled=False,
        )

    def replace_current(
        target: admission.AdmissionRequest,
        result: admission.AdmissionResult,
    ) -> admission.AdmissionRequest:
        return replace(
            target,
            request_bid=_request_id(_now_ms(client) + simulated_offset),
            expected_admission_revision=str(result.data["admission_revision"]),
            replace_session_bid=str(result.data["session_bid"]),
            gpt_replace=True,
        )

    current_request = initial
    current = create(initial)
    _complete(app, initial, current)
    for minute in (0, 4, 9):
        advance_to(minute)
        attempts = [replace_current(current_request, current) for _ in range(2)]
        with ThreadPoolExecutor(max_workers=2) as tabs:
            results = list(tabs.map(create, attempts))
        [(current_request, current)] = [
            (target, result)
            for target, result in zip(attempts, results, strict=True)
            if result.lease is not None
        ]
        assert [
            result.data["error_code"] for result in results if result.lease is None
        ] == ["ownership_conflict"]
        _complete(app, current_request, current)
        issued = admission.admission_status(
            app, current_request, rotation_enabled=False
        )
        assert issued["registration_status"] == "pending"
        assert register(current_request, current)["registration_status"] == "registered"
        assert register(current_request, current)["registration_status"] == "registered"
        replay = create(current_request)
        assert replay.lease is None
        assert replay.data["registration_status"] == "registered"
    advance_to(14)
    refused = create(replace_current(current_request, current))
    assert refused.data["error_code"] == "restart_limit"
    assert "retry_after_ms" not in refused.data
    assert admission.current_admission(
        app,
        current_request,
        session_bid=str(current.data["session_bid"]),
        admission_revision=str(current.data["admission_revision"]),
    )

    advance_to(15)
    successor = replace_current(current_request, current)
    admitted = create(successor)
    _complete(app, successor, admitted)
    assert register(successor, admitted)["registration_status"] == "registered"
    assert (
        create(replace_current(successor, admitted)).data["error_code"]
        == "restart_limit"
    )


def test_gpt_and_gemini_cannot_take_over_each_others_current_owner(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    app = ready_app
    client = real_redis.client
    for first_provider in ("openai", "google"):
        first = _request(client, user_bid=first_provider)
        owner = admission.begin_admission(
            app,
            first,
            session_bid=first_provider,
            rotation_enabled=True,
            admission_mode=(
                LiveAdmissionMode.SERVER_SESSION
                if first_provider == "openai"
                else LiveAdmissionMode.BROWSER_CREDENTIAL
            ),
        )
        _complete(app, first, owner)
        takeover = _request(
            client,
            user_bid=first_provider,
            takeover=True,
            expected_admission_revision=str(owner.data["admission_revision"]),
        )
        denied = admission.begin_admission(
            app,
            takeover,
            session_bid=f"{first_provider}-other",
            rotation_enabled=True,
            admission_mode=(
                LiveAdmissionMode.SERVER_SESSION
                if first_provider == "google"
                else LiveAdmissionMode.BROWSER_CREDENTIAL
            ),
        )
        assert denied.data["error_code"] == "ownership_conflict"
        replacement = _successor(
            client, first, owner, gpt_replace=first_provider == "google"
        )
        denied_replacement = admission.begin_admission(
            app,
            replacement,
            session_bid=f"{first_provider}-replacement",
            rotation_enabled=True,
            admission_mode=(
                LiveAdmissionMode.SERVER_SESSION
                if first_provider == "google"
                else LiveAdmissionMode.BROWSER_CREDENTIAL
            ),
        )
        assert denied_replacement.data["error_code"] == "ownership_conflict"
        assert admission.current_admission(
            app,
            first,
            session_bid=first_provider,
            admission_revision=str(owner.data["admission_revision"]),
        )


def test_gpt_cannot_replace_a_pre_upgrade_owner_without_a_provider_marker(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    client = real_redis.client
    first = _request(client)
    owner = _begin(ready_app, first)
    _complete(ready_app, first, owner)
    head_key = _keys(ready_app, first, owner)[3]
    head = _read_json(client, head_key)
    del head["gpt"]
    client.set(head_key, json.dumps(head), keepttl=True)

    replacement = admission.begin_admission(
        ready_app,
        _successor(client, first, owner, gpt_replace=True),
        session_bid="replacement",
        rotation_enabled=True,
        admission_mode=LiveAdmissionMode.SERVER_SESSION,
    )
    assert replacement.data["error_code"] == "ownership_conflict"
    assert _read_json(client, head_key) == head


def test_failed_gpt_handover_and_unregistered_connection_leave_restart_allowance(
    ready_app: Flask,
    real_redis: RedisHarness,
) -> None:
    app = ready_app
    app.config["GEMINI_LIVE_USER_MINT_RATE_LIMIT"] = 10
    client = real_redis.client

    def start(target: admission.AdmissionRequest) -> admission.AdmissionResult:
        return admission.begin_admission(
            app,
            target,
            session_bid=uuid.uuid4().hex,
            rotation_enabled=True,
            admission_mode=LiveAdmissionMode.SERVER_SESSION,
            register_on_connect=target.gpt_replace,
        )

    initial_request = _request(client)
    initial = start(initial_request)
    _complete(app, initial_request, initial)
    failure_request = _successor(client, initial_request, initial, gpt_replace=True)
    fail = start(failure_request)
    assert fail.lease is not None
    assert not admission.current_admission(
        app,
        initial_request,
        session_bid=str(initial.data["session_bid"]),
        admission_revision=str(initial.data["admission_revision"]),
    )
    admission.fail_admission(app, failure_request, fail, undisclosed=False)
    assert (
        admission.admission_status(
            app,
            failure_request,
            rotation_enabled=True,
        )["operation_status"]
        == "failed"
    )
    assert start(failure_request).lease is None

    next_request = _request(client)
    next_owner = start(next_request)
    _complete(app, next_request, next_owner)
    unregistered = _successor(client, next_request, next_owner, gpt_replace=True)
    issued = start(unregistered)
    _complete(app, unregistered, issued)
    _retire(app, unregistered, issued)
    assert (
        admission.register_admission(
            app,
            unregistered,
            session_bid=str(issued.data["session_bid"]),
            admission_revision=str(issued.data["admission_revision"]),
            rotation_enabled=True,
        )["error_code"]
        == "ownership_conflict"
    )

    current_request = _request(client)
    current = start(current_request)
    _complete(app, current_request, current)
    for _ in range(3):
        current_request = _successor(client, current_request, current, gpt_replace=True)
        current = start(current_request)
        _complete(app, current_request, current)
        registered = admission.register_admission(
            app,
            current_request,
            session_bid=str(current.data["session_bid"]),
            admission_revision=str(current.data["admission_revision"]),
            rotation_enabled=True,
        )
        assert registered["registration_status"] == "registered"
    assert (
        start(_successor(client, current_request, current, gpt_replace=True)).data[
            "error_code"
        ]
        == "restart_limit"
    )

    independent = _request(client, user_bid="independent-student")
    independent_owner = start(independent)
    _complete(app, independent, independent_owner)
    assert start(
        _successor(client, independent, independent_owner, gpt_replace=True)
    ).lease
