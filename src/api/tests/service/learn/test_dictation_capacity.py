"""Exercise concurrent dictation requests without sending audio to a vendor."""

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Barrier, Event, current_thread

import pytest
from flask import Flask
from flaskr.service.common.models import AppError
from flaskr.service.learn.dictation import transcribe_recording
from werkzeug.datastructures import FileStorage


def test_saturated_provider_rejects_without_queuing_and_reuses_workers(
    app: Flask,
) -> None:
    entered = Barrier(9, timeout=5)
    workers = []

    def invoke() -> str:
        with app.app_context():
            pcm = FileStorage(BytesIO(b"01" * 4000), content_type="audio/pcm")
            return transcribe_recording(app, pcm, hold)

    def hold(_wav: bytes, _timeout: float) -> str:
        workers.append(current_thread())
        entered.wait()
        assert release.wait(5)
        return "ready"

    with ThreadPoolExecutor(max_workers=8) as callers:
        for _ in range(2):
            release = Event()
            batch = [callers.submit(invoke) for _ in range(8)]
            try:
                entered.wait()
                with pytest.raises(AppError):
                    invoke()
            finally:
                release.set()
            assert [call.result() for call in batch] == ["ready"] * 8

    assert len(workers) == 16
    assert len(set(workers)) == 8
