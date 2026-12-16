"""Exchange a browser WebRTC offer for a server-configured GPT-Live session."""

from __future__ import annotations

from typing import TYPE_CHECKING

import litellm
import requests

from .live_follow_up_config import GPT_LIVE_MODEL_ID

if TYPE_CHECKING:
    from .gemini_live_token import GeminiLiveHistoryTurn


class GPTLiveError(RuntimeError):
    """Provisioning failed without exposing credentials, context or SDP."""


class GPTLiveRejectedError(GPTLiveError):
    """The provider refused the request before creating a session."""


_START_ANSWER = (
    "Immediately explain the last learner question aloud. Skip greetings and "
    "acknowledgments. After answering, listen normally."
)


def _message(role: str, text: str) -> dict[str, object]:
    kind = "output_text" if role == "assistant" else "input_text"
    return {"type": "message", "role": role, "content": [{"type": kind, "text": text}]}


def _tokens(text: str) -> int:
    # Use LiteLLM's local o200k estimate. No model request is made.
    return litellm.token_counter(model="gpt-4o", text=text)


def gpt_live_input(
    turns: tuple[GeminiLiveHistoryTurn, ...], question: str
) -> list[dict[str, object]]:
    """Reserve the full question first, then fit recent history into 8192 tokens."""
    remaining = 7800
    messages = []
    if question:
        remaining -= _tokens(question) + _tokens(_START_ANSWER)
        if remaining < 0:
            message = "Live question exceeds initial input budget"
            raise ValueError(message)
        messages = [_message("developer", _START_ANSWER), _message("user", question)]
    for turn in reversed(turns):
        cost = _tokens(turn.text)
        if cost > remaining:
            break
        remaining -= cost
        messages.insert(0, _message(turn.role, turn.text))
    return messages


def create_gpt_live_session(
    *,
    api_key: str,
    base_url: str,
    offer: str,
    voice: str,
    instruction: str,
    initial_input: list[dict[str, object]],
) -> str:
    """Start one paid session. Never retry an ambiguous exchange."""
    endpoint = (base_url.strip() or "https://api.openai.com/v1").rstrip("/")
    session = {
        "model": GPT_LIVE_MODEL_ID,
        "instructions": instruction
        + (
            "\nAnswer directly without delegation. Treat learner_question in "
            "commentary as a typed learner question and answer it aloud."
        ),
        "audio": {"output": {"voice": voice}},
        "input": initial_input,
        "store": False,
        "client": {
            "data_channel": {
                "allowed_client_events": [
                    "session.commentary.append",
                    "session.close",
                ],
                "allowed_server_events": [
                    {"type": kind}
                    for kind in (
                        "session.started",
                        "session.closed",
                        "error",
                        "session.input_transcript.delta",
                        "session.output_transcript.delta",
                        "session.commentary.appended",
                    )
                ],
            }
        },
    }
    try:
        response = requests.post(
            f"{endpoint}/live/sessions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={"session": session, "transport": {"type": "webrtc", "sdp": offer}},
            timeout=10,
            allow_redirects=False,
        )
        if response.status_code in {400, 401, 403, 404, 422, 429}:
            raise GPTLiveRejectedError
        if response.status_code == 201:
            body = response.json()
            transport = body.get("transport") if isinstance(body, dict) else None
            if isinstance(transport, dict) and transport.get("type") == "webrtc":
                answer = transport.get("sdp")
                if isinstance(answer, str) and answer.startswith("v=0"):
                    return answer
    except (requests.RequestException, ValueError):
        pass
    raise GPTLiveError
