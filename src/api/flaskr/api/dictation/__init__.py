"""Bind one site-wide dictation model when the application starts."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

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
from .dashscope import bind_dashscope
from .litellm_adapter import bind_litellm

if TYPE_CHECKING:
    from flask import Flask

    from .contracts import AdapterFactory, Transcriber


@dataclass(frozen=True)
class ResolvedDictationModel:
    """The provider-local identity and a single invocation of its adapter."""

    provider: str
    model: str
    transcribe: Transcriber = field(repr=False)


_ADAPTERS: dict[str, AdapterFactory] = {"dashscope": bind_dashscope}
_EXTENSION = "dictation_model"


def register_dictation(app: Flask) -> None:
    """Validate local settings once. A blank model disables all course switches."""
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
        transcribe = native(read, model) if native else bind_litellm(read, configured)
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


def dictation_status(app: Flask) -> Literal["disabled", "unavailable", "ready"]:
    """Expose only the deployment status to the course editor."""
    if get_dictation_model(app) is not None:
        return "ready"
    return (
        "unavailable"
        if str(app.config.get("DICTATION_MODEL_ID") or "").strip()
        else "disabled"
    )
