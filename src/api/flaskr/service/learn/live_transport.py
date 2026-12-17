"""Transport-independent admission results and prompt history."""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum, auto


class LiveAdmissionMode(Enum):
    """How the transport allocates provider resources before browser delivery."""

    BROWSER_CREDENTIAL = auto()
    SERVER_SESSION = auto()

    @property
    def can_release_before_disclosure(self) -> bool:
        """Only a private browser credential can never have been used."""
        return self is LiveAdmissionMode.BROWSER_CREDENTIAL


@dataclass(frozen=True)
class LiveHistoryTurn:
    """One spoken or classroom message scoped to this provider."""

    role: str
    text: str


@dataclass(frozen=True)
class LiveConnection:
    """One-use connection details sent only to the admitting browser."""

    expires_at: datetime
    details: dict[str, object]


class LiveSetupError(RuntimeError):
    """Provider setup failed. Preserve the reservation on ambiguous delivery."""

    def __init__(
        self,
        *,
        undisclosed: bool = False,
        status_code: int | None = None,
        error_type: type[Exception] | None = None,
    ) -> None:
        """Retain only safe diagnostics and whether credential disclosure is ruled out."""
        super().__init__("live_setup_failed")
        self.undisclosed = undisclosed
        self.status_code = status_code
        self.error_type = error_type.__name__ if error_type else None
