"""Verify shared fixed-hour quota admission against disposable Redis."""

from concurrent.futures import ThreadPoolExecutor
from os import getenv
from threading import Barrier
from time import time
from uuid import uuid4

import pytest
from flask import Flask
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.service.learn import dictation
from redis import Redis


@pytest.mark.parametrize("final_limit", ["learner", "site"])
def test_last_hourly_allowance_is_atomic_across_workers(
    final_limit: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = getenv("SHIFU48_TEST_REDIS_URL")
    if not url:
        pytest.skip("Set SHIFU48_TEST_REDIS_URL to a disposable Redis instance")
    prefix = f"dictation-test-{uuid4().hex}:"
    app = Flask("quota-test")
    app.config.update(
        REDIS_KEY_PREFIX=prefix,
        DICTATION_USER_HOURLY_LIMIT=2 if final_limit == "learner" else 30,
        DICTATION_SITE_HOURLY_LIMIT=2 if final_limit == "site" else 600,
    )
    hour = int(time()) // 3600
    monkeypatch.setattr(dictation, "time", lambda: hour * 3600 + 3599)
    barrier = Barrier(2)
    # Every thread uses a distinct Redis connection pool like an independent worker.
    client = Redis.from_url(url, socket_timeout=2)
    clients = [Redis.from_url(url, socket_timeout=2) for _ in range(2)]
    caller_clients = iter(clients)
    monkeypatch.setattr(dictation, "get_redis_client", lambda: client)
    dictation.reserve_dictation(app, "one")
    monkeypatch.setattr(dictation, "get_redis_client", lambda: next(caller_clients))

    def admit(user: str) -> int:
        barrier.wait(timeout=5)
        try:
            dictation.reserve_dictation(app, user)
        except AppError as error:
            return error.code
        return 0

    second_user = "one" if final_limit == "learner" else "two"
    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(admit, ["one", second_user]))
        assert sorted(outcomes) == [0, ERROR_CODE["server.learn.dictationRateLimited"]]
        keys = f"{prefix}{{dictation}}:{hour}"
        assert client.get(f"{keys}:site") == b"2"
        assert client.expiretime(f"{keys}:site") == (hour + 1) * 3600
        assert client.expiretime(f"{keys}:learner:one") == (hour + 1) * 3600
        assert client.get(f"{keys}:learner:one") == (
            b"2" if outcomes[0] == 0 or final_limit == "learner" else b"1"
        )
        if final_limit == "site":
            assert client.get(f"{keys}:learner:two") == (
                b"1" if outcomes[1] == 0 else None
            )

        monkeypatch.setattr(dictation, "get_redis_client", lambda: client)
        monkeypatch.setattr(dictation, "time", lambda: (hour + 1) * 3600)
        dictation.reserve_dictation(app, "one")
        new_keys = f"{prefix}{{dictation}}:{hour + 1}"
        assert client.mget(f"{new_keys}:site", f"{new_keys}:learner:one") == [
            b"1",
            b"1",
        ]
    finally:
        for key in client.scan_iter(f"{prefix}*"):
            client.delete(key)
        for connection in [client, *clients]:
            connection.close()
