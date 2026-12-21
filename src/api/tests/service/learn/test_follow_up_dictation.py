"""Exercise dictation for follow-ups and lesson answers outside voice chat."""

import base64
import io
import os
import shutil
import subprocess
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from flask.testing import FlaskClient
from flaskr.api import dictation as providers
from flaskr.common import config, shifu_context
from flaskr.common.cache_provider import InMemoryCacheProvider
from flaskr.service.common.models import AppError
from flaskr.service.learn import follow_up_dictation as audio
from flaskr.service.learn import live_follow_up_routes as routes
from flaskr.service.shifu.consts import ASK_MODE_DISABLE
from werkzeug.test import TestResponse as HTTPResponse

from tests.service.learn.test_live_follow_up_routes import _route_app

URL = "/api/learn/shifu/course/follow-up/lesson/transcription"
PCM = b"\x00\x10" * 16000


RouteSetup = tuple[FlaskClient, Mock, Mock]


@pytest.fixture
def deployment() -> dict:
    return {
        "FOLLOW_UP_DICTATION_ENABLED": True,
        "FOLLOW_UP_DICTATION_MODEL": "openai/gpt-transcribe",
        "OPENAI_API_KEY": "test",
    }


@pytest.fixture
def setup(monkeypatch: pytest.MonkeyPatch, deployment: dict) -> RouteSetup:
    app = _route_app(monkeypatch, enabled=False)
    monkeypatch.setattr(shifu_context, "_get_shifu_creator_bid_cached", lambda *_: None)
    monkeypatch.setattr(config, "get_config", deployment.get)
    access = Mock()
    monkeypatch.setattr(routes, "_require_course_access", access)
    source = SimpleNamespace(
        progress_record_bid="record",
        course=SimpleNamespace(dictation_model=""),
        source=SimpleNamespace(preview_mode=False),
        structure=None,
    )
    monkeypatch.setattr(routes, "resolve_lesson_source", Mock(return_value=source))
    anchor = SimpleNamespace(
        progress_record_bid="record",
        element_type="interaction",
        is_final=1,
        content_text="?[...Your answer]",
    )
    monkeypatch.setattr(routes, "_load_anchor", Mock(return_value=anchor))
    monkeypatch.setattr(
        routes, "get_follow_up_info_v2", Mock(return_value=SimpleNamespace(ask_mode=1))
    )
    monkeypatch.setattr(audio, "get_redis_client", lambda: None)
    monkeypatch.setattr(audio, "cache", Mock(incr=Mock(return_value=1)))
    monkeypatch.setattr(
        providers,
        "get_litellm_params_and_model",
        Mock(return_value=({}, "gpt-transcribe", "openai")),
    )
    send = Mock(return_value=SimpleNamespace(text="  A question?  "))
    monkeypatch.setattr(providers.litellm, "transcription", send)
    return app.test_client(), access, send


def upload(
    client: FlaskClient,
    pcm: bytes = PCM,
    mime: str = "audio/pcm",
    origin: str = "http://localhost",
    host: str = "localhost",
    proto: str = "http",
    **fields: object,
) -> HTTPResponse:
    data = {
        "anchor_element_bid": "block",
        "file": (io.BytesIO(pcm), "input.pcm", mime),
        **fields,
    }
    return client.post(
        URL,
        data=data,
        headers={"Origin": origin, "Host": host, "X-Forwarded-Proto": proto},
    )


def test_transcription_is_private_and_independent_of_voice_chat(
    setup: RouteSetup,
) -> None:
    client, access, send = setup
    response = upload(client)
    assert response.headers["Cache-Control"] == "no-store"
    assert response.get_json()["data"] == {"text": "A question?"}
    assert access.call_args.kwargs == {
        "shifu_bid": "course",
        "outline_bid": "lesson",
        "user_bid": "user-1",
        "preview_mode": False,
    }
    providers.get_litellm_params_and_model.assert_called_once_with(
        "openai/gpt-transcribe"
    )
    send.assert_called_once()
    args = send.call_args.kwargs
    assert args["model"] == "gpt-transcribe"
    assert args["timeout"] == 30
    assert args["max_retries"] == 0
    name, data, mime = args["file"]
    assert name == "question.wav"
    assert mime == "audio/wav"
    with wave.open(io.BytesIO(data)) as wav:
        assert wav.getparams()[:4] == (1, 2, 16000, 16000)
        assert wav.readframes(16000) == PCM


@pytest.mark.parametrize(
    "prompt",
    [
        "?[%{{nickname}}...Your nickname]",
        "?[{{answer}}]",
        "?[...Any answer]",
        "?[{{choice}}Tea|Coffee|...Other]",
        "?[A||B||...Other]",
    ],
)
def test_lesson_answer_can_be_dictated_without_follow_ups(
    setup: RouteSetup, prompt: str
) -> None:
    client, access, send = setup
    routes.get_follow_up_info_v2.return_value.ask_mode = ASK_MODE_DISABLE
    routes._load_anchor.return_value.content_text = prompt
    response = upload(client, input_kind="interaction", anchor_element_bid="prompt")
    assert response.get_json()["data"] == {"text": "A question?"}
    access.assert_called_once()
    routes._load_anchor.assert_called_once_with(
        shifu_bid="course",
        outline_bid="lesson",
        user_bid="user-1",
        anchor_element_bid="prompt",
    )
    routes.get_follow_up_info_v2.assert_not_called()
    send.assert_called_once()
    # The same control does not grant follow-up access.
    with pytest.raises(AppError):
        upload(client, anchor_element_bid="prompt")
    send.assert_called_once()


@pytest.mark.parametrize(
    "overrides",
    [
        {"progress_record_bid": "old"},
        {"element_type": "text"},
        {"is_final": 0},
        {"content_text": "not an interaction"},
        {"content_text": "?[Choose|Skip]"},
        {"content_text": "?[%{{sys_lesson_feedback_score}}1|2|...Comment]"},
        {"content_text": "?[Pay//_sys_pay|...Other]"},
        {"content_text": "?[Login//_sys_login|...Other]"},
        {"content_text": "?[Next//_sys_next_chapter|...Other]"},
    ],
)
def test_answer_dictation_requires_an_active_free_text_control(
    setup: RouteSetup, overrides: dict[str, object]
) -> None:
    client, _, send = setup
    vars(routes._load_anchor.return_value).update(overrides)
    with pytest.raises(AppError):
        upload(client, input_kind="interaction")
    send.assert_not_called()
    audio.cache.incr.assert_not_called()


@pytest.mark.parametrize(
    "case",
    [
        "disabled",
        "anonymous",
        "course",
        "stale",
        "blocked",
        "unknown_kind",
        "rate",
        "site",
        "missing",
        "empty",
        "invalid",
        "short",
        "silent",
        "mime",
        "duplicate",
        "origin",
        "preview",
    ],
)
def test_no_paid_request_on_rejection(
    setup: RouteSetup, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    client, access, send = setup
    if case == "disabled":
        monkeypatch.setattr(config, "get_config", {}.get)
    if case == "anonymous":
        monkeypatch.setattr(routes, "_request_user_bid", lambda: "")
    if case == "course":
        access.side_effect = lambda *_args, **_kwargs: routes.raise_param_error(
            "shifu_bid"
        )
    if case == "stale":
        routes._load_anchor.return_value = SimpleNamespace(progress_record_bid="old")
    if case == "blocked":
        routes.get_follow_up_info_v2.return_value.ask_mode = ASK_MODE_DISABLE
    if case == "rate":
        audio.cache.incr.return_value = 31
    if case == "site":
        audio.cache.incr.side_effect = [1, 601]
    overrides = {
        "unknown_kind": {"input_kind": "other"},
        "missing": {"file": None},
        "empty": {"pcm": b""},
        "invalid": {"pcm": PCM + b"x"},
        "short": {"pcm": b"xx"},
        "silent": {"pcm": bytes(32000)},
        "mime": {"mime": "text/plain"},
        "duplicate": {
            "file": [
                (io.BytesIO(PCM), "a.pcm", "audio/pcm"),
                (io.BytesIO(PCM), "b.pcm", "audio/pcm"),
            ]
        },
        "origin": {"origin": "https://elsewhere.invalid"},
        "preview": {"preview_mode": "maybe"},
    }
    with pytest.raises(AppError) as exc:
        upload(client, **overrides.get(case, {}))
    if case in {"rate", "site"}:
        assert exc.value.code == 4024
    send.assert_not_called()


def test_route_checks_the_port_even_without_a_gateway(setup: RouteSetup) -> None:
    client, _, send = setup
    host = "localhost:8080"
    assert (
        upload(client, host=host, origin=f"http://{host}").get_json()["data"]["text"]
        == "A question?"
    )
    with pytest.raises(AppError):
        upload(client, host=host, origin="http://localhost:8081")
    send.assert_called_once()


@pytest.mark.parametrize("config_name", ["nginx.conf", "nginx.dev.conf"])
def test_dictation_through_nginx(setup: RouteSetup, config_name: str) -> None:
    """Exercise the shipped gateway with a remapped browser port, then the route."""
    client, _, send = setup
    docker = shutil.which("docker")
    if not docker:
        pytest.skip("Docker is required for the Nginx integration test")
    if (
        not os.getenv("CI")
        and subprocess.run(
            [docker, "image", "inspect", "nginx:latest"],
            check=False,
            capture_output=True,
            timeout=10,
        ).returncode
    ):
        pytest.skip("Start Docker and pull nginx:latest to run the gateway test")

    # Both proxy and upstream run on container loopback. The upstream echoes
    # the actual forwarded headers so Flask can check them without exposing a
    # test server on the host or giving the container access to the network.
    gateway = Path(__file__).resolve().parents[5] / "docker" / config_name
    probe = r"""
cat > /tmp/gateway.conf
cat > /etc/nginx/conf.d/echo.conf <<'EOF'
server {
    listen 5800;
    location / { return 200 "$http_host $http_origin $http_x_forwarded_proto\n"; }
}
EOF
nginx -c /tmp/gateway.conf >&2
for origin in http://localhost:18080 http://localhost:18081; do
    curl -fsS --max-time 5 -H "Host: localhost:18080" -H "Origin: $origin" \
        -X POST "http://127.0.0.1:8080$1"
done
"""
    result = subprocess.run(
        [
            docker,
            "run",
            "--rm",
            "-i",
            "--network=none",
            "--add-host=ai-shifu-api:127.0.0.1",
            "--add-host=ai-shifu-web:127.0.0.1",
            "--add-host=ai-shifu-api-dev:127.0.0.1",
            "--add-host=ai-shifu-web-dev:127.0.0.1",
            "--entrypoint=sh",
            "nginx:latest",
            "-ec",
            probe,
            "probe",
            URL,
        ],
        input=gateway.read_text(encoding="utf-8"),
        stdout=subprocess.PIPE,
        text=True,
        check=True,
        timeout=90,
    )
    matching, mismatching = result.stdout.splitlines()

    def submit(forwarded: str, expected_origin: str) -> HTTPResponse:
        host, origin, proto = forwarded.split()
        assert host == "localhost:18080"
        assert origin == expected_origin
        assert proto == "http"
        return upload(client, host=host, origin=origin, proto=proto)

    accepted = submit(matching, "http://localhost:18080")
    assert accepted.get_json()["data"]["text"] == "A question?"
    with pytest.raises(AppError):
        submit(mismatching, "http://localhost:18081")
    send.assert_called_once()


def test_paid_attempts_count_provider_errors_and_reset_on_the_hour(
    setup: RouteSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, send = setup
    clock = Mock(return_value=3599)
    monkeypatch.setattr(audio, "time", SimpleNamespace(time=clock))
    # Use the same counter semantics as a single-process installation.
    counter = InMemoryCacheProvider()
    monkeypatch.setattr(audio, "cache", counter)
    monkeypatch.setattr(audio, "get_redis_key_prefix", lambda _: "")
    counter.set("dictation:0:user:user-1", 29)
    counter.set("dictation:0:site", 599)
    send.side_effect = TimeoutError()
    with pytest.raises(AppError):
        upload(client)
    send.side_effect = None
    # A failed follow-up still consumes the attempt shared with lesson answers.
    with pytest.raises(AppError) as exc:
        upload(client, input_kind="interaction")
    assert exc.value.code == 4024
    send.assert_called_once()
    assert int(counter.get("dictation:0:site")) == 600
    clock.return_value = 3600
    assert upload(client).get_json()["data"]["text"] == "A question?"
    assert send.call_count == 2


def test_configured_redis_error_blocks_the_provider(
    setup: RouteSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, send = setup
    monkeypatch.setattr(audio, "get_redis_client", object)
    broken = Mock()
    broken.incr.side_effect = audio.RedisError()
    monkeypatch.setattr(audio, "redis_cache", broken)
    with pytest.raises(AppError):
        upload(client)
    send.assert_not_called()
    audio.cache.incr.assert_not_called()


def test_duration_and_request_limits(setup: RouteSetup) -> None:
    client, _, send = setup
    assert upload(client, PCM * 120).get_json()["data"]["text"] == "A question?"
    with pytest.raises(AppError):
        upload(client, PCM * 120 + b"xx")
    assert upload(client, PCM * 123).status_code == 413
    send.assert_called_once()


@pytest.mark.parametrize("result", ["", " "])
def test_empty_transcript_is_not_a_provider_failure(
    setup: RouteSetup, result: str
) -> None:
    client, _, send = setup
    send.return_value.text = result
    assert upload(client).get_json()["data"] == {"text": ""}
    send.assert_called_once()


@pytest.mark.parametrize("result", [None, TimeoutError("sensitive detail")])
def test_transcription_failures_are_sanitized(
    setup: RouteSetup, result: object, caplog: pytest.LogCaptureFixture
) -> None:
    client, _, send = setup
    if isinstance(result, Exception):
        send.side_effect = result
    else:
        send.return_value.text = result
    with pytest.raises(AppError) as exc:
        upload(client, preview_mode="true")
    assert "sensitive detail" not in str(exc.value) + caplog.text
    send.assert_called_once()


def test_deployment_switch_requires_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    values = {}
    monkeypatch.setattr(
        config, "get_config", lambda key, default=None: values.get(key, default)
    )
    assert providers.resolve_dictation_provider() is None
    values["FOLLOW_UP_DICTATION_ENABLED"] = True
    assert providers.resolve_dictation_provider() is None
    values["FOLLOW_UP_DICTATION_MODEL"] = "openai/gpt-transcribe"
    assert providers.resolve_dictation_provider() is None
    values["OPENAI_API_KEY"] = "test"
    for unavailable in ("", "other/gpt-transcribe", "openai/unknown"):
        values["FOLLOW_UP_DICTATION_MODEL"] = unavailable
        assert providers.resolve_dictation_provider() is None
    values["FOLLOW_UP_DICTATION_MODEL"] = "openai/gpt-transcribe"
    assert providers.resolve_dictation_provider() is not None
    values["FOLLOW_UP_DICTATION_ENABLED"] = "false"
    assert providers.resolve_dictation_provider() is None


@pytest.fixture
def qwen(monkeypatch: pytest.MonkeyPatch, deployment: dict) -> Mock:
    deployment.update(
        {
            "FOLLOW_UP_DICTATION_ENABLED": True,
            "FOLLOW_UP_DICTATION_MODEL": "dashscope/qwen-audio-3.1-asr-flash",
            "DASHSCOPE_API_KEY": "test-key",
            "DASHSCOPE_WORKSPACE_ID": "ws-example",
            "DASHSCOPE_API_BASE": "https://text.invalid/compatible-mode/v1",
        }
    )
    response = Mock()
    response.json.return_value = {
        "output": {"text": "  Full answer.  ", "sentence": {"text": "Last sentence."}}
    }
    post = Mock(return_value=response)
    monkeypatch.setattr("httpx.post", post)
    return post


@pytest.mark.parametrize("kind", ["interaction", "follow_up"])
def test_qwen_sends_only_the_completed_wav(
    setup: RouteSetup, qwen: Mock, kind: str
) -> None:
    client, _, openai = setup
    response = upload(client, PCM * 120, input_kind=kind)
    assert response.headers["Cache-Control"] == "no-store"
    assert response.get_json()["data"] == {"text": "Full answer."}
    openai.assert_not_called()
    qwen.assert_called_once()
    assert qwen.call_args.args == (
        "https://ws-example.cn-beijing.maas.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation",
    )
    kwargs = qwen.call_args.kwargs
    assert kwargs["headers"] == {"Authorization": "Bearer test-key"}
    assert kwargs["timeout"] == 30
    payload = kwargs["json"]
    uri = payload["input"]["messages"][0]["content"][0]["input_audio"]["data"]
    assert payload == {
        "model": "qwen-audio-3.1-asr-flash",
        "input": {
            "messages": [
                {
                    "role": "user",
                    "content": [{"type": "input_audio", "input_audio": {"data": uri}}],
                }
            ]
        },
        "parameters": {"format": "wav", "sample_rate": "16000"},
    }
    prefix, encoded = uri.split(",", 1)
    assert prefix == "data:audio/wav;base64"
    with wave.open(io.BytesIO(base64.b64decode(encoded, validate=True))) as wav:
        assert wav.getparams()[:4] == (1, 2, 16000, 16000 * 120)
        assert wav.readframes(wav.getnframes()) == PCM * 120
    qwen.return_value.raise_for_status.assert_called_once()


@pytest.mark.parametrize("kind", ["interaction", "follow_up"])
@pytest.mark.parametrize("preview", ["true", "false"])
def test_attempt_model_overrides_deployment_and_client_input(
    setup: RouteSetup, qwen: Mock, deployment: dict, kind: str, preview: str
) -> None:
    client, _, openai = setup
    deployment["FOLLOW_UP_DICTATION_MODEL"] = config.OPENAI_DICTATION_MODEL
    course = routes.resolve_lesson_source.return_value.course
    course.dictation_model = config.QWEN_DICTATION_MODEL
    fields = {
        "input_kind": kind,
        "preview_mode": preview,
        "dictation_model": config.OPENAI_DICTATION_MODEL,
    }
    assert upload(client, **fields).get_json()["data"] == {"text": "Full answer."}
    assert routes.resolve_lesson_source.call_args.kwargs["preview_mode"] == (
        preview == "true"
    )
    qwen.assert_called_once()
    openai.assert_not_called()

    deployment["DASHSCOPE_API_KEY"] = ""
    with pytest.raises(AppError):
        upload(client, **fields)
    assert audio.cache.incr.call_count == 2
    qwen.assert_called_once()
    openai.assert_not_called()


def test_explicit_openai_overrides_qwen_default(setup: RouteSetup, qwen: Mock) -> None:
    client, _, openai = setup
    routes.resolve_lesson_source.return_value.course.dictation_model = (
        config.OPENAI_DICTATION_MODEL
    )
    assert upload(client).get_json()["data"] == {"text": "A question?"}
    openai.assert_called_once()
    qwen.assert_not_called()


@pytest.mark.parametrize(
    ("status", "code", "message"),
    [
        (400, "Arrearage", "Access denied"),
        (400, "InvalidParameter", "ASR_RESPONSE_HAVE_NO_WORDS"),
        (401, "InvalidApiKey", "invalid credentials"),
        (429, "Throttling", "rate limit"),
        (500, "CLIENT_ERROR", "ASR_RESPONSE_HAVE_NO_WORDS"),
        (503, "ServiceUnavailable", "unavailable"),
    ],
)
def test_qwen_errors_are_not_silence(
    setup: RouteSetup, qwen: Mock, status: int, code: str, message: str
) -> None:
    client, _, openai = setup
    qwen.return_value = httpx.Response(
        status,
        request=httpx.Request("POST", "https://example.invalid"),
        json={"code": code, "message": message},
    )
    with pytest.raises(AppError) as exc:
        upload(client)
    assert message not in str(exc.value)
    qwen.assert_called_once()
    openai.assert_not_called()


@pytest.mark.parametrize("no_words", [True, False])
def test_qwen_no_speech_is_quiet_and_still_counts_as_one_upload(
    setup: RouteSetup, qwen: Mock, no_words: bool
) -> None:
    client, _, openai = setup
    if no_words:
        qwen.return_value.status_code = 400
        qwen.return_value.raise_for_status.side_effect = ValueError("no words")
        qwen.return_value.json.return_value = {
            "code": "CLIENT_ERROR",
            "message": "ASR_RESPONSE_HAVE_NO_WORDS",
        }
    else:
        qwen.return_value.json.return_value = {"output": {"text": " "}}
    assert upload(client, input_kind="interaction").get_json()["data"] == {"text": ""}
    qwen.assert_called_once()
    openai.assert_not_called()
    assert audio.cache.incr.call_count == 2


@pytest.mark.parametrize("failure", ["timeout", "status", "malformed", "type"])
def test_qwen_failure_does_not_retry_or_forward_audio(
    setup: RouteSetup, qwen: Mock, failure: str, caplog: pytest.LogCaptureFixture
) -> None:
    client, _, openai = setup
    if failure == "timeout":
        qwen.side_effect = TimeoutError("sensitive detail")
    elif failure == "status":
        qwen.return_value.status_code = 400
        qwen.return_value.json.return_value = {
            "code": "CLIENT_ERROR",
            "message": "other",
        }
        qwen.return_value.raise_for_status.side_effect = ValueError("sensitive detail")
    elif failure == "malformed":
        qwen.return_value.json.return_value = {"message": "sensitive detail"}
    else:
        qwen.return_value.json.return_value = {"output": {"text": ["sensitive detail"]}}
    with pytest.raises(AppError) as exc:
        upload(client)
    assert "sensitive detail" not in str(exc.value) + caplog.text
    assert exc.value.__context__ is None
    qwen.assert_called_once()
    openai.assert_not_called()
    assert audio.cache.incr.call_count == 2


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("DASHSCOPE_API_KEY", " "),
        ("DASHSCOPE_WORKSPACE_ID", ""),
        ("DASHSCOPE_WORKSPACE_ID", "unsafe.example/path"),
        ("DASHSCOPE_WORKSPACE_ID", "invalid@host"),
        ("FOLLOW_UP_DICTATION_MODEL", "dashscope/qwen-max"),
        ("FOLLOW_UP_DICTATION_ENABLED", "false"),
    ],
)
def test_qwen_unavailable_before_quota(
    setup: RouteSetup, qwen: Mock, deployment: dict, key: str, value: str
) -> None:
    client, _, openai = setup
    deployment[key] = value
    assert providers.resolve_dictation_provider() is None
    with pytest.raises(AppError):
        upload(client)
    audio.cache.incr.assert_not_called()
    qwen.assert_not_called()
    openai.assert_not_called()


def test_qwen_uses_existing_learner_quota(setup: RouteSetup, qwen: Mock) -> None:
    client, _, openai = setup
    audio.cache.incr.return_value = 31
    with pytest.raises(AppError) as exc:
        upload(client)
    assert exc.value.code == 4024
    qwen.assert_not_called()
    openai.assert_not_called()


def test_qwen_uses_shared_key_without_openai(
    setup: RouteSetup, qwen: Mock, deployment: dict
) -> None:
    client, _, openai = setup
    del deployment["OPENAI_API_KEY"]
    deployment["QWEN_API_KEY"] = "old"
    assert upload(client).get_json()["data"] == {"text": "Full answer."}
    assert qwen.call_args.kwargs["headers"] == {"Authorization": "Bearer test-key"}
    del deployment["DASHSCOPE_API_KEY"]
    assert upload(client).get_json()["data"] == {"text": "Full answer."}
    assert qwen.call_args.kwargs["headers"] == {"Authorization": "Bearer old"}
    openai.assert_not_called()
