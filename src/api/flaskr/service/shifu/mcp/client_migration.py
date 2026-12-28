"""Retain only valid legacy MCP registrations during the client ID upgrade."""

import json
import re

from flask import Flask
from redis.exceptions import ResponseError

from . import oauth


def _legacy_registration(app: Flask, key: str, raw: bytes | str | None) -> bool:
    if not raw:
        return False
    try:
        record = json.loads(raw)
    except (ValueError, RecursionError):
        return False
    if not isinstance(record, dict) or record.keys() != {"uris", "name"}:
        return False
    uris, name = record.get("uris"), record.get("name")
    if (
        not isinstance(name, str)
        or len(name) > 128
        or not isinstance(uris, list)
        or not 1 <= len(uris) <= oauth.MAX_REDIRECTS
        or not all(isinstance(uri, str) and len(uri) <= 512 for uri in uris)
    ):
        return False
    # The new, temporary compatibility entries use the same value shape.
    legacy = oauth._legacy_client_id(name, uris)
    return key == oauth._key(app, "client", legacy) and any(
        oauth._allowed_callback(app, uri, name) for uri in uris
    )


def persist_mcp_clients(app: Flask, *, dry_run: bool) -> dict[str, int]:
    """Drop only the TTL of live, approved registrations from the old release."""
    prefix = f"{oauth.resource(app)}:client:"
    # Redis MATCH treats brackets in an IPv6 origin as a glob character class.
    pattern = re.sub(r"([\\?*\[\]])", r"\\\1", prefix) + "*"
    cache = oauth._db()
    counts = {"scanned": 0, "eligible": 0, "persisted": 0}
    for item in cache.scan_iter(match=pattern, count=100):
        counts["scanned"] += 1
        try:
            key = item.decode() if isinstance(item, bytes) else item
            if not key.startswith(prefix):
                continue
            raw = cache.get(key)
        except UnicodeDecodeError:
            continue
        except ResponseError as error:
            if str(error).startswith("WRONGTYPE"):
                continue
            raise
        if not _legacy_registration(app, key, raw) or cache.ttl(key) < 0:
            continue
        counts["eligible"] += 1
        # PERSIST cannot recreate a registration that expired during the scan.
        if not dry_run and cache.persist(key):
            counts["persisted"] += 1
    return counts
