"""Check the authenticated smoke command without synthesizing speech or using a provider."""

import sys
from unittest.mock import Mock

import httpx
import pytest

from scripts import smoke_dictation


@pytest.fixture
def smoke(monkeypatch: pytest.MonkeyPatch) -> tuple[Mock, Mock]:
    audio = Mock(return_value=b"pcm")
    post = Mock(
        return_value=httpx.Response(
            200,
            request=httpx.Request("POST", "https://test.invalid"),
            headers={"Cache-Control": "no-store"},
            json={"code": 0, "data": {"text": "OK"}},
        )
    )
    monkeypatch.setenv("DICTATION_SMOKE_LEARNER_TOKEN", "synthetic")
    monkeypatch.setattr(smoke_dictation, "_synthetic_speech", audio)
    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(
        sys,
        "argv",
        ["smoke", "--live", "--course=c", "--lesson=l", "--anchor=a", "--origin"],
    )
    return audio, post


@pytest.mark.parametrize(
    "origin",
    [
        "http://speech.invalid",
        "http://localhost.example.com",
        "http://localhost@speech.invalid",
        "http://192.168.0.1:8000",
        "http://[::1]example.com",
        "http://localhost:invalid",
        "https://user:password@speech.invalid",
        "https://speech.invalid/path",
        "https://speech.invalid?query",
        "https://speech.invalid#fragment",
    ],
)
def test_reject_unsafe_origin_before_recording_or_sending_token(
    smoke: tuple[Mock, Mock], origin: str
) -> None:
    audio, post = smoke
    sys.argv.append(origin)
    with pytest.raises(SystemExit) as error:
        smoke_dictation.main()
    assert error.value.code == 2
    audio.assert_not_called()
    post.assert_not_called()


@pytest.mark.parametrize(
    "origin",
    [
        "https://speech.invalid/",
        "http://localhost:3000",
        "http://127.0.0.1",
        "http://[::1]:3000",
    ],
)
def test_smoke_sends_token_to_the_selected_origin_only(
    smoke: tuple[Mock, Mock], origin: str
) -> None:
    audio, post = smoke
    sys.argv.append(origin)
    assert smoke_dictation.main() == 0
    audio.assert_called_once()
    post.assert_called_once()
    assert (
        str(post.call_args.args[0])
        == origin.rstrip("/") + "/api/learn/shifu/c/follow-up/l/transcription"
    )
    assert post.call_args.kwargs["headers"]["Token"] == "synthetic"
    assert post.call_args.kwargs["follow_redirects"] is False
    if origin.startswith("http://"):
        assert post.call_args.kwargs["trust_env"] is False
