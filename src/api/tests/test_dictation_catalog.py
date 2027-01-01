"""Exercise site-wide dictation configuration at the application boundary."""

import logging
import subprocess
import sys

import pytest
from flask import Flask
from flaskr.api.dictation import get_dictation_model
from flaskr.service.llm.route import register_llm_routes


def start_app(**settings: object) -> Flask:
    app = Flask(__name__)
    app.config.update(settings)
    register_llm_routes(app)
    return app


def test_only_explicit_site_configuration_enables_dictation() -> None:
    app = start_app(OPENAI_API_KEY="key")
    assert get_dictation_model(app) is None


@pytest.mark.parametrize(
    "identifier",
    [
        "openai",
        "openai/",
        "dashscope",
        "dashscope/ ",
        "/model",
        "unknown/private-model",
        "openai/two words",
    ],
)
def test_invalid_model_cannot_enable_dictation(
    identifier: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        app = start_app(
            OPENAI_API_KEY="private-key",
            DASHSCOPE_API_KEY="key",
            DICTATION_MODEL_ID=identifier,
        )
    assert get_dictation_model(app) is None
    assert "DICTATION_MODEL_ID" in caplog.text
    assert "private-key" not in caplog.text
    assert "private-model" not in caplog.text


def test_disabled_site_never_loads_adapters_or_installs_log_filters() -> None:
    # A fresh interpreter avoids adapters imported by other provider tests.
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import logging
import sys
from flask import Flask
from flaskr.api.dictation import register_dictation

app = Flask("no_speech")
app.config["DICTATION_MODEL_ID"] = "   "
register_dictation(app)
for module in ("http", "litellm_adapter", "dashscope"):
    assert "flaskr.api.dictation." + module not in sys.modules, module
for logger in ("httpx", "LiteLLM", "openai._base_client"):
    assert not any(getattr(f, "__module__", "") == "flaskr.api.dictation.http"
                   for f in logging.getLogger(logger).filters)
""",
        ],
        check=True,
    )
