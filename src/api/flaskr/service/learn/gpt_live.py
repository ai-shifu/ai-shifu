"""OpenAI Live WebRTC authorization. No provider secrets persist in session state."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from threading import BoundedSemaphore, Thread
from time import monotonic
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import requests
from flaskr.service.common.models import raise_param_error

from .live_follow_up_config import GPT_LIVE_MODEL_ID, LIVE_FOLLOW_UP_SESSION_SECONDS
from .live_transport import LiveConnection, LiveHistoryTurn, LiveSetupError

if TYPE_CHECKING:
    from datetime import datetime

# Bound wall-clock setup inside the 15-second admission window. A stalled
# upstream request keeps its worker slot even after the route stops waiting.
_REQUEST_TIMEOUT_SECONDS = 10.0
_REQUEST_SLOTS = BoundedSemaphore(6)
_SERVER_EVENTS = (
    "session.started",
    "session.closed",
    "session.thinking.appended",
    "error",
    "session.input_transcript.delta",
    "session.output_transcript.delta",
)


# Match the lesson composer's JavaScript trim and UTF-16 length check.
MAX_TYPED_QUESTION_UNITS = 8_000
_TYPED_WHITESPACE = (
    "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004"
    "\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
)


def validate_initial_question(value: object) -> str:
    """Accept one whole question within the shared typed input limit."""
    if not isinstance(value, str):
        raise_param_error("initial_question")
    question = value.strip(_TYPED_WHITESPACE)
    try:
        units = len(question.encode("utf-16-le")) // 2
    except UnicodeEncodeError:
        raise_param_error("initial_question")
    if not 0 < units <= MAX_TYPED_QUESTION_UNITS:
        raise_param_error("initial_question")
    return question


def _valid_sdp(value: object) -> bool:
    return (
        isinstance(value, str)
        and value.startswith(("v=0\r\n", "v=0\n"))
        and len(value) <= 48 * 1024
    )


@dataclass(frozen=True)
class GptLive:
    """Authorize one offer without sending a credential to the browser."""

    api_key: str = field(repr=False)
    base: str
    offer: object = field(repr=False)
    initial_question: str = field(default="", repr=False)

    def validate(self) -> bool:
        """Reject unsafe endpoints and malformed offers before reserving capacity."""
        try:
            url = urlsplit(self.base)
            return bool(
                self.api_key
                and _valid_sdp(self.offer)
                and url.scheme == "https"
                and url.hostname
                and url.username is None
                and url.port != 0
                and "?" not in self.base
                and "#" not in self.base
                and not any(c.isspace() or c == "\\" for c in self.base)
            )
        except ValueError:
            return False

    def _exchange(self, session: dict[str, object]) -> object:
        """Bound the whole exchange, including a response that trickles in forever."""
        slots = _REQUEST_SLOTS
        if not slots.acquire(blocking=False):
            raise LiveSetupError(undisclosed=True)
        deadline = monotonic() + _REQUEST_TIMEOUT_SECONDS
        data: object = None
        failure: LiveSetupError | None = None

        def provision() -> None:
            nonlocal data, failure
            try:
                if monotonic() >= deadline:
                    failure = LiveSetupError(undisclosed=True, error_type=TimeoutError)
                    return
                response = requests.post(
                    self.base.rstrip("/") + "/live/sessions",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={
                        "session": session,
                        "transport": {"type": "webrtc", "sdp": self.offer},
                    },
                    allow_redirects=False,
                    timeout=(3, _REQUEST_TIMEOUT_SECONDS),
                )
                status = response.status_code
                if status != 201:
                    failure = LiveSetupError(
                        undisclosed=status in {400, 401, 403, 404, 422, 429},
                        status_code=status,
                    )
                else:
                    data = response.json()
            except Exception as exc:
                # Never propagate provider bodies, SDP or credentials from the worker.
                failure = LiveSetupError(error_type=type(exc))
            finally:
                slots.release()

        try:
            worker = Thread(target=provision, name="gpt-live-exchange", daemon=True)
            worker.start()
        except Exception as exc:
            slots.release()
            raise LiveSetupError(undisclosed=True, error_type=type(exc)) from None
        worker.join(timeout=max(0, deadline - monotonic()))
        if not worker.is_alive():
            if failure is not None:
                raise failure
            if monotonic() < deadline:
                return data
        # A late private answer cannot complete admission or change the lease.
        raise LiveSetupError(error_type=TimeoutError)

    def connect(
        self,
        *,
        voice: str,
        instruction: str,
        history: tuple[LiveHistoryTurn, ...],
        issued_at: datetime,
    ) -> LiveConnection:
        """Exchange the SDP once and retain the reservation on uncertain delivery."""
        startup = history
        if self.initial_question:
            startup = (
                *history,
                LiveHistoryTurn(
                    role="developer",
                    text="Answer the learner's last typed question aloud when the session starts.",
                ),
                LiveHistoryTurn(role="user", text=self.initial_question),
            )
        else:
            instruction = (
                f"{instruction}\n\nWait for a new learner question before speaking. "
                "Prior messages are lesson context."
            )
        session = {
            "model": GPT_LIVE_MODEL_ID,
            "instructions": instruction,
            "audio": {"output": {"voice": voice}},
            "input": [
                {
                    "type": "message",
                    "role": turn.role,
                    "content": [
                        {
                            "type": "output_text"
                            if turn.role == "assistant"
                            else "input_text",
                            "text": turn.text,
                        }
                    ],
                }
                for turn in startup
            ],
            "store": False,
            "client": {
                "data_channel": {
                    "allowed_client_events": [
                        "session.close",
                        "session.thinking.append",
                    ],
                    "allowed_server_events": [
                        {"type": event} for event in _SERVER_EVENTS
                    ],
                }
            },
        }
        data = self._exchange(session)
        transport = data.get("transport") if isinstance(data, dict) else None
        if (
            not isinstance(transport, dict)
            or transport.get("type") != "webrtc"
            or not _valid_sdp(transport.get("sdp"))
        ):
            raise LiveSetupError(status_code=201, error_type=ValueError)
        return LiveConnection(
            issued_at + timedelta(seconds=LIVE_FOLLOW_UP_SESSION_SECONDS),
            {"webrtc_answer": transport["sdp"]},
        )
