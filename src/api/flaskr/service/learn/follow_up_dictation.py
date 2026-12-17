"""Bound and transcribe one learner recording without storing learner audio."""

from __future__ import annotations

import io
import time
import wave
from typing import TYPE_CHECKING

import litellm
from flaskr.api.llm import get_litellm_params_and_model
from flaskr.common.cache_provider import CacheUnavailableError, cache, redis_cache
from flaskr.common.config import FOLLOW_UP_DICTATION_MODEL_ID, get_redis_key_prefix
from flaskr.dao import get_redis_client
from flaskr.service.common.models import raise_error, raise_param_error
from redis.exceptions import RedisError

if TYPE_CHECKING:
    from flask import Flask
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


def transcribe_recording(app: Flask, user_bid: str, recording: FileStorage) -> str:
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

    params, model, provider = get_litellm_params_and_model(FOLLOW_UP_DICTATION_MODEL_ID)
    if provider != "openai" or params is None:
        raise_error("server.common.operationFailed")
    try:
        result = litellm.transcription(
            model=model,
            file=("question.wav", buffer.getvalue(), "audio/wav"),
            timeout=30,
            max_retries=0,
            **params,
        )
        text = result.text
    except Exception:
        # Provider exceptions can contain request or transcript content.
        raise_error("server.common.operationFailed")
    if not isinstance(text, str) or not text.strip():
        raise_error("server.common.operationFailed")
    return text.strip()
