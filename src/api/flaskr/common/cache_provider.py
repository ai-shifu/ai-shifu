"""Select and initialize the shared cache backend."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Iterator

    from redis import Redis


@runtime_checkable
class CacheLock(Protocol):
    """Define the locking operations required by cache providers."""

    def acquire(
        self, blocking: bool = True, blocking_timeout: int | None = None
    ) -> bool:
        """Acquire this cache lock."""
        raise NotImplementedError

    def release(self) -> None:
        """Release this cache lock."""
        raise NotImplementedError

    def extend(self, additional_time: int, replace_ttl: bool = False) -> bool:
        """Extend this cache lock's lease while retaining ownership."""
        raise NotImplementedError


@runtime_checkable
class CacheProvider(Protocol):
    """Define the cache operations used by application services."""

    def get(self, key: str) -> object:
        """Return the stored value for a key."""
        raise NotImplementedError

    def getex(self, key: str, ex: int | None = None, px: int | None = None) -> object:
        """Return a cached value and refresh expiration only when a TTL is supplied."""
        raise NotImplementedError

    def set(
        self,
        key: str,
        value: object,
        ex: int | None = None,
        px: int | None = None,
        nx: bool = False,
        xx: bool = False,
        *args: object,
        **kwargs: object,
    ) -> object:
        """Store a value when NX/XX constraints permit and return the outcome."""
        raise NotImplementedError

    def setex(self, key: str, time_in_seconds: int, value: object) -> object:
        """Store a cached value with an expiration."""
        raise NotImplementedError

    def delete(self, *keys: str) -> int:
        """Delete values for the supplied keys."""
        raise NotImplementedError

    def incr(self, key: str, amount: int = 1) -> int:
        """Increment the integer stored under a cache key."""
        raise NotImplementedError

    def ttl(self, key: str) -> int:
        """Return TTL seconds, -2 for missing keys, or -1 when no expiry exists."""
        raise NotImplementedError

    def lock(
        self,
        key: str,
        timeout: int | None = None,
        blocking_timeout: int | None = None,
        thread_local: bool = True,
    ) -> CacheLock:
        """Create a lock for the supplied key."""
        raise NotImplementedError


class CacheUnavailableError(RuntimeError):
    """Signal that the configured cache cannot serve a request."""


class _DynamicRedisCacheProvider:
    def _client(self) -> Redis:
        try:
            from flaskr.dao import get_redis_client
        except Exception as exc:  # pragma: no cover - defensive
            message = "Redis client import failed"
            raise CacheUnavailableError(message) from exc

        redis_client = get_redis_client()
        if redis_client is None:
            message = "Redis is not configured"
            raise CacheUnavailableError(message)
        return redis_client

    def get(self, key: str) -> object:
        return self._client().get(key)

    def getex(self, key: str, ex: int | None = None, px: int | None = None) -> object:
        return self._client().getex(key, ex=ex, px=px)

    def set(
        self,
        key: str,
        value: object,
        ex: int | None = None,
        px: int | None = None,
        nx: bool = False,
        xx: bool = False,
        *args: object,
        **kwargs: object,
    ) -> object:
        if ex is None and args:
            ex = args[0]
            args = ()
        return self._client().set(key, value, ex=ex, px=px, nx=nx, xx=xx, **kwargs)

    def setex(self, key: str, time_in_seconds: int, value: object) -> object:
        return self._client().setex(key, time_in_seconds, value)

    def delete(self, *keys: str) -> int:
        return int(self._client().delete(*keys))

    def incr(self, key: str, amount: int = 1) -> int:
        return int(self._client().incr(key, amount))

    def ttl(self, key: str) -> int:
        return int(self._client().ttl(key))

    def lock(
        self,
        key: str,
        timeout: int | None = None,
        blocking_timeout: int | None = None,
        thread_local: bool = True,
    ) -> CacheLock:
        return self._client().lock(
            key,
            timeout=timeout,
            blocking_timeout=blocking_timeout,
            thread_local=thread_local,
        )


@dataclass
class _InMemoryEntry:
    value: bytes
    expires_at: float | None


@dataclass
class _InMemoryLockSlot:
    lock: threading.Lock
    users: int = 0


class _InMemoryLock:
    """Process-local named lock that keeps its slot only while it is in use.

    The provider shares one slot per key among every holder and waiter, and
    drops it once nobody holds or waits on it, so one-off lock keys do not
    stay in memory for the life of the process.
    """

    def __init__(self, provider: InMemoryCacheProvider, key: str) -> None:
        self._provider = provider
        self._key = key
        self._slot: _InMemoryLockSlot | None = None

    @property
    def _held(self) -> bool:
        return self._slot is not None

    def acquire(
        self, blocking: bool = True, blocking_timeout: int | None = None
    ) -> bool:
        slot = self._provider._checkout_lock_slot(self._key)
        try:
            if not blocking:
                acquired = slot.lock.acquire(blocking=False)
            elif blocking_timeout is None:
                acquired = slot.lock.acquire()
            else:
                acquired = slot.lock.acquire(timeout=blocking_timeout)
        except BaseException:
            self._provider._return_lock_slot(self._key, slot)
            raise
        if not acquired:
            # A failed attempt leaves an existing hold untouched, like Redis.
            self._provider._return_lock_slot(self._key, slot)
            return False
        self._slot = slot
        return True

    def release(self) -> None:
        slot = self._slot
        if slot is None:
            return
        self._slot = None
        slot.lock.release()
        self._provider._return_lock_slot(self._key, slot)

    def extend(self, additional_time: int, replace_ttl: bool = False) -> bool:
        _ = (additional_time, replace_ttl)
        return self._held


class _ExpiryIndex:
    """Order expiration deadlines so purge can drop expired keys without a full scan."""

    def __init__(self) -> None:
        self._heap: list[tuple[float, int, str]] = []
        self._index: dict[str, int] = {}
        self._seq = 0

    def _swap(self, left: int, right: int) -> None:
        heap = self._heap
        heap[left], heap[right] = heap[right], heap[left]
        self._index[heap[left][2]] = left
        self._index[heap[right][2]] = right

    def _sift_up(self, idx: int) -> None:
        heap = self._heap
        while idx > 0:
            parent = (idx - 1) // 2
            if heap[idx] >= heap[parent]:
                return
            self._swap(idx, parent)
            idx = parent

    def _sift_down(self, idx: int) -> None:
        heap = self._heap
        size = len(heap)
        while True:
            left = idx * 2 + 1
            if left >= size:
                return
            right = left + 1
            smallest = left
            if right < size and heap[right] < heap[left]:
                smallest = right
            if heap[idx] <= heap[smallest]:
                return
            self._swap(idx, smallest)
            idx = smallest

    def _remove_at(self, idx: int) -> None:
        heap = self._heap
        last = len(heap) - 1
        self._index.pop(heap[idx][2], None)
        if idx == last:
            heap.pop()
            return
        moved = heap.pop()
        heap[idx] = moved
        self._index[moved[2]] = idx
        parent = (idx - 1) // 2
        if idx > 0 and heap[idx] < heap[parent]:
            self._sift_up(idx)
            return
        self._sift_down(idx)

    def upsert(self, key: str, expires_at: float) -> None:
        """Record ``key``'s current deadline, replacing any previous one."""
        idx = self._index.get(key)
        self._seq += 1
        node = (expires_at, self._seq, key)
        if idx is None:
            self._heap.append(node)
            self._index[key] = len(self._heap) - 1
            self._sift_up(len(self._heap) - 1)
            return
        self._heap[idx] = node
        parent = (idx - 1) // 2
        if idx > 0 and self._heap[idx] < self._heap[parent]:
            self._sift_up(idx)
            return
        self._sift_down(idx)

    def discard(self, key: str) -> None:
        """Drop ``key`` from the index when it no longer expires."""
        idx = self._index.get(key)
        if idx is not None:
            self._remove_at(idx)

    def pop_expired(self, now: float) -> Iterator[str]:
        """Yield keys whose current deadline is at or before ``now``."""
        while self._heap and self._heap[0][0] <= now:
            key = self._heap[0][2]
            self._remove_at(0)
            yield key


class InMemoryCacheProvider:
    """Store cache entries and locks in process memory."""

    def __init__(self) -> None:
        """Initialize an empty process-local cache."""
        self._store: dict[str, _InMemoryEntry] = {}
        self._expiries = _ExpiryIndex()
        self._locks: dict[str, _InMemoryLockSlot] = {}
        self._mu = threading.RLock()

    def _now(self) -> float:
        return time.time()

    def _encode(self, value: object) -> bytes:
        if isinstance(value, bytes):
            return value
        if isinstance(value, (int, float, bool)):
            return str(value).encode("utf-8")
        if value is None:
            return b""
        if isinstance(value, str):
            return value.encode("utf-8")
        return str(value).encode("utf-8")

    def _save(self, key: str, value: bytes, expires_at: float | None) -> None:
        self._store[key] = _InMemoryEntry(value=value, expires_at=expires_at)
        if expires_at is None:
            self._expiries.discard(key)
            return
        self._expiries.upsert(key, expires_at)

    def _purge_expired(self) -> None:
        """Drop stored entries whose deadlines have already passed.

        Callers already hold ``self._mu``. Deadlines live in an index ordered
        by expiration, so this removes only entries that are already due and
        does not walk live keys. Replacing a deadline on write drops the old
        one, so TTL refreshes do not leave stale index records behind. Do not
        start a sweeper thread from construction: Gunicorn preloads the app,
        so the thread would run in the master and can break Docker API deploys.
        """
        now = self._now()
        for key in self._expiries.pop_expired(now):
            entry = self._store.get(key)
            if entry is None:
                continue
            if entry.expires_at is not None and entry.expires_at <= now:
                self._store.pop(key, None)
                continue
            if entry.expires_at is not None:
                self._expiries.upsert(key, entry.expires_at)

    def get(self, key: str) -> object:
        """Return the stored value for a key."""
        with self._mu:
            self._purge_expired()
            entry = self._store.get(key)
            return entry.value if entry is not None else None

    def getex(self, key: str, ex: int | None = None, px: int | None = None) -> object:
        """Return a cached value and update its expiration."""
        with self._mu:
            self._purge_expired()
            entry = self._store.get(key)
            if entry is None:
                return None
            if ex is not None:
                entry.expires_at = self._now() + ex
                self._expiries.upsert(key, entry.expires_at)
            elif px is not None:
                entry.expires_at = self._now() + (px / 1000.0)
                self._expiries.upsert(key, entry.expires_at)
            return entry.value

    def set(
        self,
        key: str,
        value: object,
        ex: int | None = None,
        px: int | None = None,
        nx: bool = False,
        xx: bool = False,
        *args: object,
        **kwargs: object,
    ) -> object:
        """Store a value under a cache key."""
        _ = kwargs
        with self._mu:
            self._purge_expired()
            if nx and key in self._store:
                return False
            if xx and key not in self._store:
                return False
            expires_at: float | None = None
            if ex is None and args:
                ex = args[0]
            if ex is not None:
                expires_at = self._now() + ex
            elif px is not None:
                expires_at = self._now() + (px / 1000.0)
            self._save(key, self._encode(value), expires_at)
            return True

    def setex(self, key: str, time_in_seconds: int, value: object) -> object:
        """Store a cached value with an expiration."""
        return self.set(key, value, ex=time_in_seconds)

    def delete(self, *keys: str) -> int:
        """Delete values for the supplied keys."""
        deleted = 0
        with self._mu:
            self._purge_expired()
            for key in keys:
                if key in self._store:
                    deleted += 1
                    self._store.pop(key, None)
                    self._expiries.discard(key)
        return deleted

    def incr(self, key: str, amount: int = 1) -> int:
        """Increment the integer stored under a cache key."""
        with self._mu:
            self._purge_expired()
            entry = self._store.get(key)
            current_value = int(entry.value) if entry is not None else 0
            expires_at = entry.expires_at if entry is not None else None
            new_value = current_value + amount
            self._save(key, self._encode(new_value), expires_at)
            return new_value

    def ttl(self, key: str) -> int:
        """Return the remaining lifetime of a cache key."""
        with self._mu:
            self._purge_expired()
            entry = self._store.get(key)
            if entry is None:
                return -2
            if entry.expires_at is None:
                return -1
            remaining = int(entry.expires_at - self._now())
            return max(0, remaining)

    def lock(
        self,
        key: str,
        timeout: int | None = None,
        blocking_timeout: int | None = None,
        thread_local: bool = True,
    ) -> CacheLock:
        """Create a process-local fallback lock for the supplied key."""
        _ = (timeout, blocking_timeout, thread_local)
        return _InMemoryLock(self, key)

    def _checkout_lock_slot(self, key: str) -> _InMemoryLockSlot:
        """Return the shared slot for ``key`` and count the caller as a user."""
        with self._mu:
            slot = self._locks.get(key)
            if slot is None:
                slot = _InMemoryLockSlot(lock=threading.Lock())
                self._locks[key] = slot
            slot.users += 1
            return slot

    def _return_lock_slot(self, key: str, slot: _InMemoryLockSlot) -> None:
        """Stop counting one user and drop the slot once nobody holds or waits."""
        with self._mu:
            slot.users -= 1
            if slot.users <= 0 and self._locks.get(key) is slot:
                self._locks.pop(key, None)


class FallbackCacheProvider:
    """Cache provider that prefers Redis when configured, and falls back to a process-local in-memory cache when Redis is unavailable."""

    def __init__(self, primary: CacheProvider, fallback: CacheProvider) -> None:
        """Configure primary and fallback cache providers."""
        self._primary = primary
        self._fallback = fallback

    def _call(self, method: str, *args: object, **kwargs: object) -> object:
        primary_fn = getattr(self._primary, method)
        fallback_fn = getattr(self._fallback, method)
        try:
            return primary_fn(*args, **kwargs)
        except CacheUnavailableError:
            return fallback_fn(*args, **kwargs)
        except Exception:
            # Redis connectivity errors should not break core flows.
            return fallback_fn(*args, **kwargs)

    def get(self, key: str) -> object:
        """Return the stored value for a key."""
        return self._call("get", key)

    def getex(self, key: str, ex: int | None = None, px: int | None = None) -> object:
        """Return a cached value and update its expiration."""
        return self._call("getex", key, ex=ex, px=px)

    def set(
        self,
        key: str,
        value: object,
        ex: int | None = None,
        px: int | None = None,
        nx: bool = False,
        xx: bool = False,
        *args: object,
        **kwargs: object,
    ) -> object:
        """Store a value under a cache key."""
        return self._call(
            "set",
            key,
            value,
            *args,
            ex=ex,
            px=px,
            nx=nx,
            xx=xx,
            **kwargs,
        )

    def setex(self, key: str, time_in_seconds: int, value: object) -> object:
        """Store a cached value with an expiration."""
        return self._call("setex", key, time_in_seconds, value)

    def delete(self, *keys: str) -> int:
        """Delete values for the supplied keys."""
        return int(self._call("delete", *keys))

    def incr(self, key: str, amount: int = 1) -> int:
        """Increment the integer stored under a cache key."""
        return int(self._call("incr", key, amount))

    def ttl(self, key: str) -> int:
        """Return the remaining lifetime of a cache key."""
        return int(self._call("ttl", key))

    def lock(
        self,
        key: str,
        timeout: int | None = None,
        blocking_timeout: int | None = None,
        thread_local: bool = True,
    ) -> CacheLock:
        """Create a primary lock, falling back only when no primary is available."""
        lock_kwargs = {
            "timeout": timeout,
            "blocking_timeout": blocking_timeout,
            "thread_local": thread_local,
        }
        try:
            return self._primary.lock(key, **lock_kwargs)
        except CacheUnavailableError:
            return self._fallback.lock(key, **lock_kwargs)
        except Exception:
            return self._fallback.lock(key, **lock_kwargs)


_in_memory_cache = InMemoryCacheProvider()
redis_cache: CacheProvider = _DynamicRedisCacheProvider()
cache: CacheProvider = FallbackCacheProvider(redis_cache, _in_memory_cache)
