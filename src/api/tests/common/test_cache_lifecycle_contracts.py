"""Exercise cache expiration, conditional writes, fallback and lock ownership."""

import gc
import threading
import time
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from flaskr import dao
from flaskr.common import cache_provider as cache


@pytest.fixture
def memory(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    provider = cache.InMemoryCacheProvider()
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(provider, "_now", lambda: clock.now)
    return SimpleNamespace(provider=provider, clock=clock)


@pytest.mark.parametrize(
    ("value", "encoded"),
    [
        (b"bytes", b"bytes"),
        (1, b"1"),
        (1.5, b"1.5"),
        (True, b"True"),
        (None, b""),
        ("你好", "你好".encode()),
        ([1], b"[1]"),
    ],
)
def test_memory_encodes_values_consistently_and_reports_persistent_ttl(
    memory: SimpleNamespace, value: object, encoded: bytes
) -> None:
    assert memory.provider.set("value", value)
    assert memory.provider.get("value") == encoded
    assert memory.provider.ttl("value") == -1
    assert memory.provider.getex("value") == encoded
    assert memory.provider.ttl("value") == -1


@pytest.mark.parametrize("unit", ["ex", "px"])
def test_getex_refreshes_expiration_and_expired_keys_cannot_be_revived(
    memory: SimpleNamespace, unit: str
) -> None:
    provider = memory.provider
    provider.setex("key", 2, "value")
    memory.clock.now += 1
    assert provider.ttl("key") == 1
    assert provider.getex("key", **{unit: 3 if unit == "ex" else 3000}) == b"value"
    memory.clock.now += 2.5
    assert provider.ttl("key") == 0
    assert provider.get("key") == b"value"
    memory.clock.now += 0.5
    assert provider.getex("key", ex=10) is None
    assert provider.ttl("key") == -2
    assert provider.delete("key") == 0


def test_conditional_writes_observe_expiration_and_do_not_overwrite_existing_value(
    memory: SimpleNamespace,
) -> None:
    provider = memory.provider
    assert not provider.set("key", "new", xx=True)
    assert provider.set("key", "first", px=1000, nx=True)
    assert not provider.set("key", "second", nx=True)
    assert provider.get("key") == b"first"
    assert provider.set("key", "updated", ex=1, xx=True)
    memory.clock.now += 1
    assert not provider.set("key", "missing", xx=True)
    assert provider.set("key", "fresh", nx=True)
    assert provider.get("key") == b"fresh"


def test_accessing_another_key_drops_expired_entries_that_were_not_touched(
    memory: SimpleNamespace,
) -> None:
    provider = memory.provider
    provider.set("hourly-old", 1, ex=1)
    provider.set("hourly-due", 2, ex=2)
    provider.set("hourly-live", 4, ex=10)
    provider.set("session", "active", ex=30)
    provider.set("persistent", "stay")
    memory.clock.now += 2
    assert "hourly-old" in provider._store
    assert "hourly-due" in provider._store
    assert provider.get("hourly-live") == b"4"
    assert "hourly-old" not in provider._store
    assert "hourly-due" not in provider._store
    assert "hourly-live" in provider._store
    assert provider.ttl("hourly-live") == 8
    assert provider.get("session") == b"active"
    assert provider.ttl("session") == 28
    assert provider.get("persistent") == b"stay"
    assert provider.ttl("persistent") == -1


def _cache_with_live_keys(
    key_count: int,
) -> tuple[cache.InMemoryCacheProvider, SimpleNamespace]:
    provider = cache.InMemoryCacheProvider()
    clock = SimpleNamespace(now=1_000.0)
    provider._now = lambda: clock.now
    for index in range(key_count):
        provider.set(f"live-{index}", "v", ex=10_000)
    return provider, clock


def _best_single_get_seconds(provider: cache.InMemoryCacheProvider, key: str) -> float:
    assert provider.get(key) == b"v"
    gc_was_enabled = gc.isenabled()
    gc.disable()
    try:
        samples: list[float] = []
        for _ in range(11):
            started = time.perf_counter()
            provider.get(key)
            samples.append(time.perf_counter() - started)
        return min(samples)
    finally:
        if gc_was_enabled:
            gc.enable()


def test_one_read_releases_untouched_expired_keys_without_scanning_live_keys() -> None:
    small_count = 1_000
    large_count = 16_000
    small_provider, _small_clock = _cache_with_live_keys(small_count)
    large_provider, large_clock = _cache_with_live_keys(large_count)
    small_cost = _best_single_get_seconds(small_provider, "live-0")
    large_cost = _best_single_get_seconds(large_provider, "live-0")
    # 16x more live keys is about 16x slower when purge scans every entry.
    # A bounded purge stays near 1x. 4x still fails the full scan and leaves
    # room for timer noise around a constant-time read.
    assert large_cost < max(small_cost, 1e-6) * 4, (
        f"one get slowed down as live keys grew from {small_count} to {large_count}: "
        f"{small_cost * 1e6:.1f}us -> {large_cost * 1e6:.1f}us"
    )

    chunk = 64 * 1024
    expired_count = 32
    already_tracing = tracemalloc.is_tracing()
    if not already_tracing:
        tracemalloc.start()
    try:
        for index in range(expired_count):
            large_provider.set(f"hourly-{index}", b"h" * chunk, ex=1)
        large_provider.set("persistent", "stay")
        large_clock.now += 2
        before_bytes, _peak = tracemalloc.get_traced_memory()
        assert large_provider.get("live-0") == b"v"
        after_bytes, _peak_after = tracemalloc.get_traced_memory()
    finally:
        if not already_tracing:
            tracemalloc.stop()

    released = before_bytes - after_bytes
    minimum_release = chunk * expired_count * 8 // 10
    assert released > minimum_release, (
        "untouched expired values stayed in memory: "
        f"released {released} bytes, expected more than {minimum_release}"
    )
    assert large_provider.get("persistent") == b"stay"
    assert large_provider.ttl("live-1") > 0


def test_repeated_ttl_refresh_keeps_the_latest_deadline_without_growing_memory() -> (
    None
):
    provider = cache.InMemoryCacheProvider()
    clock = SimpleNamespace(now=1_000.0)
    provider._now = lambda: clock.now
    assert provider.set("session", "active", ex=10)
    clock.now += 1
    refreshes = 2_000
    already_tracing = tracemalloc.is_tracing()
    if not already_tracing:
        tracemalloc.start()
    try:
        before_bytes, _peak = tracemalloc.get_traced_memory()
        for _ in range(refreshes):
            assert provider.getex("session", ex=10) == b"active"
        after_bytes, _peak_after = tracemalloc.get_traced_memory()
    finally:
        if not already_tracing:
            tracemalloc.stop()
    growth = after_bytes - before_bytes
    assert growth < 50_000, (
        f"refreshing one key retained earlier deadlines: grew {growth} bytes"
    )
    clock.now += 9
    assert provider.get("session") == b"active"
    clock.now += 2
    assert provider.get("session") is None


def test_increment_preserves_expiry_and_restarts_after_expiration(
    memory: SimpleNamespace,
) -> None:
    provider = memory.provider
    provider.setex("counter", 2, 5)
    assert provider.incr("counter", 3) == 8
    assert provider.ttl("counter") == 2
    memory.clock.now += 2
    assert provider.incr("counter", 2) == 2
    assert provider.ttl("counter") == -1
    provider.set("other", 1)
    assert provider.delete("counter", "counter", "absent", "other") == 2


def test_increment_is_atomic_across_threads(memory: SimpleNamespace) -> None:
    with ThreadPoolExecutor(max_workers=8) as executor:
        values = list(
            executor.map(lambda _: memory.provider.incr("counter"), range(200))
        )
    assert sorted(values) == list(range(1, 201))
    assert memory.provider.get("counter") == b"200"


def test_named_locks_prevent_competing_acquisition_and_release_only_owned_lock(
    memory: SimpleNamespace,
) -> None:
    first = memory.provider.lock("same")
    second = memory.provider.lock("same")
    assert first.acquire()
    assert first.extend(10, replace_ttl=True)
    assert not second.acquire(blocking=False)
    assert not second.extend(10)
    second.release()
    assert not second.acquire(blocking=True, blocking_timeout=0)
    first.release()
    first.release()
    assert not first.extend(10)
    assert second.acquire(blocking=True, blocking_timeout=0)
    second.release()


def test_released_lock_keys_do_not_stay_in_memory(memory: SimpleNamespace) -> None:
    provider = memory.provider
    for index in range(1_000):
        lock = provider.lock(f"one-off-{index}")
        assert lock.acquire(blocking=False)
        lock.release()
    unused = provider.lock("never-acquired")
    contended = provider.lock("contended")
    assert contended.acquire()
    assert not provider.lock("contended").acquire(blocking=False)
    assert not provider.lock("contended").acquire(blocking_timeout=0)
    contended.release()
    unused.release()
    assert provider._locks == {}


def test_failed_reacquire_keeps_the_existing_hold(memory: SimpleNamespace) -> None:
    provider = memory.provider
    lock = provider.lock("same")
    assert lock.acquire()
    assert not lock.acquire(blocking=False)
    assert lock.extend(10)
    assert not provider.lock("same").acquire(blocking=False)
    lock.release()
    assert provider._locks == {}
    assert provider.lock("same").acquire(blocking=False)


def test_rejected_acquire_does_not_leave_the_lock_key_behind(
    memory: SimpleNamespace,
) -> None:
    provider = memory.provider
    lock = provider.lock("same")
    with pytest.raises(ValueError, match="timeout"):
        lock.acquire(blocking_timeout=-2)
    assert provider._locks == {}
    assert lock.acquire(blocking=False)
    with pytest.raises(ValueError, match="timeout"):
        lock.acquire(blocking_timeout=-2)
    assert lock.extend(10)
    lock.release()
    assert provider._locks == {}


def test_waiter_keeps_named_lock_shared_while_holder_releases(
    memory: SimpleNamespace,
) -> None:
    provider = memory.provider
    holder = provider.lock("job")
    assert holder.acquire()
    waiter_acquired = threading.Event()
    waiter_may_release = threading.Event()

    def wait_for_lock() -> None:
        waiter = provider.lock("job")
        assert waiter.acquire(blocking_timeout=5)
        waiter_acquired.set()
        assert waiter_may_release.wait(timeout=5)
        waiter.release()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(wait_for_lock)
        deadline = time.monotonic() + 5
        while provider._locks["job"].users < 2:
            assert time.monotonic() < deadline, "waiter never started waiting"
            time.sleep(0.001)
        holder.release()
        assert waiter_acquired.wait(timeout=5)
        # The waiter still holds the same named lock, so a newcomer must not
        # get a fresh lock object for the key.
        assert not provider.lock("job").acquire(blocking=False)
        waiter_may_release.set()
        future.result(timeout=5)
    assert provider._locks == {}


@pytest.mark.parametrize(
    "error", [cache.CacheUnavailableError("not configured"), ConnectionError("offline")]
)
def test_fallback_uses_process_cache_when_primary_operations_are_unavailable(
    memory: SimpleNamespace, error: Exception
) -> None:
    primary = Mock()
    for method in ("get", "getex", "set", "setex", "incr", "delete", "ttl", "lock"):
        getattr(primary, method).side_effect = error
    provider = cache.FallbackCacheProvider(primary, memory.provider)
    assert provider.set("key", "value", ex=10)
    assert provider.get("key") == b"value"
    assert provider.getex("key", px=2000) == b"value"
    assert provider.ttl("key") == 2
    assert provider.setex("counter", 5, 0)
    assert provider.incr("counter", 2) == 2
    assert provider.delete("key", "counter") == 2
    lock = provider.lock("lock", timeout=3, blocking_timeout=0, thread_local=False)
    assert lock.acquire(blocking=False)
    lock.release()
    primary.lock.assert_called_once_with(
        "lock", timeout=3, blocking_timeout=0, thread_local=False
    )


def test_primary_missing_value_does_not_resurrect_stale_fallback_data(
    memory: SimpleNamespace,
) -> None:
    memory.provider.set("key", "stale")
    primary = Mock()
    primary.get.return_value = None
    provider = cache.FallbackCacheProvider(primary, memory.provider)
    assert provider.get("key") is None
    assert memory.provider.get("key") == b"stale"


def test_dynamic_redis_resolves_current_client_and_converts_numeric_responses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = Mock()
    second = Mock()
    first.incr.return_value = "4"
    first.delete.return_value = "2"
    first.ttl.return_value = "12"
    clients = [first]
    monkeypatch.setattr(dao, "get_redis_client", lambda: clients[0])
    provider = cache._DynamicRedisCacheProvider()
    assert provider.incr("counter", 3) == 4
    assert provider.delete("one", "two") == 2
    assert provider.ttl("counter") == 12
    provider.set("legacy", b"value", None, None, False, False, 7)  # noqa: FBT003 - Exercise the legacy positional TTL call contract.
    first.set.assert_called_once_with(
        "legacy", b"value", ex=7, px=None, nx=False, xx=False
    )
    clients[0] = second
    provider.get("key")
    second.get.assert_called_once_with("key")
    first.get.assert_not_called()


def test_unconfigured_dynamic_redis_fails_with_explicit_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dao, "get_redis_client", lambda: None)
    with pytest.raises(cache.CacheUnavailableError, match="Redis is not configured"):
        cache._DynamicRedisCacheProvider().get("key")
