"""Check bounded, optional Opus uploads before quota and speech dispatch."""

from __future__ import annotations

import wave
from io import BytesIO

import pytest
from flaskr.service.common.models import ERROR_CODE
from flaskr.service.learn import dictation

from tests.service.learn import test_dictation_upload as upload

lesson = upload.lesson
runtime_dependencies = upload.runtime_dependencies


def _encode(samples: int, *, silent: bool = False) -> tuple[bytes, bytes]:
    if not dictation.supports_opus():
        pytest.skip("native libopus unavailable")
    import opuslib_next as opus

    encoder = opus.Encoder(16_000, 1, "audio")
    encoder.bitrate = 10_000
    encoder.vbr = False
    decoder = opus.Decoder(16_000, 1)
    data = bytes(1280) if silent else bytes(range(256)) * 5
    packets = bytearray(samples.to_bytes(4, "little"))
    decoded = bytearray()
    for offset in range(0, samples + encoder.lookahead, 640):
        used = max(0, min(640, samples - offset))
        frame = data[: used * 2].ljust(1280, b"\0")
        packet = encoder.encode(frame, 640)
        assert len(packet) == 50
        packets.extend(packet)
        decoded.extend(decoder.decode(packet, 640))
    start = encoder.lookahead * 2
    return bytes(packets), bytes(decoded[start : start + samples * 2])


def _file(body: bytes) -> tuple[BytesIO, str, str]:
    return BytesIO(body), "dictation.opus", "audio/x-shifu-opus"


@pytest.mark.parametrize("lesson", [False], indirect=True)
@pytest.mark.parametrize("samples", [4_000, 16_536, 16_537, 1_920_000])
def test_opus_preserves_duration_cuts_priming_and_trims_only_the_padding(
    lesson: upload.Lesson, samples: int
) -> None:
    body, decoded = _encode(samples)
    assert upload._read_publication(lesson)["dictation_opus"] is True
    response = lesson.upload(file=_file(body))
    assert response.get_json()["data"] == {"text": "Editable text."}
    lesson.redis.eval.assert_called_once()
    lesson.provider.assert_called_once()
    model, wav, _timeout = lesson.provider.call_args.args
    assert model == "selected"
    with wave.open(BytesIO(wav)) as audio:
        assert audio.getparams()[:4] == (1, 2, 16_000, samples)
        assert audio.readframes(samples) == decoded


def test_bad_opus_does_not_consume_quota_or_call_a_provider(
    lesson: upload.Lesson,
) -> None:
    valid, _ = _encode(4_000)
    silent, _ = _encode(4_000, silent=True)
    for invalid in (
        b"",
        b"\xff" * 4,
        (3_999).to_bytes(4, "little") + valid[4:],
        (1_920_001).to_bytes(4, "little") + valid[4:],
        valid[:3],
        valid[:-1],
        valid + b"x",
        valid[:-50],
        valid + valid[-50:],
        valid[:4] + b"\xff" * 50 + valid[54:],
        valid[:4] + bytes(50) + valid[54:],
        valid[:4] + b"\x03" + bytes(49) + valid[54:],
        silent,
    ):
        response = lesson.upload(file=_file(invalid))
        assert response.get_json()["code"] == ERROR_CODE["server.common.paramsError"]
    lesson.redis.eval.assert_not_called()
    lesson.provider.assert_not_called()


@pytest.mark.parametrize("lesson", [False], indirect=True)
def test_missing_native_codec_still_accepts_pcm(
    lesson: upload.Lesson, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dictation, "_opus", None)
    course = upload._read_publication(lesson)
    assert course["dictation_enabled"] is True
    assert course["dictation_opus"] is False
    assert lesson.upload(file=_file(upload.PCM)).get_json()["code"] != 0
    lesson.redis.eval.assert_not_called()
    lesson.provider.assert_not_called()
    assert lesson.upload().get_json()["code"] == 0
    lesson.provider.assert_called_once()
