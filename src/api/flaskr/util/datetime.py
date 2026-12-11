"""Provide datetime utilities."""

from datetime import UTC, datetime

# Sentinels for ordering and comparing the naive UTC timestamps stored in the
# database, used where a nullable column takes part in a sort key or a range
# check. They are naive on purpose: an aware sentinel raises `TypeError` as
# soon as it meets a stored value.
NAIVE_DATETIME_MIN = datetime.min  # noqa: DTZ901
NAIVE_DATETIME_MAX = datetime.max  # noqa: DTZ901


def now_utc() -> datetime:
    """Return the current UTC time as a naive datetime.

    The database stores UTC. Returning a naive (tz-unaware) value keeps the
    same semantics as ``datetime.utcnow()`` used elsewhere, so it can be
    compared with existing naive timestamps without raising. It is computed
    from ``timezone.utc`` so it does not depend on the process ``TZ`` setting.
    """
    return to_naive_utc(datetime.now(UTC))


def to_naive_utc(value: datetime) -> datetime:
    """Return a naive UTC datetime for storage and comparison.

    Naive values are already stored as UTC and are returned unchanged. A
    ``tzinfo`` whose ``utcoffset()`` returns ``None`` is naive too: converting
    it with ``astimezone()`` would use the host timezone. Aware values are
    converted to UTC before the timezone is removed.
    ``replace(tzinfo=None)`` on an aware datetime keeps the wall clock and
    drops the offset; this helper is the only place that removal is allowed.
    """
    if value.utcoffset() is None:
        if value.tzinfo is None:
            return value
        return value.replace(tzinfo=None)
    return value.astimezone(UTC).replace(tzinfo=None)


def parse_naive_utc(value: str, fmt: str) -> datetime:
    """Parse a timestamp string as UTC and return it as a naive datetime.

    The inbound counterpart of ``now_utc()``: API filters, CLI arguments and
    admin payloads carry no offset, and the stored timestamps they are compared
    with are naive UTC, so the parsed value has to stay naive as well.
    Propagates ``ValueError`` from ``datetime.strptime`` when the value does
    not match the format.
    """
    return datetime.strptime(value, fmt)  # noqa: DTZ007


def to_utc_iso(value: datetime | None) -> str | None:
    """Serialize a datetime to a UTC ISO 8601 string with a ``Z`` suffix.

    Mirrors the API fmt sink (``flaskr/route/common.py``): stored values are
    UTC, so naive datetimes are treated as UTC and aware datetimes converted to
    UTC. Use this for payloads that are pre-serialized to strings before the
    response sink (bypassing it), so the frontend can convert to the viewer's
    timezone via ``formatAdminUtcDateTime``. Returns ``None`` for ``None``.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
