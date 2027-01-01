"""Types exchanged between transcription adapters and their caller."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol, get_args

ConfigReader = Callable[[str], object]

TranscriptionErrorCategory = Literal[
    "authentication",
    "rate_limited",
    "timeout",
    "connection",
    "request_rejected",
    "provider_unavailable",
    "invalid_response",
    "unknown",
]
_ERROR_CATEGORIES = get_args(TranscriptionErrorCategory)


@dataclass(frozen=True)
class TranscriptionUsage:
    """Provider-reported quantities in tokens or milliseconds."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    input_audio_tokens: int | None = None
    input_text_tokens: int | None = None
    audio_duration_ms: int | None = None


@dataclass(frozen=True)
class TranscriptionResult:
    """A provider transcript, possibly empty, with any reported usage."""

    text: str
    usage: TranscriptionUsage | None = None


class TranscriptionError(Exception):
    """A safe failure containing only a category and optional usage."""

    def __init__(
        self,
        category: TranscriptionErrorCategory,
        usage: TranscriptionUsage | None = None,
    ) -> None:
        """Keep only the safe category and provider-reported quantities."""
        if category not in _ERROR_CATEGORIES:
            category = "unknown"
        super().__init__(category)
        self.category = category
        self.usage = usage


class Transcriber(Protocol):
    """Transcribe one WAV within a time budget."""

    def __call__(
        self, wav: bytes, timeout: float, language: str | None = None
    ) -> TranscriptionResult:
        """Use an ISO 639 code as a hint. Speech in other languages stays valid."""
        ...


AdapterFactory = Callable[[ConfigReader, str], Transcriber | None]
