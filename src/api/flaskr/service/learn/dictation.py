"""Admit one transient transcription using the site model."""

from __future__ import annotations

import io
import wave
from concurrent.futures import Future
from threading import BoundedSemaphore, Thread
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
# Timed-out adapters keep their slot until they return. No queued PCM uploads.
_PROVIDER_CAPACITY = BoundedSemaphore(8)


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
    app: Flask, recording: FileStorage, transcribe: Transcriber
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
        raise_error("server.common.operationFailed")
    return result
