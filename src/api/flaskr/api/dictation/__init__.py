"""Bind one site-wide dictation model when the application starts."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .contracts import (
    TranscriptionError as TranscriptionError,
)
from .contracts import (
    TranscriptionErrorCategory as TranscriptionErrorCategory,
)
from .contracts import (
    TranscriptionResult as TranscriptionResult,
)
from .contracts import (
    TranscriptionUsage as TranscriptionUsage,
)

if TYPE_CHECKING:
    from flask import Flask

    from .contracts import AdapterFactory, ConfigReader, Transcriber


@dataclass(frozen=True)
class ResolvedDictationModel:
    """The provider-local identity and a single invocation of its adapter."""

    provider: str
    model: str
    transcribe: Transcriber = field(repr=False)


def _bind_dashscope(read: ConfigReader, model: str) -> Transcriber | None:
    from .dashscope import bind_dashscope

    return bind_dashscope(read, model)


_ADAPTERS: dict[str, AdapterFactory] = {"dashscope": _bind_dashscope}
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
        native = _ADAPTERS.get(provider)
        if native:
            transcribe = native(read, model)
        else:
            from .litellm_adapter import bind_litellm

            transcribe = bind_litellm(read, configured)
        if transcribe is not None:
            app.extensions[_EXTENSION] = ResolvedDictationModel(
                provider, model, transcribe
            )
            return
    app.logger.warning(
        "Dictation unavailable. Check DICTATION_MODEL_ID and provider settings."
    )


def get_dictation_model(app: Flask) -> ResolvedDictationModel | None:
    """Return the current worker's model without consulting course or user input."""
    return app.extensions.get(_EXTENSION)
