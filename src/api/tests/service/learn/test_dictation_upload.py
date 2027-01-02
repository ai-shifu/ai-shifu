"""Exercise the authenticated dictation endpoint with generated PCM and simulated speech."""

from __future__ import annotations

import asyncio
import os
import shutil
import socket
import subprocess
import sys
import wave
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from threading import BoundedSemaphore, Event, Thread, get_ident
from time import monotonic, sleep
from typing import TYPE_CHECKING
from unittest.mock import DEFAULT, Mock
from uuid import uuid4

import httpx
import pytest
from flaskr.api import dictation as adapters
from flaskr.api.dictation import TranscriptionError
from flaskr.api.dictation.http import deadline_transcriber
from flaskr.dao import db
from flaskr.dao.uow import unit_of_work
from flaskr.service.common.models import ERROR_CODE
from flaskr.service.config import config_overrides
from flaskr.service.learn import dictation, dictation_routes
from flaskr.service.metering.models import BillUsageRecord
from flaskr.service.shifu.consts import (
    ASK_MODE_DISABLE,
    UNIT_TYPE_VALUE_GUEST,
    UNIT_TYPE_VALUE_NORMAL,
    UNIT_TYPE_VALUE_TRIAL,
)
from flaskr.service.shifu.models import AiCourseAuth, DraftShifu, PublishedShifu
from flaskr.service.shifu.shifu_publish_funcs import publish_shifu_draft
from flaskr.service.user.repository import create_user_entity
from flaskr.service.user.utils import generate_token
from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from werkzeug.serving import make_server

from tests.service.learn import published_course

if TYPE_CHECKING:
    from collections.abc import Iterator

    from flask import Flask
    from werkzeug.test import TestResponse

PRIVATE_PCM = b"SYNTHETIC_PRIVATE_PCM"
PRIVATE_TRANSCRIPT = "SYNTHETIC_PRIVATE_TRANSCRIPT"
PCM = PRIVATE_PCM.ljust(8_000, b"\x01")  # 250 ms of 16 kHz PCM16.
runtime_dependencies = published_course.runtime_dependencies

ORIGIN = "https://learn.example.com"


@dataclass
class Lesson:
    """An authenticated learner without a saved attempt backed by the test app."""

    app: Flask
    course: str
    outline: str
    learner: str
    token: str
    provider: Mock
    preview: bool

    def upload(
        self,
        pcm: bytes = PCM,
        *,
        origin: str = ORIGIN,
        token: str | None = None,
        **fields: object,
    ) -> TestResponse:
        """Send the same multipart fields as the learner client."""
        url = f"/api/learn/shifu/{self.course}/follow-up/{self.outline}/transcription"
        data = {
            "file": (BytesIO(pcm), "synthetic.pcm", "audio/pcm"),
            "preview_mode": str(self.preview).lower(),
            **fields,
        }
        return self.app.test_client().post(
            url,
            data=data,
            base_url=ORIGIN,
            headers={"Origin": origin, "Token": self.token if token is None else token},
        )


@pytest.fixture
def lesson(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    runtime_dependencies: None,
) -> Iterator[Lesson]:
    _ = runtime_dependencies
    preview = getattr(request, "param", True)
    course = published_course._seed_course(app, publish=False)
    learner = uuid4().hex
    with app.app_context(), unit_of_work():
        create_user_entity(user_bid=learner, identify=learner, nickname="Learner")
        token = generate_token(app, learner)
        draft = DraftShifu.query.filter_by(shifu_bid=course.course_bid).one()
        draft.ask_enabled_status = ASK_MODE_DISABLE
        db.session.add(
            AiCourseAuth(
                course_id=course.course_bid, user_id=learner, auth_type="view", status=1
            )
        )
    if not preview:
        publish_shifu_draft(
            app, course.user_bid, course.course_bid, "", sync_summary=True
        )
    send = Mock(return_value="  Editable text.  ")
    monkeypatch.setitem(app.extensions, "dictation_model", send)
    yield Lesson(
        app,
        course.course_bid,
        course.outline_bid,
        learner,
        token,
        send,
        preview,
    )
    with app.app_context():
        assert BillUsageRecord.query.filter_by(shifu_bid=course.course_bid).count() == 0


def test_legacy_input_fields_cannot_select_a_model_or_target_a_question(
    lesson: Lesson,
) -> None:
    response = lesson.upload(
        dictation_model="forged/secret",
        anchor_element_bid="obsolete",
        input_kind="interaction",
    )
    assert response.get_json().get("data") == {"text": "Editable text."}, (
        response.get_json()
    )
    assert response.headers["Cache-Control"] == "no-store"
    lesson.provider.assert_called_once()
    wav, timeout = lesson.provider.call_args.args
    assert 29 < timeout <= 30
    with wave.open(BytesIO(wav)) as recording:
        assert recording.getparams()[:4] == (1, 2, 16_000, 4_000)
        assert recording.readframes(4_000) == PCM


@pytest.mark.parametrize(
    "lesson", [True, False], indirect=True, ids=["preview", "published"]
)
def test_dictation_releases_request_connection_before_provider_dispatch(
    lesson: Lesson,
) -> None:
    """The provider must not wait with a learner's database connection checked out."""
    with lesson.app.app_context(), unit_of_work():
        engine = db.engine

    request_thread = get_ident()
    checkouts = checkins = 0
    at_dispatch: list[tuple[int, int]] = []

    def checkout(_connection: object, _record: object, _proxy: object) -> None:
        nonlocal checkouts
        if get_ident() == request_thread:
            checkouts += 1

    def checkin(_connection: object, _record: object) -> None:
        nonlocal checkins
        if get_ident() == request_thread:
            checkins += 1

    def transcribe(*_args: object) -> str:
        at_dispatch.append((checkouts, checkins))
        return "Ready"

    lesson.provider.side_effect = transcribe
    event.listen(engine, "checkout", checkout)
    event.listen(engine, "checkin", checkin)
    try:
        response = lesson.upload()
    finally:
        event.remove(engine, "checkout", checkout)
        event.remove(engine, "checkin", checkin)
    assert response.get_json()["data"] == {"text": "Ready"}
    ((borrowed, returned),) = at_dispatch
    assert borrowed > 0
    assert returned == borrowed


def test_failed_session_release_stops_dictation_before_dispatch(
    lesson: Lesson, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed database release must not start a paid call or poison the next upload."""
    failure = OperationalError("ROLLBACK", None, RuntimeError("release failed"))

    def fail_on_release(app: Flask) -> adapters.Transcriber | None:
        # Target the authorized request session, leaving auth and teardown intact.
        session = db.session()
        close = Mock(wraps=session.close, side_effect=[failure, DEFAULT])
        patch.setattr(session, "close", close)
        return adapters.get_dictation_model(app)

    with monkeypatch.context() as patch:
        patch.setattr(dictation_routes, "get_dictation_model", fail_on_release)
        response = lesson.upload()
    lesson.provider.assert_not_called()
    assert response.get_json()["code"] == ERROR_CODE["server.common.unknownError"]

    assert lesson.upload().get_json()["data"] == {"text": "Editable text."}
    lesson.provider.assert_called_once()


@pytest.mark.parametrize(
    "lesson", [True, False], indirect=True, ids=["preview", "published"]
)
def test_site_model_returns_only_text_without_recording_usage(
    lesson: Lesson,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []

    async def exchange(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        await request.aread()
        calls.append(request)
        return httpx.Response(
            200, json={"text": "Private draft", "usage": {"total_tokens": 15}}
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    monkeypatch.setenv("GROQ_API_KEY", "test-groq-key")
    monkeypatch.setitem(
        lesson.app.config, "DICTATION_MODEL_ID", "groq/whisper-large-v3"
    )
    adapters.register_dictation(lesson.app)
    response = lesson.upload(dictation_model="openai/forged")
    assert response.get_json()["data"] == {"text": "Private draft"}
    (request,) = calls
    assert request.url.host == "api.groq.com"
    assert request.headers["authorization"] == "Bearer test-groq-key"
    assert PCM in request.content
    lesson.provider.assert_not_called()


@pytest.mark.parametrize("lesson", [False], indirect=True)
def test_site_model_adds_no_queries_to_reads(
    lesson: Lesson, monkeypatch: pytest.MonkeyPatch
) -> None:
    records = f"/records/{lesson.outline}"
    with lesson.app.app_context():
        engine = db.engine
    queries: list[str] = []

    def trace(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        if statement.lstrip().upper().startswith("SELECT"):
            queries.append(statement)

    def read() -> tuple[dict, dict, list[str]]:
        queries.clear()
        course = _read_publication(lesson)
        record = _read_publication(lesson, records)
        return course, record, list(queries)

    # Warm the session before comparing the same two requests.
    read()
    event.listen(engine, "before_cursor_execute", trace)
    try:
        with monkeypatch.context() as disabled:
            disabled.setitem(lesson.app.extensions, "dictation_model", None)
            off, history, baseline = read()
        on, active, actual = read()
    finally:
        event.remove(engine, "before_cursor_execute", trace)
    assert actual == baseline
    assert off["dictation_enabled"] is False
    assert on["dictation_enabled"] is True
    assert "dictation_enabled" not in history
    assert "dictation_enabled" not in active
    assert active["elements"] == history["elements"]
    lesson.provider.assert_not_called()


@pytest.mark.parametrize(
    "lesson", [True, False], indirect=True, ids=["preview", "published"]
)
def test_transcription_needs_no_attempt_and_never_reads_or_writes_teaching_state(
    lesson: Lesson,
) -> None:
    with lesson.app.app_context():
        engine = db.engine
    statements: list[str] = []

    def trace(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        statements.append(statement.lower())

    event.listen(engine, "before_cursor_execute", trace)
    try:
        response = lesson.upload()
    finally:
        event.remove(engine, "before_cursor_execute", trace)
    assert response.get_json().get("data") == {"text": "Editable text."}
    lesson.provider.assert_called_once()
    for table in (
        "learn_agent_sessions",
        "learn_progress_records",
        "learn_generated_elements",
        "learn_generated_blocks",
    ):
        assert not any(table in sql for sql in statements), table


def _read_publication(lesson: Lesson, suffix: str = "") -> dict:
    response = lesson.app.test_client().get(
        f"/api/learn/shifu/{lesson.course}{suffix}?preview_mode=false",
        base_url=ORIGIN,
        headers={"Token": lesson.token},
    )
    return response.get_json()["data"]


@pytest.mark.parametrize("lesson", [False], indirect=True)
@pytest.mark.parametrize("model_id", ["unregistered/model", "", "  "])
def test_invalid_or_missing_site_model_rejects_before_dispatch(
    lesson: Lesson, monkeypatch: pytest.MonkeyPatch, model_id: str
) -> None:
    monkeypatch.setitem(lesson.app.config, "DICTATION_MODEL_ID", model_id)
    adapters.register_dictation(lesson.app)
    assert _read_publication(lesson)["dictation_enabled"] is False
    rejected = lesson.upload().get_json()
    assert rejected["code"] == ERROR_CODE["server.learn.dictationUnavailable"]
    lesson.provider.assert_not_called()


@pytest.mark.parametrize("lesson", [False], indirect=True)
def test_site_suspension_only_changes_the_next_request(
    lesson: Lesson, monkeypatch: pytest.MonkeyPatch
) -> None:
    def suspend(*_args: object) -> str:
        monkeypatch.setitem(lesson.app.extensions, "dictation_model", None)
        return "In flight"

    lesson.provider.side_effect = suspend
    assert lesson.upload().get_json()["data"] == {"text": "In flight"}
    assert (
        lesson.upload().get_json()["code"]
        == ERROR_CODE["server.learn.dictationUnavailable"]
    )
    lesson.provider.assert_called_once()


@pytest.mark.parametrize(
    "fields",
    [
        {"preview_mode": "unexpected"},
        {"origin": "https://unrelated.example"},
        {"token": ""},
        {"token": "forged"},
        {"file": None},
    ],
)
def test_rejected_inputs_do_not_dispatch(lesson: Lesson, fields: dict) -> None:
    assert lesson.upload(**fields).get_json()["code"] != 0
    lesson.provider.assert_not_called()


def test_revoked_preview_cannot_dispatch(lesson: Lesson) -> None:
    with lesson.app.app_context(), unit_of_work():
        permission = AiCourseAuth.query.filter_by(
            course_id=lesson.course, user_id=lesson.learner
        ).one()
        permission.status = 0
    assert lesson.upload().get_json()["code"] != 0
    lesson.provider.assert_not_called()


@pytest.mark.parametrize("lesson", [False], indirect=True)
@pytest.mark.parametrize("case", ["hidden", "another-course"])
def test_lesson_must_be_visible_in_the_requested_course(
    lesson: Lesson, case: str
) -> None:
    from flaskr.service.shifu.models import PublishedOutlineItem

    if case == "hidden":
        with lesson.app.app_context(), unit_of_work():
            item = PublishedOutlineItem.query.filter_by(
                shifu_bid=lesson.course, outline_item_bid=lesson.outline, deleted=0
            ).one()
            item.hidden = 1
    else:
        lesson.outline = published_course._seed_course(
            lesson.app, publish=True
        ).outline_bid
    assert lesson.upload().get_json()["code"] != 0
    lesson.provider.assert_not_called()


@pytest.mark.parametrize(
    ("price", "lesson_type", "purchased", "allowed"),
    [
        pytest.param(0, UNIT_TYPE_VALUE_NORMAL, False, True, id="free"),
        pytest.param(10, UNIT_TYPE_VALUE_NORMAL, False, False, id="deleted-order"),
        pytest.param(10, UNIT_TYPE_VALUE_NORMAL, True, True, id="purchased"),
        pytest.param(10, UNIT_TYPE_VALUE_TRIAL, False, True, id="trial"),
        pytest.param(10, UNIT_TYPE_VALUE_GUEST, False, True, id="guest"),
        pytest.param(10, 499, False, False, id="unknown-type"),
    ],
)
@pytest.mark.parametrize("lesson", [False], indirect=True)
def test_dictation_matches_ordinary_lesson_access(
    lesson: Lesson, price: int, lesson_type: int, purchased: bool, allowed: bool
) -> None:
    from flaskr.service.order.consts import ORDER_STATUS_SUCCESS
    from flaskr.service.order.models import Order
    from flaskr.service.shifu.models import PublishedOutlineItem

    with lesson.app.app_context(), unit_of_work():
        course = PublishedShifu.query.filter_by(
            shifu_bid=lesson.course, deleted=0
        ).one()
        course.price = price
        outline = PublishedOutlineItem.query.filter_by(
            shifu_bid=lesson.course, outline_item_bid=lesson.outline, deleted=0
        ).one()
        outline.type = lesson_type
        if price:
            db.session.add(
                Order(
                    order_bid=uuid4().hex,
                    shifu_bid=lesson.course,
                    user_bid=lesson.learner,
                    status=ORDER_STATUS_SUCCESS,
                    deleted=0 if purchased else 1,
                )
            )

    response = lesson.upload().get_json()
    if allowed:
        assert response.get("data") == {"text": "Editable text."}
    else:
        assert response["code"] == ERROR_CODE["server.order.courseNotPaid"]
        lesson.provider.assert_not_called()


def test_accepts_the_longest_recording(lesson: Lesson) -> None:
    assert lesson.upload(PCM * 480).get_json()["data"] == {"text": "Editable text."}
    lesson.provider.assert_called_once()


@pytest.mark.parametrize(
    "pcm",
    [b"", PCM[:-2], PCM + b"x", bytes(len(PCM)), PCM * 480 + b"xx"],
    ids=["empty", "short", "unaligned", "silence", "too-long"],
)
def test_pcm_must_fit_the_completed_recording_contract(
    lesson: Lesson, pcm: bytes
) -> None:
    assert lesson.upload(pcm).get_json()["code"] != 0
    lesson.provider.assert_not_called()


def test_provider_throttling_only_fails_the_current_recording(lesson: Lesson) -> None:
    lesson.provider.side_effect = [TranscriptionError("rate_limited"), "Next draft"]
    first = lesson.upload().get_json()
    assert first["code"] == ERROR_CODE["server.common.unknownError"]
    lesson.provider.assert_called_once()
    assert lesson.upload().get_json()["data"] == {"text": "Next draft"}
    assert lesson.provider.call_count == 2


@pytest.mark.parametrize(
    ("result", "data"),
    [
        ("   ", {"text": ""}),
        (TranscriptionError("timeout"), ERROR_CODE["server.common.unknownError"]),
        (
            ValueError(f"raw provider response {PRIVATE_TRANSCRIPT}"),
            ERROR_CODE["server.common.unknownError"],
        ),
    ],
    ids=["no-speech", "timeout", "unexpected-error"],
)
def test_provider_terminal_outcomes_use_one_invocation(
    lesson: Lesson,
    result: str | Exception,
    data: dict | int,
    capfd: pytest.CaptureFixture,
) -> None:
    if isinstance(result, Exception):
        lesson.provider.side_effect = result
    else:
        lesson.provider.return_value = result
    response = lesson.upload()
    assert response.headers["Cache-Control"] == "no-store"
    assert response.get_json()["code" if isinstance(data, int) else "data"] == data
    lesson.provider.assert_called_once()
    assert PRIVATE_TRANSCRIPT not in "".join(capfd.readouterr())


@pytest.mark.parametrize(
    "blocking_resolver", [False, True], ids=["provider", "resolver"]
)
def test_service_deadline_discards_a_late_provider_result(
    lesson: Lesson,
    blocking_resolver: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dictation, "_EXECUTION_SECONDS", 0.15)
    capacity = BoundedSemaphore(1)
    monkeypatch.setattr(dictation, "_PROVIDER_CAPACITY", capacity)
    entered, release, finished = Event(), Event(), Event()

    def finish_late(*_args: object) -> str:
        entered.set()
        release.wait(5)
        finished.set()
        return "late transcript"

    async def exchange(_wav: bytes, _budget: float) -> str:
        # Cancellation cannot stop an in-progress DNS lookup.
        return await asyncio.to_thread(finish_late)

    lesson.provider.side_effect = (
        deadline_transcriber(exchange) if blocking_resolver else finish_late
    )
    try:
        start = monotonic()
        response = lesson.upload()
        assert entered.is_set()
        assert not finished.is_set()
        assert monotonic() - start < 2
        assert response.get_json()["code"] == ERROR_CODE["server.common.unknownError"]
        assert "late transcript" not in response.get_data(as_text=True)
        # The first provider is still running. Do not queue audio.
        assert lesson.upload().get_json()["code"] != 0
    finally:
        release.set()
        assert finished.wait(2)
    assert capacity.acquire(timeout=2)
    capacity.release()
    lesson.provider.assert_called_once()


def test_worker_start_after_deadline_never_calls_the_provider(
    lesson: Lesson, monkeypatch: pytest.MonkeyPatch
) -> None:
    release = Event()
    monkeypatch.setattr(dictation, "_EXECUTION_SECONDS", 0.01)
    with ThreadPoolExecutor(max_workers=1) as pool:
        monkeypatch.setattr(dictation, "_PROVIDERS", pool)
        pool.submit(release.wait, 5)
        try:
            assert (
                lesson.upload().get_json()["code"]
                == ERROR_CODE["server.common.unknownError"]
            )
        finally:
            release.set()
    lesson.provider.assert_not_called()


@pytest.fixture
def multipart_streams(lesson: Lesson, monkeypatch: pytest.MonkeyPatch) -> list:
    streams = []
    request_cls = lesson.app.request_class
    open_stream = request_cls._get_file_stream

    def capture_stream(request: object, *args: object, **kwargs: object) -> object:
        stream = open_stream(request, *args, **kwargs)
        streams.append(stream)
        return stream

    monkeypatch.setattr(request_cls, "_get_file_stream", capture_stream)
    return streams


def test_oversized_recording_is_rejected_by_the_api_before_multipart_parsing(
    lesson: Lesson,
    multipart_streams: list,
) -> None:
    # 120 seconds of mono PCM16 at 16 kHz plus the multipart allowance.
    response = lesson.upload(b"x" * (120 * 16_000 * 2 + 64 * 1024 + 1))
    assert response.status_code == 200
    assert response.get_json()["code"] == 413
    assert response.headers["Cache-Control"] == "no-store"
    assert not multipart_streams
    lesson.provider.assert_not_called()


@pytest.mark.parametrize(
    ("site", "origin", "configured", "token_header", "allowed"),
    [
        ("same-origin", f"{ORIGIN}:8443", "", None, True),
        ("same-site", f"{ORIGIN}:8080", "", None, False),
        ("cross-site", "https://unrelated.example", "", None, False),
        (None, ORIGIN, "", None, False),
        (None, ORIGIN, "", "current", True),
        (None, ORIGIN, "", "stale", False),
        (None, ORIGIN, f"{ORIGIN}:8443", None, False),
        (None, f"{ORIGIN}:8443", f"{ORIGIN}:8443", None, True),
    ],
)
def test_cookie_upload_through_the_standard_api_proxy(
    lesson: Lesson,
    monkeypatch: pytest.MonkeyPatch,
    site: str | None,
    origin: str,
    configured: str,
    token_header: str | None,
    allowed: bool,
) -> None:
    monkeypatch.setitem(lesson.app.config, "ENV", "production")
    monkeypatch.setitem(lesson.app.config, "TRUSTED_PROXY_CIDRS", "127.0.0.1/32")
    client = lesson.app.test_client()
    client.set_cookie("token", lesson.token, domain="learn.example.com")
    headers = {
        "Origin": origin,
        "X-Forwarded-Proto": "https",
        "X-Forwarded-Port": "8080",
    }
    if token_header:
        headers["Token"] = lesson.token if token_header == "current" else token_header
    if site:
        headers["Sec-Fetch-Site"] = site
    with config_overrides({"HOST_URL": configured}):
        response = client.post(
            f"/api/learn/shifu/{lesson.course}/follow-up/{lesson.outline}/transcription",
            base_url="http://learn.example.com",
            headers=headers,
            data={
                "preview_mode": "true",
                "file": (BytesIO(PCM), "clip.pcm", "audio/pcm"),
            },
        )
    assert response.headers["Cache-Control"] == "no-store"
    if allowed:
        assert response.get_json().get("data") == {"text": "Editable text."}
        lesson.provider.assert_called_once()
    else:
        assert response.get_json()["code"] == ERROR_CODE["server.common.paramsError"]
        lesson.provider.assert_not_called()


@pytest.mark.parametrize("terminal", ["success", "adapter_failure", "input_failure"])
def test_multipart_spool_is_closed_and_bodies_stay_private(
    lesson: Lesson,
    terminal: str,
    multipart_streams: list,
    capfd: pytest.CaptureFixture,
) -> None:
    lesson.provider.return_value = PRIVATE_TRANSCRIPT
    if terminal == "adapter_failure":
        lesson.provider.side_effect = RuntimeError(PRIVATE_TRANSCRIPT)
    data = PCM * 70
    if terminal == "input_failure":
        data += b"x"
    response = lesson.upload(data)
    assert (response.get_json()["code"] == 0) == (terminal == "success")
    assert response.headers["Cache-Control"] == "no-store"
    assert len(multipart_streams) == 1
    assert multipart_streams[0]._rolled
    assert multipart_streams[0].closed
    output = "".join(capfd.readouterr())
    assert PRIVATE_PCM.decode() not in output
    assert PRIVATE_TRANSCRIPT not in output


@pytest.mark.parametrize("nginx_config", ["nginx.conf", "nginx.dev.conf"])
def test_authenticated_multipart_and_disconnect_through_nginx(
    lesson: Lesson,
    nginx_config: str,
    request: pytest.FixtureRequest,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    multipart_streams: list,
    capfd: pytest.CaptureFixture,
) -> None:
    """Use a disposable gateway with the ordinary authenticated Flask entrypoint."""
    if os.getenv("RUN_DICTATION_GATEWAY_TESTS") != "1":
        pytest.skip(
            "Set RUN_DICTATION_GATEWAY_TESTS=1 to use local Docker and nginx:latest"
        )
    monkeypatch.setitem(lesson.app.config, "ENV", "production")
    lesson.provider.return_value = PRIVATE_TRANSCRIPT
    docker = shutil.which("docker") or str(Path.home() / ".docker/bin/docker")

    def run_docker(*args: str, check: bool = True) -> str:
        return subprocess.run(
            [docker, *args],
            timeout=45,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if args[0] == "logs" else subprocess.PIPE,
            text=True,
            check=check,
        ).stdout.strip()

    gateway_name = f"dictation-test-{uuid4().hex[:12]}"
    network = run_docker("network", "create", gateway_name)
    request.addfinalizer(lambda: run_docker("network", "rm", network))
    # Native Linux reaches the host through the bridge. Docker Desktop forwards
    # host-gateway connections from its VM to loopback on the host.
    bind_address, host = "127.0.0.1", "host-gateway"
    if sys.platform == "linux":
        bind_address = host = run_docker(
            "network", "inspect", "-f", "{{(index .IPAM.Config 0).Gateway}}", network
        )
    upstream = make_server(bind_address, 0, lesson.app, threaded=True)
    request.addfinalizer(upstream.server_close)
    config = Path(__file__).resolve().parents[5] / "docker" / nginx_config
    forwarded = tmp_path / "nginx.conf"
    forwarded.write_text(
        config.read_text().replace(":5800", f":{upstream.server_port}")
    )
    server = Thread(target=upstream.serve_forever, daemon=True)
    server.start()
    request.addfinalizer(lambda: run_docker("rm", "-fv", gateway_name, check=False))

    entered, release, completed = Event(), Event(), Event()

    def finish_after_client_leaves(*_args: object) -> str:
        entered.set()
        release.wait(10)
        completed.set()
        return PRIVATE_TRANSCRIPT

    try:
        run_docker(
            "run",
            "-d",
            "--pull",
            "never",
            "--name",
            gateway_name,
            "--network",
            network,
            "-p",
            "127.0.0.1::8080",
            "--add-host",
            f"ai-shifu-api:{host}",
            "--add-host",
            f"ai-shifu-api-dev:{host}",
            "--add-host",
            f"ai-shifu-web:{host}",
            "--add-host",
            f"ai-shifu-web-dev:{host}",
            "-v",
            f"{forwarded}:/etc/nginx/nginx.conf:ro",
            "nginx:latest",
        )
        peer = "127.0.0.1"
        if sys.platform == "linux":
            peer = run_docker(
                "inspect",
                "-f",
                "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}",
                gateway_name,
            )
        monkeypatch.setitem(lesson.app.config, "TRUSTED_PROXY_CIDRS", f"{peer}/32")
        address = run_docker("port", gateway_name, "8080/tcp")
        origin = f"http://{address}"
        port = int(address.rsplit(":", 1)[1])
        url = f"{origin}/api/learn/shifu/{lesson.course}/follow-up/{lesson.outline}/transcription"
        headers = {
            "Origin": origin,
            "Sec-Fetch-Site": "same-origin",
            "Token": lesson.token,
            "Forwarded": "host=unrelated.example",
            "X-Forwarded-Host": "unrelated.example",
            "X-Forwarded-Port": "1",
        }
        fields = {
            "preview_mode": "true",
        }
        with httpx.Client(timeout=10, trust_env=False) as client:
            for retry in range(20):
                try:
                    client.get(f"{origin}/api/health")
                    break
                except httpx.ConnectError:
                    if retry == 19:
                        raise
                    sleep(0.25)

            for pcm in (PCM * 70, PCM * 480):
                response = client.post(
                    url,
                    headers=headers,
                    data=fields,
                    files={"file": ("clip.pcm", pcm, "audio/pcm")},
                )
                assert response.json().get("data") == {"text": PRIVATE_TRANSCRIPT}, (
                    response.text
                )
                assert response.headers["Cache-Control"] == "no-store"

            response = client.post(
                url,
                headers=headers,
                data=fields,
                files={"file": ("clip.pcm", PCM * 490, "audio/pcm")},
            )
            assert response.status_code == 200
            assert response.json()["code"] == 413
            assert response.headers["Cache-Control"] == "no-store"
            assert lesson.provider.call_count == 2

            def assert_spools_clean(count: int) -> None:
                assert len(multipart_streams) == count
                assert all(
                    stream._rolled and stream.closed for stream in multipart_streams
                )
                assert (
                    run_docker(
                        "exec",
                        gateway_name,
                        "find",
                        "/var/cache/nginx/client_temp",
                        "-type",
                        "f",
                    )
                    == ""
                )

            assert_spools_clean(2)

            def abort_upload(*, after_dispatch: bool) -> None:
                upload = client.build_request(
                    "POST",
                    url,
                    headers=headers,
                    data=fields,
                    files={"file": ("clip.pcm", PCM * 480, "audio/pcm")},
                )
                body = upload.read()
                lines = [
                    f"POST {upload.url.raw_path.decode()} HTTP/1.1",
                    *(f"{key}: {value}" for key, value in upload.headers.items()),
                    "",
                    "",
                ]
                with socket.create_connection(
                    ("127.0.0.1", port), timeout=5
                ) as connection:
                    connection.sendall("\r\n".join(lines).encode("ascii"))
                    connection.sendall(body if after_dispatch else body[:640_000])
                    if after_dispatch:
                        assert entered.wait(5)

            lesson.provider.side_effect = finish_after_client_leaves
            abort_upload(after_dispatch=False)
            abort_upload(after_dispatch=True)
            release.set()
            assert completed.wait(5)
            assert lesson.provider.call_count == 3
            assert_spools_clean(3)

        output = "".join(capfd.readouterr()) + run_docker("logs", gateway_name)
        assert PRIVATE_PCM.decode() not in output
        assert PRIVATE_TRANSCRIPT not in output
    finally:
        release.set()
        upstream.shutdown()
        server.join(timeout=5)
