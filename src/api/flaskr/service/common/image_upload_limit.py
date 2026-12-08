"""Bound image files and limit upload attempts independently for each use."""

from __future__ import annotations

import time
from io import SEEK_END
from typing import TYPE_CHECKING, Literal

from flaskr.common.cache_provider import CacheUnavailableError, cache, redis_cache
from flaskr.common.config import get_redis_key_prefix
from flaskr.dao import get_redis_client
from flaskr.service.common.models import raise_error
from redis.exceptions import RedisError
from werkzeug.exceptions import RequestEntityTooLarge

if TYPE_CHECKING:
    from flask import Flask
    from werkzeug.datastructures import FileStorage

IMAGE_UPLOAD_MAX_BYTES = 10 * 1024 * 1024
IMAGE_MULTIPART_OVERHEAD = 64 * 1024
UPLOADS_PER_HOUR = 32
SECONDS_PER_HOUR = 3600


def validate_multipart_image_size(file: FileStorage) -> None:
    """Check the parsed upload size separately from the multipart allowance."""
    size = file.seek(0, SEEK_END)
    file.seek(0)
    if size > IMAGE_UPLOAD_MAX_BYTES:
        raise RequestEntityTooLarge


def reserve_image_upload(
    app: Flask, user_bid: str, *, purpose: Literal["learner", "course", "avatar"]
) -> None:
    """Charge one attempt before decoding or storing an image."""
    hour = int(time.time()) // SECONDS_PER_HOUR
    key = f"{get_redis_key_prefix(app)}{purpose}-image-upload:{user_bid}:{hour}"
    provider = redis_cache if get_redis_client() is not None else cache
    try:
        # The hour in the key fixes the window. Keep its counter until all
        # requests that could reference this window have finished.
        provider.set(key, 0, ex=2 * SECONDS_PER_HOUR, nx=True)
        count = provider.incr(key)
    except (CacheUnavailableError, RedisError):
        raise_error("server.common.operationFailed")
    if count > UPLOADS_PER_HOUR:
        raise_error("server.learn.imageUploadRateLimited")
