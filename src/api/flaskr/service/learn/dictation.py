"""Admit one transient transcription using the site model."""

from __future__ import annotations

import io
import wave
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
from time import monotonic
from typing import TYPE_CHECKING

from flaskr.api.dictation import TranscriptionError
from flaskr.service.common.models import raise_error, raise_param_error

if TYPE_CHECKING:
    from flask import Flask
    from flaskr.api.dictation import Transcriber
    from werkzeug.datastructures import FileStorage

SAMPLE_RATE = 16_000
MAX_PCM_BYTES = SAMPLE_RATE * 2 * 120
MAX_MULTIPART_BYTES = MAX_PCM_BYTES + 64 * 1024
_MIN_PCM_BYTES = SAMPLE_RATE * 2 // 4
_EXECUTION_SECONDS = 30
# Bound both the worker count and admission. The executor queue alone is unbounded.
_MAX_IN_FLIGHT = 8
_PROVIDER_CAPACITY = BoundedSemaphore(_MAX_IN_FLIGHT)
_PROVIDERS = ThreadPoolExecutor(
    max_workers=_MAX_IN_FLIGHT, thread_name_prefix="dictation"
)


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


def _invoke(
    transcribe: Transcriber, wav: bytes, deadline: float
) -> str | TranscriptionError:
    # Keep sensitive SDK exceptions and their tracebacks out of the future.
    try:
        remaining = deadline - monotonic()
        if remaining <= 0:
            return TranscriptionError("timeout")
        text = transcribe(wav, remaining)
        if not isinstance(text, str):
            return TranscriptionError("invalid_response")
        return text.strip()
    except TranscriptionError as error:
        return TranscriptionError(error.category)
    except Exception:
        return TranscriptionError("unknown")
    finally:
        # A timed-out caller must not free a slot still doing provider I/O.
        _PROVIDER_CAPACITY.release()


def transcribe_recording(
    app: Flask, recording: FileStorage, transcribe: Transcriber
) -> str:
    """Validate PCM, admit one invocation and deliver only trimmed text."""
    wav = _validated_wav(recording)
    if not _PROVIDER_CAPACITY.acquire(blocking=False):
        raise_error("server.common.operationFailed")
    deadline = monotonic() + _EXECUTION_SECONDS
    try:
        pending = _PROVIDERS.submit(_invoke, transcribe, wav, deadline)
    except BaseException:
        _PROVIDER_CAPACITY.release()
        raise
    try:
        result = pending.result(timeout=max(0, deadline - monotonic()))
    except TimeoutError:
        result = None
    if result is None or monotonic() >= deadline:
        result = TranscriptionError("timeout")
    if isinstance(result, TranscriptionError):
        app.logger.warning("Dictation provider failed: %s", result.category)
        raise_error("server.common.operationFailed")
    return result
