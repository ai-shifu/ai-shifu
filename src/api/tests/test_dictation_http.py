"""Check the TLS and request boundaries of both dictation transports."""

import shutil
import ssl
from pathlib import Path

import certifi
import httpx
import pytest
from flaskr.api.dictation import TranscriptionError
from flaskr.api.dictation.contracts import AdapterFactory
from flaskr.api.dictation.dashscope import bind_dashscope
from flaskr.api.dictation.openai import bind_openai


@pytest.mark.parametrize("bind", [bind_openai, bind_dashscope])
def test_reuse_trust_roots_but_never_cookies_or_replaced_ca_files(
    bind: AdapterFactory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = tmp_path / "roots.pem"
    shutil.copyfile(certifi.where(), bundle)
    monkeypatch.delenv("SSLKEYLOGFILE", raising=False)
    monkeypatch.setenv("SSL_CERT_DIR", str(tmp_path))
    monkeypatch.setenv("SSL_CERT_FILE", str(bundle))
    contexts = []
    directories = []
    cookies = []
    load = ssl.SSLContext.load_verify_locations

    def load_roots(
        context: ssl.SSLContext,
        cafile: str | None = None,
        capath: str | None = None,
        cadata: str | bytes | None = None,
    ) -> None:
        if cafile and Path(cafile) == bundle:
            contexts.append(context)
        if capath:
            directories.append(capath)
        load(context, cafile, capath, cadata)

    async def exchange(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        cookies.append(request.headers.get("cookie"))
        return httpx.Response(
            200,
            headers={"Set-Cookie": "sensitive=value; Path=/"},
            json={"text": "ok", "output": {"text": "ok"}},
        )

    monkeypatch.setattr(ssl.SSLContext, "load_verify_locations", load_roots)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    config = {
        "OPENAI_API_KEY": "synthetic-key",
        "OPENAI_BASE_URL": "https://speech.invalid/v1",
        "DASHSCOPE_API_KEY": "synthetic-key",
        "DASHSCOPE_WORKSPACE_ID": "synthetic",
    }
    transcribe = bind(config.get, "synthetic-model")
    assert transcribe is not None
    assert transcribe(b"first", 10).text == "ok"
    assert transcribe(b"second", 10).text == "ok"
    assert cookies == [None, None]
    assert len(contexts) == 1
    context = contexts[0]
    assert context.check_hostname
    assert context.verify_mode == ssl.CERT_REQUIRED

    bundle.write_bytes(b"invalid replacement")
    with pytest.raises(TranscriptionError):
        transcribe(b"third", 10)
    assert len(cookies) == 2
    assert not directories

    monkeypatch.delenv("SSL_CERT_FILE")
    assert transcribe(b"fourth", 10).text == "ok"
    assert directories == [str(tmp_path)]


def test_optional_import_failure_does_not_break_catalog_registration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from flaskr.api.dictation import http

    attempted = []

    def unavailable(name: str) -> None:
        attempted.append(name)
        raise RuntimeError

    monkeypatch.setattr(http, "import_module", unavailable)
    config = {"OPENAI_API_KEY": "synthetic-key"}
    assert bind_openai(config.get, "model") is not None
    assert "openai.resources.audio.transcriptions" in attempted
