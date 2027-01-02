"""Types exchanged between transcription adapters and their caller."""

from collections.abc import Callable
from typing import Literal, get_args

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


class TranscriptionError(Exception):
    """A safe failure containing only a category."""

    def __init__(
        self,
        category: TranscriptionErrorCategory,
    ) -> None:
        """Keep only the safe category."""
        if category not in _ERROR_CATEGORIES:
            category = "unknown"
        super().__init__(category)
        self.category = category


Transcriber = Callable[[bytes, float], str]
