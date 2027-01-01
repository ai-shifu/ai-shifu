"""Bind one site-wide dictation model when the application starts."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .contracts import Transcriber, TranscriptionError

if TYPE_CHECKING:
    from flask import Flask


__all__ = [
    "Transcriber",
    "TranscriptionError",
    "get_dictation_model",
    "register_dictation",
]

_EXTENSION = "dictation_model"


def register_dictation(app: Flask) -> None:
    """Bind only the selected adapter. Blank sites need no speech transport."""
    read = app.config.get
    configured = str(read("DICTATION_MODEL_ID") or "").strip()
    app.extensions[_EXTENSION] = None
    if not configured:
        return

    provider, _, model = configured.partition("/")
    if (
        provider
        and model
        and configured.isprintable()
        and not any(char.isspace() for char in configured)
    ):
        if provider == "dashscope":
            from .dashscope import bind_dashscope

            transcribe = bind_dashscope(read, model)
        else:
            from .litellm_adapter import bind_litellm

            transcribe = bind_litellm(read, configured)
        if transcribe is not None:
            app.extensions[_EXTENSION] = transcribe
            return
    app.logger.warning(
        "Dictation unavailable. Check DICTATION_MODEL_ID and provider settings."
    )


def get_dictation_model(app: Flask) -> Transcriber | None:
    """Return the current worker's model without consulting course or user input."""
    return app.extensions.get(_EXTENSION)
