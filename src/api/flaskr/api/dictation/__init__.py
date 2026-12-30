"""Bind a deployment's dictation catalog to independent transcription adapters."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from flaskr.common.numbered_models import (
    DEFAULT_MODEL_INDEX,
    read_numbered_slots,
    select_numbered_slot,
)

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
from .openai import bind_openai

if TYPE_CHECKING:
    from flask import Flask

    from flaskr.common.numbered_models import FallbackReason

    from .contracts import AdapterFactory, Transcriber


@dataclass(frozen=True)
class ResolvedDictationModel:
    """The provider-local identity and a single invocation of its adapter."""

    provider: str
    model: str
    transcribe: Transcriber = field(repr=False)


@dataclass(frozen=True)
class DictationSelection:
    """Effective slot, fallback details and a usable model when available."""

    index: str
    fallback: bool
    fallback_reason: FallbackReason | None
    model: ResolvedDictationModel | None


@dataclass(frozen=True)
class DictationOption:
    """Safe teacher-facing fields describing one configured choice."""

    index: str
    display_name: str
    available: bool
    is_default: bool


@dataclass(frozen=True)
class DictationCatalog:
    """Startup snapshot of deployment activation, configured choices and bindings."""

    enabled: bool
    ready: bool
    _options: tuple[DictationOption, ...]
    _bindings: dict[str, ResolvedDictationModel]

    def options(self) -> list[dict[str, object]]:
        """List ordered configured slots without returning adapter parameters."""
        if not self.enabled:
            return []
        return [
            {
                "index": option.index,
                "display_name": option.display_name,
                "available": option.available,
                "is_default": option.is_default,
            }
            for option in self._options
        ]

    def resolve(self, saved: object) -> DictationSelection:
        """Resolve against configured slots before looking up a usable adapter."""
        selection = select_numbered_slot(
            saved, {option.index for option in self._options}
        )
        return DictationSelection(
            **selection,
            model=self._bindings.get(selection["index"]) if self.ready else None,
        )


_ADAPTERS: dict[str, AdapterFactory] = {
    "openai": bind_openai,
    "dashscope": bind_dashscope,
}
_CATALOG_EXTENSION = "dictation_catalog"


def register_dictation_catalog(app: Flask) -> None:
    """Snapshot and validate dictation bindings locally when the app starts."""
    read = app.config.get
    enabled = str(read("DICTATION_ENABLED")).strip().lower() in {
        "true",
        "1",
        "yes",
        "on",
    }
    slots = read_numbered_slots("DICTATION_MODEL", read)
    bindings = {}
    for slot in slots:
        provider, _, model = slot["model"].partition("/")
        adapter = _ADAPTERS.get(provider) if enabled else None
        if (
            not model
            or not model.isprintable()
            or any(character.isspace() for character in model)
            or adapter is None
        ):
            continue
        transcribe = adapter(read, model)
        if transcribe is not None:
            bindings[slot["index"]] = ResolvedDictationModel(
                provider, model, transcribe
            )

    ready = enabled and DEFAULT_MODEL_INDEX in bindings
    if enabled and not ready:
        app.logger.warning(
            "Dictation disabled because DICTATION_MODEL_1_ID has no usable binding. "
            "Check the provider prefix, model ID and provider configuration."
        )
    options = tuple(
        DictationOption(
            index=slot["index"],
            display_name=slot["display_name"],
            available=ready and slot["index"] in bindings,
            is_default=slot["index"] == DEFAULT_MODEL_INDEX,
        )
        for slot in slots
    )
    app.extensions[_CATALOG_EXTENSION] = DictationCatalog(
        enabled, ready, options, bindings
    )


def dictation_catalog_ready(app: Flask) -> bool:
    """Allow history-only applications to run without transcription adapters."""
    catalog = app.extensions.get(_CATALOG_EXTENSION)
    return catalog is not None and catalog.ready


def get_dictation_catalog(app: Flask) -> DictationCatalog:
    """Read the catalog registered at application startup."""
    return app.extensions[_CATALOG_EXTENSION]
