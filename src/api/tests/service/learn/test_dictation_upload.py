"""Exercise the authenticated dictation endpoint with generated PCM and simulated speech."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import wave
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from threading import Event, Thread
from time import monotonic, sleep
from typing import TYPE_CHECKING
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from flaskr.api import dictation as adapters
from flaskr.api.dictation import TranscriptionError, TranscriptionResult
from flaskr.dao import db
from flaskr.dao.uow import unit_of_work
from flaskr.service.common.models import ERROR_CODE
from flaskr.service.learn import dictation
from flaskr.service.learn.agent.lesson_source import resolve_lesson_source
from flaskr.service.learn.agent.session_store import stage_lesson_attempt_source
from flaskr.service.learn.models import LearnGeneratedElement
from flaskr.service.order.consts import LEARN_STATUS_IN_PROGRESS, LEARN_STATUS_RESET
from flaskr.service.shifu.consts import ASK_MODE_DISABLE, ASK_MODE_ENABLE
from flaskr.service.shifu.models import AiCourseAuth, DraftShifu, PublishedShifu
from flaskr.service.shifu.shifu_publish_funcs import publish_shifu_draft
from flaskr.service.user.repository import create_user_entity
from flaskr.service.user.utils import generate_token
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from werkzeug.serving import make_server

from tests.common.fixtures.model_factories import (
    make_generated_element,
    make_progress_record,
)
from tests.service.learn import published_course

if TYPE_CHECKING:
    from flask import Flask
    from werkzeug.test import TestResponse

PCM = b"\x01\x02" * 4_000
runtime_dependencies = published_course.runtime_dependencies

ORIGIN = "https://learn.example.com"


@dataclass
class Lesson:
    """An authenticated learner and active saved control backed by the test app."""

    app: Flask
    course: str
    outline: str
    learner: str
    owner: str
    token: str
    progress: str
    anchor: str
    provider: Mock
    redis: Mock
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
            "anchor_element_bid": self.anchor,
            "preview_mode": str(self.preview).lower(),
            "input_kind": "interaction",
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
) -> Lesson:
    _ = runtime_dependencies
    preview = getattr(request, "param", True)
    course = published_course._seed_course(app, publish=False)
    learner, progress, anchor = (uuid4().hex for _ in range(3))
    scope = {
        "shifu_bid": course.course_bid,
        "outline_bid": course.outline_bid,
        "user_bid": learner,
    }
    with app.app_context(), unit_of_work():
        create_user_entity(user_bid=learner, identify=learner, nickname="Learner")
        token = generate_token(app, learner)
        draft = DraftShifu.query.filter_by(shifu_bid=course.course_bid).one()
        draft.dictation_enabled = True
        draft.dictation_model_slot = "2"
        draft.ask_enabled_status = ASK_MODE_DISABLE
        db.session.add(
            AiCourseAuth(
                course_id=course.course_bid, user_id=learner, auth_type="view", status=1
            )
        )
        db.session.add(
            make_progress_record(
                shifu_bid=scope["shifu_bid"],
                outline_item_bid=scope["outline_bid"],
                user_bid=learner,
                progress_record_bid=progress,
                status=LEARN_STATUS_IN_PROGRESS,
            )
        )
        db.session.add(
            make_generated_element(
                shifu_bid=scope["shifu_bid"],
                outline_item_bid=scope["outline_bid"],
                user_bid=learner,
                progress_record_bid=progress,
                element_bid=anchor,
                element_type="interaction",
                is_final=1,
                content_text="?[...Your answer]",
            )
        )
    if not preview:
        publish_shifu_draft(
            app, course.user_bid, course.course_bid, "", sync_summary=True
        )
    with app.app_context(), unit_of_work():
        source = resolve_lesson_source(app, **scope, preview_mode=preview)
        assert stage_lesson_attempt_source(**scope, source=source.source)

    send = Mock(return_value=TranscriptionResult("  Editable text.  "))
    monkeypatch.setitem(
        adapters._ADAPTERS,
        "simulated",
        lambda _read, model: lambda wav, timeout: send(model, wav, timeout),
    )
    monkeypatch.setitem(app.config, "DICTATION_ENABLED", "true")
    monkeypatch.setitem(app.config, "DICTATION_MODEL_1_ID", "simulated/default")
    monkeypatch.setitem(app.config, "DICTATION_MODEL_2_ID", "simulated/selected")
    monkeypatch.setitem(
        app.extensions, "dictation_catalog", app.extensions["dictation_catalog"]
    )
    adapters.register_dictation_catalog(app)
    redis = Mock()
    redis.eval.return_value = 1
    redis.ping.return_value = True
    monkeypatch.setattr(dictation, "get_redis_client", lambda: redis)
    return Lesson(
        app,
        course.course_bid,
        course.outline_bid,
        learner,
        course.user_bid,
        token,
        progress,
        anchor,
        send,
        redis,
        preview,
    )


def test_authentic_lesson_answer_uses_the_retained_binding_without_follow_ups(
    lesson: Lesson,
) -> None:
    response = lesson.upload(dictation_model="forged/secret", dictation_model_slot="1")
    assert response.get_json().get("data") == {"text": "Editable text."}, (
        response.get_json()
    )
    assert response.headers["Cache-Control"] == "no-store"
    lesson.provider.assert_called_once()
    model, wav, timeout = lesson.provider.call_args.args
    assert model == "selected"
    assert 29 < timeout <= 30
    with wave.open(BytesIO(wav)) as recording:
        assert recording.getparams()[:4] == (1, 2, 16_000, 4_000)
        assert recording.readframes(4_000) == PCM


def test_retained_availability_stays_current_and_respects_deployment_suspension(
    lesson: Lesson,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = f"/api/learn/shifu/{lesson.course}/records/{lesson.outline}?preview_mode=true"

    def read_record() -> dict:
        return (
            lesson.app.test_client()
            .get(
                url,
                base_url=ORIGIN,
                headers={"Token": lesson.token},
            )
            .get_json()["data"]
        )

    record = read_record()
    assert record["dictation_enabled"] is True
    assert record["elements"][0]["is_dictation_anchor"] is True

    lesson.redis.ping.side_effect = RedisConnectionError()
    assert read_record()["dictation_enabled"] is False

    monkeypatch.setitem(lesson.app.config, "DICTATION_ENABLED", "false")
    adapters.register_dictation_catalog(lesson.app)
    assert read_record()["dictation_enabled"] is False
    assert lesson.upload().get_json()["code"] != 0
    lesson.provider.assert_not_called()
    lesson.redis.eval.assert_not_called()


@pytest.mark.parametrize(
    "lesson", [True, False], indirect=True, ids=["preview", "published"]
)
def test_follow_up_uses_its_own_permission_and_the_retained_model(
    lesson: Lesson,
) -> None:
    response = lesson.upload(input_kind="follow_up")
    assert response.get_json()["code"] != 0
    lesson.provider.assert_not_called()
    lesson.redis.eval.assert_not_called()

    with lesson.app.app_context(), unit_of_work():
        model = DraftShifu if lesson.preview else PublishedShifu
        course = model.query.filter_by(shifu_bid=lesson.course, deleted=0).one()
        course.ask_enabled_status = ASK_MODE_ENABLE
    response = lesson.upload(input_kind="follow_up")
    assert response.get_json().get("data") == {"text": "Editable text."}, (
        response.get_json()
    )
    lesson.provider.assert_called_once()
    assert lesson.provider.call_args.args[0] == "selected"


@pytest.mark.parametrize("lesson", [False], indirect=True)
def test_republication_with_dictation_off_does_not_change_a_pinned_attempt(
    lesson: Lesson,
) -> None:
    with lesson.app.app_context(), unit_of_work():
        draft = DraftShifu.query.filter_by(shifu_bid=lesson.course, deleted=0).one()
        draft.dictation_enabled = False
        draft.dictation_model_slot = "1"
    publish_shifu_draft(lesson.app, lesson.owner, lesson.course, "", sync_summary=True)
    with lesson.app.app_context():
        latest = PublishedShifu.query.filter_by(
            shifu_bid=lesson.course, deleted=0
        ).one()
        assert not latest.dictation_enabled

    response = lesson.upload()
    assert response.get_json().get("data") == {"text": "Editable text."}, (
        response.get_json()
    )
    lesson.provider.assert_called_once()
    assert lesson.provider.call_args.args[0] == "selected"


@pytest.mark.parametrize(
    "fields",
    [
        {"input_kind": "unknown"},
        {"preview_mode": "unexpected"},
        {"anchor_element_bid": "missing"},
        {"origin": "https://unrelated.example"},
        {"token": "forged"},
        {"file": None},
    ],
)
def test_rejected_inputs_do_not_reserve_or_dispatch(
    lesson: Lesson, fields: dict
) -> None:
    assert lesson.upload(**fields).get_json()["code"] != 0
    lesson.redis.eval.assert_not_called()
    lesson.provider.assert_not_called()


@pytest.mark.parametrize(
    "control",
    [
        "?[Tea|Coffee]",
        "?[%{{sys_lesson_feedback_score}}1|2|...Feedback]",
        "?[Login//_sys_login|...Other]",
        "?[Print//_sys_print|...Other]",
    ],
)
def test_answer_requires_an_editable_non_system_input(
    lesson: Lesson, control: str
) -> None:
    with lesson.app.app_context(), unit_of_work():
        row = LearnGeneratedElement.query.filter_by(element_bid=lesson.anchor).one()
        row.content_text = control
    assert lesson.upload().get_json()["code"] != 0
    lesson.redis.eval.assert_not_called()
    lesson.provider.assert_not_called()


@pytest.mark.parametrize("case", ["revoked_preview", "disabled_course", "reset"])
def test_a_stale_or_unauthorized_control_cannot_dispatch(
    lesson: Lesson, case: str
) -> None:
    from flaskr.service.learn.models import LearnProgressRecord

    with lesson.app.app_context(), unit_of_work():
        if case == "revoked_preview":
            permission = AiCourseAuth.query.filter_by(
                course_id=lesson.course, user_id=lesson.learner
            ).one()
            permission.status = 0
        elif case == "disabled_course":
            course = DraftShifu.query.filter_by(shifu_bid=lesson.course).one()
            course.dictation_enabled = False
        else:
            progress = LearnProgressRecord.query.filter_by(
                progress_record_bid=lesson.progress
            ).one()
            progress.status = LEARN_STATUS_RESET
    assert lesson.upload().get_json()["code"] != 0
    lesson.redis.eval.assert_not_called()
    lesson.provider.assert_not_called()


@pytest.mark.parametrize(
    "pcm",
    [b"", PCM[:-2], PCM + b"x", bytes(len(PCM)), PCM * 481],
    ids=["empty", "short", "unaligned", "silence", "too-long"],
)
def test_pcm_must_fit_the_completed_recording_contract(
    lesson: Lesson, pcm: bytes
) -> None:
    assert lesson.upload(pcm).get_json()["code"] != 0
    lesson.redis.eval.assert_not_called()
    lesson.provider.assert_not_called()


@pytest.mark.parametrize("error", [None, RedisConnectionError, RedisTimeoutError])
def test_redis_outage_or_uncertain_admission_never_replays(
    lesson: Lesson,
    error: type[Exception] | None,
) -> None:
    if error is None:
        lesson.redis.eval.return_value = 0
    else:
        lesson.redis.eval.side_effect = error("synthetic")
    key = (
        "server.learn.dictationRateLimited"
        if error is None
        else "server.common.unknownError"
    )
    assert lesson.upload().get_json()["code"] == ERROR_CODE[key]
    lesson.redis.eval.assert_called_once()
    lesson.provider.assert_not_called()


@pytest.mark.parametrize(
    ("result", "data"),
    [
        (TranscriptionResult("   "), {"text": ""}),
        (TranscriptionError("rate_limited"), 4024),
        (TranscriptionError("timeout"), ERROR_CODE["server.common.unknownError"]),
        (
            ValueError("raw provider response SYNTHETIC_PRIVATE_TRANSCRIPT"),
            ERROR_CODE["server.common.unknownError"],
        ),
    ],
    ids=["no-speech", "provider-rate-limit", "timeout", "unexpected-error"],
)
def test_provider_terminal_outcomes_use_one_admission_and_one_invocation(
    lesson: Lesson,
    result: TranscriptionResult | Exception,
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
    lesson.redis.eval.assert_called_once()
    assert len(lesson.redis.method_calls) == 1
    lesson.provider.assert_called_once()
    assert "SYNTHETIC_PRIVATE_TRANSCRIPT" not in "".join(capfd.readouterr())


def test_service_deadline_discards_a_late_provider_result(
    lesson: Lesson,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dictation, "_EXECUTION_SECONDS", 0.15)
    entered, release, finished = Event(), Event(), Event()

    def finish_late(*_args: object) -> TranscriptionResult:
        entered.set()
        release.wait(5)
        finished.set()
        return TranscriptionResult("late transcript")

    lesson.provider.side_effect = finish_late
    try:
        start = monotonic()
        response = lesson.upload()
        assert entered.is_set()
        assert not finished.is_set()
        assert monotonic() - start < 2
        assert response.get_json()["code"] == ERROR_CODE["server.common.unknownError"]
        assert "late transcript" not in response.get_data(as_text=True)
    finally:
        release.set()
        assert finished.wait(2)
    lesson.redis.eval.assert_called_once()
    lesson.provider.assert_called_once()


@pytest.mark.parametrize("terminal", ["success", "adapter_failure", "input_failure"])
def test_multipart_spool_is_closed_and_bodies_stay_private(
    lesson: Lesson,
    terminal: str,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture,
) -> None:
    streams = []
    request_cls = lesson.app.request_class
    open_stream = request_cls._get_file_stream

    def capture_stream(request: object, *args: object, **kwargs: object) -> object:
        stream = open_stream(request, *args, **kwargs)
        streams.append(stream)
        return stream

    monkeypatch.setattr(request_cls, "_get_file_stream", capture_stream)
    lesson.provider.return_value = TranscriptionResult("SYNTHETIC_PRIVATE_TRANSCRIPT")
    if terminal == "adapter_failure":
        lesson.provider.side_effect = RuntimeError("SYNTHETIC_PRIVATE_TRANSCRIPT")
    data = b"SYNTHETIC_PRIVATE_PCM!" * 28_000
    if terminal == "input_failure":
        data += b"x"
    response = lesson.upload(data)
    assert (response.get_json()["code"] == 0) == (terminal == "success")
    assert response.headers["Cache-Control"] == "no-store"
    assert len(streams) == 1
    assert streams[0]._rolled
    assert streams[0].closed
    output = "".join(capfd.readouterr())
    assert "SYNTHETIC_PRIVATE_PCM" not in output
    assert "SYNTHETIC_PRIVATE_TRANSCRIPT" not in output


@pytest.mark.parametrize("nginx_config", ["nginx.conf", "nginx.dev.conf"])
def test_authenticated_multipart_and_disconnect_through_nginx(
    lesson: Lesson,
    nginx_config: str,
    tmp_path: Path,
) -> None:
    """Use a disposable gateway with the ordinary authenticated Flask entrypoint."""
    if os.getenv("RUN_DICTATION_GATEWAY_TESTS") != "1":
        pytest.skip(
            "Set RUN_DICTATION_GATEWAY_TESTS=1 to use local Docker and nginx:latest"
        )
    docker = shutil.which("docker") or str(Path.home() / ".docker/bin/docker")
    upstream = make_server("127.0.0.1", 0, lesson.app, threaded=True)
    gateway_name = f"dictation-test-{uuid4().hex[:12]}"
    config = Path(__file__).resolve().parents[5] / "docker" / nginx_config
    forwarded = tmp_path / "nginx.conf"
    forwarded.write_text(
        config.read_text().replace(":5800", f":{upstream.server_port}")
    )
    server = Thread(target=upstream.serve_forever, daemon=True)
    server.start()

    def run_docker(*args: str) -> str:
        return subprocess.run(
            [docker, *args],
            timeout=45,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    entered, release, completed = Event(), Event(), Event()

    def finish_after_client_leaves(*_args: object) -> TranscriptionResult:
        entered.set()
        release.wait(10)
        completed.set()
        return TranscriptionResult("Synthetic late result.")

    try:
        run_docker(
            "run",
            "-d",
            "--pull",
            "never",
            "--name",
            gateway_name,
            "-p",
            "127.0.0.1::8080",
            "--add-host",
            "ai-shifu-api:host-gateway",
            "--add-host",
            "ai-shifu-api-dev:host-gateway",
            "--add-host",
            "ai-shifu-web:host-gateway",
            "--add-host",
            "ai-shifu-web-dev:host-gateway",
            "-v",
            f"{forwarded}:/etc/nginx/nginx.conf:ro",
            "nginx:latest",
        )
        address = run_docker("port", gateway_name, "8080/tcp")
        origin = f"http://{address}"
        port = int(address.rsplit(":", 1)[1])
        url = f"{origin}/api/learn/shifu/{lesson.course}/follow-up/{lesson.outline}/transcription"
        headers = {"Origin": origin, "Token": lesson.token}
        fields = {
            "anchor_element_bid": lesson.anchor,
            "preview_mode": "true",
            "input_kind": "interaction",
        }
        with httpx.Client(timeout=10) as client:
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
                assert response.json().get("data") == {"text": "Editable text."}, (
                    response.text
                )
                assert response.headers["Cache-Control"] == "no-store"

            response = client.post(
                url,
                headers=headers,
                data=fields,
                files={"file": ("clip.pcm", PCM * 490, "audio/pcm")},
            )
            assert response.status_code == 413
            assert response.headers["Cache-Control"] == "no-store"
            assert lesson.provider.call_count == 2
            assert lesson.redis.eval.call_count == 2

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
            assert lesson.redis.eval.call_count == 3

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
    finally:
        release.set()
        subprocess.run(
            [docker, "rm", "-fv", gateway_name],
            check=False,
            timeout=45,
            capture_output=True,
        )
        upstream.shutdown()
        upstream.server_close()
        server.join(timeout=5)
