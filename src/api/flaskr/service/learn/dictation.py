"""Admit one transient transcription using the site model."""

from __future__ import annotations

import io
import wave
from concurrent.futures import Future
from threading import BoundedSemaphore, Thread
from time import monotonic, time
from typing import TYPE_CHECKING

from flaskr.api.dictation import (
    TranscriptionError,
)
from flaskr.common.config import get_redis_key_prefix
from flaskr.dao import bounded_redis_client, get_redis_client
from flaskr.service.common.models import raise_error, raise_param_error
from redis.exceptions import RedisError

if TYPE_CHECKING:
    from flask import Flask
    from flaskr.api.dictation import Transcriber
    from werkzeug.datastructures import FileStorage

SAMPLE_RATE = 16_000
MAX_PCM_BYTES = SAMPLE_RATE * 2 * 120
MAX_MULTIPART_BYTES = MAX_PCM_BYTES + 64 * 1024
_MIN_PCM_BYTES = SAMPLE_RATE * 2 // 4
_EXECUTION_SECONDS = 30
# Timed-out adapters keep their slot until they return. No queued PCM uploads.
_PROVIDER_CAPACITY = BoundedSemaphore(8)
_RESERVE = """
local learner = tonumber(redis.call('GET', KEYS[1]) or '0')
local site = tonumber(redis.call('GET', KEYS[2]) or '0')
if not learner or not site then return -1 end
if learner >= tonumber(ARGV[1]) or site >= tonumber(ARGV[2]) then return 0 end
redis.call('MSET', KEYS[1], learner + 1, KEYS[2], site + 1)
redis.call('EXPIREAT', KEYS[1], ARGV[3])
redis.call('EXPIREAT', KEYS[2], ARGV[3])
return 1
"""


def reserve_dictation(app: Flask, user_bid: str) -> None:
    """Check and increment both fixed-hour limits with a single Redis command."""
    client = get_redis_client()
    hour = int(time()) // 3600
    # The hash tag keeps both keys in one slot on Redis Cluster.
    key = f"{get_redis_key_prefix(app)}{{dictation}}:{hour}"
    admitted = None
    try:
        if client is not None:
            with bounded_redis_client(client) as connection:
                admitted = connection.eval(
                    _RESERVE,
                    2,
                    f"{key}:learner:{user_bid}",
                    f"{key}:site",
                    app.config.get("DICTATION_USER_HOURLY_LIMIT", 30),
                    app.config.get("DICTATION_SITE_HOURLY_LIMIT", 600),
                    (hour + 1) * 3600,
                )
    except RedisError:
        # A timed out Redis exchange may have been applied. Never replay it.
        admitted = None
    if admitted == 0:
        raise_error("server.learn.dictationRateLimited")
    if admitted != 1:
        raise_error("server.common.operationFailed")


def _validated_wav(recording: FileStorage) -> bytes:
    try:
        if recording.mimetype != "audio/pcm":
            raise_param_error("file")
        pcm = recording.read(MAX_PCM_BYTES + 1)
        if (
            not _MIN_PCM_BYTES <= len(pcm) <= MAX_PCM_BYTES
            or len(pcm) % 2
            or not any(pcm)
        ):
            raise_param_error("file")
    finally:
        # Werkzeug may have spooled the multipart part. Release it before
        # handing the validated WAV to a provider.
        recording.close()
    with io.BytesIO() as buffer:
        with wave.open(buffer, "wb") as wav:
            wav.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
            wav.writeframes(pcm)
        return buffer.getvalue()


def transcribe_recording(
    app: Flask, user_bid: str, recording: FileStorage, transcribe: Transcriber
) -> str:
    """Validate PCM, admit one invocation and deliver only trimmed text."""
    wav = _validated_wav(recording)
    pending: Future[str | TranscriptionError] = Future()

    def run_provider() -> None:
        # Keep the slot until the transport actually stops, even after timeout.
        try:
            budget = deadline - monotonic()
            if budget <= 0:
                return
            text = transcribe(wav, budget)
            result = (
                text.strip()
                if isinstance(text, str)
                else TranscriptionError("invalid_response")
            )
        except TranscriptionError as error:
            result = TranscriptionError(error.category)
        except Exception:
            # Never retain an SDK traceback or sensitive locals in the future.
            result = TranscriptionError("unknown")
        finally:
            _PROVIDER_CAPACITY.release()
        if monotonic() < deadline:
            pending.set_result(result)

    if not _PROVIDER_CAPACITY.acquire(blocking=False):
        raise_error("server.common.operationFailed")
    try:
        reserve_dictation(app, user_bid)
        deadline = monotonic() + _EXECUTION_SECONDS
        Thread(target=run_provider, daemon=True, name="dictation-provider").start()
    except BaseException:
        _PROVIDER_CAPACITY.release()
        raise
    try:
        result = pending.result(timeout=max(0, deadline - monotonic()))
    except TimeoutError:
        result = TranscriptionError("timeout")
    if isinstance(result, TranscriptionError):
        app.logger.warning("Dictation provider failed: %s", result.category)
        if result.category == "rate_limited":
            raise_error("server.learn.dictationRateLimited")
        raise_error("server.common.operationFailed")
    return result
