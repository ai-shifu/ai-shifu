"""Time authenticated dictation locally, stopping at the provider HTTP boundary.

From src/api, run python -m pytest -q -s tests/service/learn/benchmark_dictation.py.
Set SHIFU48_TEST_REDIS_URL to a disposable Redis for real quota admission.
The default is eleven warm repetitions per case, configurable with DICTATION_RUNS.
Every sample includes the complete request body and SDK response handling.
The client upload, network and provider time are outside this Flask measurement.
"""

from __future__ import annotations

import base64
import io
import json
import os
import statistics
import time
import wave
from uuid import uuid4

import httpx
import pytest
from flaskr.api.dictation import register_dictation_catalog
from flaskr.dao import bounded_redis_client
from flaskr.dao.uow import unit_of_work
from flaskr.service.learn import dictation
from flaskr.service.shifu.consts import ASK_MODE_ENABLE
from flaskr.service.shifu.models import PublishedShifu
from redis import Redis
from werkzeug.datastructures import FileStorage
from werkzeug.test import encode_multipart

from tests.service.learn import test_dictation_upload as upload

lesson = upload.lesson
runtime_dependencies = upload.runtime_dependencies


def _verify_audio(request: httpx.Request, provider: str, pcm: bytes) -> None:
    if provider == "dashscope":
        body = json.loads(request.content)
        assert body["model"] == "benchmark"
        message = body["input"]["messages"][0]
        url = message["content"][0]["input_audio"]["data"]
        wav = base64.b64decode(url.split(",", 1)[1], validate=True)
    else:
        assert b"benchmark" in request.content
        start = request.content.index(b"RIFF")
        wav = request.content[start : start + len(pcm) + 44]
    with wave.open(io.BytesIO(wav)) as audio:
        assert audio.getparams()[:4] == (1, 2, 16000, len(pcm) // 2)
        assert audio.readframes(audio.getnframes()) == pcm


@pytest.mark.parametrize("lesson", [False], indirect=True)
@pytest.mark.parametrize("provider", ["openai", "dashscope"])
def test_dictation_latency(
    lesson: upload.Lesson, provider: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Time Flask request handling through delivery of the complete transcript."""
    app = lesson.app
    with app.app_context(), unit_of_work():
        course = PublishedShifu.query.filter_by(shifu_bid=lesson.course).one()
        course.ask_enabled_status = ASK_MODE_ENABLE
    redis_url = os.getenv("SHIFU48_TEST_REDIS_URL")
    if redis_url:
        client = Redis.from_url(redis_url, socket_timeout=1)
        monkeypatch.setattr(dictation, "get_redis_client", lambda: client)
        monkeypatch.setattr(dictation, "bounded_redis_client", bounded_redis_client)
    for key, value in {
        "DICTATION_MODEL_2_ID": f"{provider}/benchmark",
        "OPENAI_API_KEY": "synthetic",
        "OPENAI_BASE_URL": "https://speech.invalid/v1",
        "DASHSCOPE_API_KEY": "synthetic",
        "DASHSCOPE_WORKSPACE_ID": "synthetic",
        "REDIS_KEY_PREFIX": f"bench-{uuid4().hex}:",
        "DICTATION_USER_HOURLY_LIMIT": 100000,
        "DICTATION_SITE_HOURLY_LIMIT": 100000,
    }.items():
        monkeypatch.setitem(app.config, key, value)
    binding = time.perf_counter_ns()
    register_dictation_catalog(app)
    binding_ms = (time.perf_counter_ns() - binding) / 1e6
    sent = []
    transcript = "The complete test transcript."

    async def respond(_transport: object, request: httpx.Request) -> httpx.Response:
        await request.aread()
        sent.append(request)
        body = {"text": transcript}
        return httpx.Response(
            200, json={"output": body} if provider == "dashscope" else body
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    endpoint = (
        f"/api/learn/shifu/{lesson.course}/follow-up/{lesson.outline}/transcription"
    )
    browser = app.test_client()
    count = 0
    repeats = int(os.getenv("DICTATION_RUNS", "11"))
    assert repeats > 0
    for seconds in (10, 0.25, 120):
        size = int(32000 * seconds)
        pcm = (bytes(range(256)) * (size // 256 + 1))[:size]
        for kind in ("interaction", "follow_up"):
            boundary, body = encode_multipart(
                {
                    "anchor_element_bid": lesson.anchor,
                    "input_kind": kind,
                    "preview_mode": "false",
                    "file": FileStorage(
                        io.BytesIO(pcm), "dictation.pcm", content_type="audio/pcm"
                    ),
                }
            )
            samples = []
            for _ in range(repeats + 1):
                start = time.perf_counter_ns()
                response = browser.post(
                    endpoint,
                    data=body,
                    base_url=upload.ORIGIN,
                    headers={"Origin": upload.ORIGIN, "Token": lesson.token},
                    content_type=f"multipart/form-data; boundary={boundary}",
                )
                result = response.get_json()
                samples.append((time.perf_counter_ns() - start) / 1e6)
                assert response.status_code == 200
                assert result["code"] == 0, result
                assert result["data"] == {"text": transcript}
                assert len(sent) == 1
                _verify_audio(sent.pop(), provider, pcm)
                count += 1
                rows = upload._usage_rows(lesson, count)
                assert rows[-1].extra["outcome"] == "transcribed"
            first = samples.pop(0)
            print(
                "DICTATION",
                json.dumps(
                    {
                        "provider": provider,
                        "kind": kind,
                        "seconds": seconds,
                        "requests": repeats,
                        "errors": 0,
                        "verified_pcm_bytes": repeats * len(pcm),
                        "real_redis": bool(redis_url),
                        "binding_ms": binding_ms,
                        "warmup_ms": first,
                        "p50_ms": statistics.median(samples),
                        "samples_ms": samples,
                    }
                ),
                flush=True,
            )
    if redis_url:
        client.close()
    else:
        assert lesson.redis.eval.call_count == count
