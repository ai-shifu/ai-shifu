"""Bound and transcribe one learner recording without storing learner audio."""

from __future__ import annotations

import io
import time
import wave
from typing import TYPE_CHECKING

from flaskr.common.cache_provider import CacheUnavailableError, cache, redis_cache
from flaskr.common.config import get_redis_key_prefix
from flaskr.dao import get_redis_client
from flaskr.service.common.models import raise_error, raise_param_error
from redis.exceptions import RedisError

if TYPE_CHECKING:
    from flask import Flask
    from flaskr.api.dictation import Transcriber
    from werkzeug.datastructures import FileStorage

SAMPLE_RATE = 16_000
MAX_PCM_BYTES = SAMPLE_RATE * 2 * 120
_MIN_PCM_BYTES = SAMPLE_RATE * 2 // 4
_USER_HOURLY_LIMIT = 30
_SITE_HOURLY_LIMIT = 600


def _reserve_recording(app: Flask, user_bid: str) -> None:
    """Limit paid attempts, including those discarded before submission."""
    counter = redis_cache if get_redis_client() is not None else cache
    prefix = f"{get_redis_key_prefix(app)}dictation:{int(time.time()) // 3600}"
    try:
        for scope, limit in (
            (f"user:{user_bid}", _USER_HOURLY_LIMIT),
            ("site", _SITE_HOURLY_LIMIT),
        ):
            key = f"{prefix}:{scope}"
            counter.set(key, 0, ex=7200, nx=True)
            if counter.incr(key) > limit:
                raise_error("server.learn.dictationRateLimited")
    except (CacheUnavailableError, RedisError):
        raise_error("server.common.operationFailed")


def transcribe_recording(
    app: Flask, user_bid: str, recording: FileStorage, transcribe: Transcriber
) -> str:
    """Accept only the capture worklet's fixed-rate signed mono PCM16 samples."""
    if recording.mimetype != "audio/pcm":
        raise_param_error("file")
    pcm = recording.read(MAX_PCM_BYTES + 1)
    if not _MIN_PCM_BYTES <= len(pcm) <= MAX_PCM_BYTES or len(pcm) % 2 or not any(pcm):
        raise_param_error("file")

    _reserve_recording(app, user_bid)
    # The server owns the WAV header. Client metadata cannot inflate duration.
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
        wav.writeframes(pcm)

    try:
        text = transcribe(buffer.getvalue())
    except Exception:
        # Drop provider exceptions before raising. They can carry learner data.
        text = None
    # A valid empty transcript means no speech. Keep provider errors distinct.
    if not isinstance(text, str):
        raise_error("server.common.operationFailed")
    return text.strip()
