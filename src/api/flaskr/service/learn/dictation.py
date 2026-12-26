"""Authorize a single transient transcription against the course's bound slot."""

from __future__ import annotations

import io
import wave
from concurrent.futures import CancelledError, Future
from dataclasses import dataclass
from threading import BoundedSemaphore, Lock, Thread
from time import monotonic, time
from typing import TYPE_CHECKING

from flaskr.api.dictation import (
    TranscriptionError,
    TranscriptionResult,
    get_dictation_catalog,
)
from flaskr.common.config import get_redis_key_prefix
from flaskr.dao import bounded_redis_client, get_redis_client
from flaskr.service.common.models import raise_error, raise_param_error
from flaskr.service.metering.api import UsageContext, record_transcription_usage
from flaskr.service.metering.consts import (
    BILL_USAGE_SCENE_PREVIEW,
    BILL_USAGE_SCENE_PROD,
)
from redis.exceptions import RedisError

try:
    import opuslib_next as _opus
except Exception:
    # The binding raises a plain Exception when native libopus is missing.
    _opus = None

if TYPE_CHECKING:
    from flask import Flask
    from flaskr.api.dictation import ResolvedDictationModel
    from flaskr.service.shifu.models import DraftShifu, PublishedShifu
    from werkzeug.datastructures import FileStorage

SAMPLE_RATE = 16_000
MAX_PCM_BYTES = SAMPLE_RATE * 2 * 120
MAX_MULTIPART_BYTES = MAX_PCM_BYTES + 64 * 1024
_MIN_PCM_BYTES = SAMPLE_RATE * 2 // 4
_OPUS_SAMPLE_COUNT_BYTES = 4
_OPUS_PACKET_BYTES = 50
_OPUS_PACKET_SAMPLES = 640
_OPUS_DELAY = 104  # 6.5 ms of encoder lookahead at 16 kHz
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


@dataclass(frozen=True)
class DictationContext:
    """Authorized learner, lesson and course revision context for execution."""

    user_bid: str
    shifu_bid: str
    outline_bid: str
    progress_record_bid: str
    preview_mode: bool


def dictation_model(
    app: Flask, course: DraftShifu | PublishedShifu
) -> ResolvedDictationModel | None:
    """Resolve a usable binding from the authorized course row."""
    if not getattr(course, "dictation_enabled", False):
        return None
    return get_dictation_catalog(app).resolve(course.dictation_model_slot).model


def dictation_available(app: Flask, course: DraftShifu | PublishedShifu) -> bool:
    """Check readiness without spending or promising a quota reservation."""
    if dictation_model(app, course) is None:
        return False
    client = get_redis_client()
    if client is None:
        return False
    try:
        with bounded_redis_client(client) as connection:
            return bool(connection.ping())
    except RedisError:
        return False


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


def supports_opus() -> bool:
    """Advertise compressed uploads only where they can be decoded."""
    return _opus is not None


def _read_opus(recording: FileStorage) -> bytes:
    if _opus is None:
        raise_param_error("file")
    samples = int.from_bytes(recording.read(_OPUS_SAMPLE_COUNT_BYTES), "little")
    if not _MIN_PCM_BYTES <= 2 * samples <= MAX_PCM_BYTES:
        raise_param_error("file")
    packets = (samples + _OPUS_DELAY + _OPUS_PACKET_SAMPLES - 1) // _OPUS_PACKET_SAMPLES
    size = packets * _OPUS_PACKET_BYTES
    data = recording.read(size + 1)
    if len(data) != size:
        raise_param_error("file")

    pcm = bytearray()
    try:
        decoder = _opus.Decoder(SAMPLE_RATE, 1)
        for i in range(0, size, _OPUS_PACKET_BYTES):
            packet = data[i : i + _OPUS_PACKET_BYTES]
            if packet[0] & 4:  # Stereo flag in the Opus TOC byte.
                raise_param_error("file")
            frame = decoder.decode(packet, _OPUS_PACKET_SAMPLES)
            if len(frame) != 2 * _OPUS_PACKET_SAMPLES:
                raise_param_error("file")
            pcm.extend(frame)
    except _opus.OpusError:
        raise_param_error("file")

    # Remove codec priming and the final packet's padding. A silent input
    # can decode to small nonzero samples due to quantization.
    audio = memoryview(pcm)[2 * _OPUS_DELAY : 2 * (_OPUS_DELAY + samples)]
    if not any(abs(sample) > 8 for sample in audio.cast("h")):
        raise_param_error("file")
    return bytes(audio)


def _validated_wav(recording: FileStorage) -> bytes:
    try:
        if recording.mimetype == "audio/x-shifu-opus":
            pcm = _read_opus(recording)
        elif recording.mimetype == "audio/pcm":
            pcm = recording.read(MAX_PCM_BYTES + 1)
        else:
            raise_param_error("file")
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


def _invoke(
    model: ResolvedDictationModel,
    wav: bytes,
    deadline: float,
    pending: Future[TranscriptionResult | TranscriptionError],
) -> TranscriptionResult | TranscriptionError | None:
    budget = deadline - monotonic()
    if budget <= 0:
        pending.cancel()
        return None
    if not pending.set_running_or_notify_cancel():
        return None
    try:
        result = model.transcribe(wav, budget)
    except TranscriptionError as error:
        result = TranscriptionError(error.category, error.usage)
    except Exception:
        # An adapter can raise arbitrary errors. Keep originals out of Future
        # objects and logs, including their traceback and audio locals.
        result = TranscriptionError("unknown")

    if not isinstance(result, (TranscriptionResult, TranscriptionError)):
        result = TranscriptionError("invalid_response")
    if isinstance(result, TranscriptionError):
        return result
    if not isinstance(result.text, str):
        return TranscriptionError("invalid_response", result.usage)
    return TranscriptionResult(result.text.strip(), result.usage)


def transcribe_recording(
    app: Flask,
    context: DictationContext,
    recording: FileStorage,
    model: ResolvedDictationModel,
) -> str:
    """Validate a recording, admit one invocation and deliver only trimmed text."""
    wav = _validated_wav(recording)
    if not _PROVIDER_CAPACITY.acquire(blocking=False):
        raise_error("server.common.operationFailed")
    pending: Future[TranscriptionResult | TranscriptionError] = Future()
    completion = Lock()

    def run_provider() -> None:
        nonlocal wav
        try:
            result = _invoke(model, wav, deadline, pending)
        finally:
            wav = b""
            _PROVIDER_CAPACITY.release()
        if result is None:
            return
        with completion:
            if monotonic() >= deadline:
                result = TranscriptionError("timeout", result.usage)
            pending.set_result(result)
        if isinstance(result, TranscriptionError):
            outcome = result.category
        else:
            outcome = "transcribed" if result.text else "no_speech"
        record_transcription_usage(
            app,
            UsageContext(
                user_bid=context.user_bid,
                shifu_bid=context.shifu_bid,
                outline_item_bid=context.outline_bid,
                progress_record_bid=context.progress_record_bid,
                usage_scene=(
                    BILL_USAGE_SCENE_PREVIEW
                    if context.preview_mode
                    else BILL_USAGE_SCENE_PROD
                ),
            ),
            provider=model.provider,
            model=model.model,
            outcome=outcome,
            usage=result.usage,
        )

    try:
        reserve_dictation(app, context.user_bid)
        deadline = monotonic() + _EXECUTION_SECONDS
        Thread(
            target=run_provider,
            daemon=True,
            name="dictation-provider",
        ).start()
    except BaseException:
        _PROVIDER_CAPACITY.release()
        raise
    try:
        result = pending.result(timeout=max(0, deadline - monotonic()))
    except (CancelledError, TimeoutError):
        with completion:
            if pending.done() and not pending.cancelled():
                result = pending.result()
            else:
                pending.cancel()
                result = TranscriptionError("timeout")
    if isinstance(result, TranscriptionError):
        app.logger.warning("Dictation provider failed: %s", result.category)
        if result.category == "rate_limited":
            raise_error("server.learn.dictationRateLimited")
        raise_error("server.common.operationFailed")
    return result.text
