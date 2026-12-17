"""Select and validate the course-owned Live transport before admission."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING

from flaskr.api.llm import is_live_follow_up_model_available
from flaskr.common import llm_routing
from flaskr.common.config import has_explicit_env_override
from flaskr.service.common.models import raise_param_error
from flaskr.service.config import (
    config_cache_client,
    config_overrides,
    get_cached_config,
    get_config,
    has_config_override,
)
from flaskr.util.datetime import to_utc_iso

from .gemini_live_token import (
    GEMINI_LIVE_CONSTRAINED_ENDPOINT,
    GEMINI_LIVE_TOKEN_CONNECT_SECONDS,
    GEMINI_LIVE_TOKEN_LIFETIME_SECONDS,
    GeminiLiveTokenError,
    GeminiLiveTokenTimeoutError,
    build_gemini_live_client_setup,
    build_gemini_live_history_message,
    mint_gemini_live_ephemeral_token,
)
from .gpt_live import GptLive, validate_initial_question
from .live_follow_up_admission import (
    live_follow_up_readiness,
    live_follow_up_readiness_client,
)
from .live_follow_up_config import (
    GEMINI_LIVE_MODEL_ID,
    GPT_LIVE_MODEL_ID,
    is_gemini_live_enabled,
    is_gpt_live_enabled,
)
from .live_transport import LiveAdmissionMode, LiveConnection, LiveSetupError

if TYPE_CHECKING:
    from collections.abc import Iterator
    from datetime import datetime

    from flask import Flask

    from .live_follow_up_admission import AdmissionRequest
    from .live_transport import LiveHistoryTurn


@dataclass(frozen=True)
class GeminiLive:
    """Mint constrained browser WebSocket access using the configured Google endpoint."""

    api_key: str = field(repr=False)
    base: str

    def connect(
        self,
        *,
        voice: str,
        instruction: str,
        history: tuple[LiveHistoryTurn, ...],
        issued_at: datetime,
    ) -> LiveConnection:
        """Limit the token and its connection window to the admitted lifetime."""
        setup = {
            "model": GEMINI_LIVE_MODEL_ID,
            "voice_name": voice,
            "include_initial_history": bool(history),
        }
        try:
            token = mint_gemini_live_ephemeral_token(
                api_key=self.api_key,
                api_base_url=self.base,
                system_instruction=instruction,
                current_time=issued_at,
                **setup,
            )
        except GeminiLiveTokenError as exc:
            raise LiveSetupError(
                undisclosed=not isinstance(exc, GeminiLiveTokenTimeoutError)
            ) from None
        if token.expires_at != issued_at + timedelta(
            seconds=GEMINI_LIVE_TOKEN_LIFETIME_SECONDS
        ) or token.new_session_expires_at != issued_at + timedelta(
            seconds=GEMINI_LIVE_TOKEN_CONNECT_SECONDS
        ):
            raise LiveSetupError(undisclosed=True)
        return LiveConnection(
            token.expires_at,
            {
                "ephemeral_token": token.token,
                "websocket_url": GEMINI_LIVE_CONSTRAINED_ENDPOINT,
                "setup": build_gemini_live_client_setup(**setup),
                "history": build_gemini_live_history_message(history),
                "new_session_expires_at": to_utc_iso(token.new_session_expires_at),
            },
        )


_LIVE_ADMISSION_MODES = {
    GEMINI_LIVE_MODEL_ID: LiveAdmissionMode.BROWSER_CREDENTIAL,
    GPT_LIVE_MODEL_ID: LiveAdmissionMode.SERVER_SESSION,
}


@dataclass(frozen=True)
class LiveStart:
    """Validated transport and the admission behavior it needs."""

    transport: GptLive | GeminiLive
    admission_mode: LiveAdmissionMode
    registration_required: bool = False

    def validate_operation(self, operation: AdmissionRequest, *, legacy: bool) -> None:
        """Separate controlled typed replacement from credential rotation."""
        if operation.gpt_replace:
            if not self.registration_required or legacy:
                raise_param_error("live_follow_up")
        elif self.admission_mode is LiveAdmissionMode.SERVER_SESSION and (
            operation.replace_session_bid or operation.takeover
        ):
            raise_param_error("live_follow_up")


def supports_live_registration(model: str) -> bool:
    """Whether the model can issue sessions that require browser confirmation."""
    return _LIVE_ADMISSION_MODES.get(model) is LiveAdmissionMode.SERVER_SESSION


def resolve_live_transport(model: str, payload: dict[str, object]) -> LiveStart:
    """Accept only the handshake matching this lesson's effective model."""
    if model == GPT_LIVE_MODEL_ID:
        provider = GptLive(
            str(get_config("OPENAI_API_KEY", "") or "").strip(),
            str(get_config("OPENAI_BASE_URL", "") or "").strip()
            or "https://api.openai.com/v1",
            payload.get("webrtc_offer"),
            initial_question=(
                validate_initial_question(payload["initial_question"])
                if "initial_question" in payload
                else ""
            ),
        )
        if provider.validate():
            return LiveStart(
                provider,
                _LIVE_ADMISSION_MODES[model],
                registration_required=bool(provider.initial_question),
            )
    elif (
        model == GEMINI_LIVE_MODEL_ID
        and "webrtc_offer" not in payload
        and "initial_question" not in payload
    ):
        key = next(
            (
                key
                for name in llm_routing.GEMINI_API_KEY_ENVS
                if (key := str(get_config(name, "") or "").strip())
            ),
            "",
        )
        if key:
            return LiveStart(
                GeminiLive(
                    key,
                    llm_routing.config_value(
                        "GEMINI_API_BASE", lambda name: get_config(name, "")
                    ),
                ),
                _LIVE_ADMISSION_MODES[model],
            )
    return raise_param_error("live_follow_up")


@contextlib.contextmanager
def _bounded_live_config(*keys: str) -> Iterator[None]:
    if all(
        has_explicit_env_override(key) or has_config_override(key)
        for key in keys or ("GEMINI_LIVE_ENABLED",)
    ):
        yield
    else:
        with (
            live_follow_up_readiness_client() as client,
            config_cache_client(client, cache_absence=True),
        ):
            yield


def _cached_live_enabled() -> bool:
    with _bounded_live_config():
        value = get_cached_config("GEMINI_LIVE_ENABLED", default=False)
    with config_overrides({"GEMINI_LIVE_ENABLED": value}):
        return is_gemini_live_enabled()


def prepare_live_follow_up(app: Flask) -> bool:
    """Return whether preparation is done or Live is explicitly disabled."""
    try:
        with app.app_context(), _bounded_live_config():
            enabled = is_gemini_live_enabled()
            with _bounded_live_config("GPT_LIVE_ENABLED", "OPENAI_API_KEY"):
                gpt_enabled = is_gpt_live_enabled()
            enabled = enabled or gpt_enabled
            if not enabled and has_explicit_env_override("GEMINI_LIVE_ENABLED"):
                return True
            if not enabled:
                # Only a confirmed cached value/DB absence can settle disabled;
                # a transient DB failure fallback has neither and keeps retrying.
                value = get_cached_config("GEMINI_LIVE_ENABLED", default=False)
                with config_overrides({"GEMINI_LIVE_ENABLED": value}):
                    enabled = is_gemini_live_enabled()
                if not enabled:
                    return True
            status = live_follow_up_readiness(app, enabled=enabled)["status"]
            # A warming marker is already initialized; no need to wait for its deadline.
            return status in {"ready", "warming"}
    except Exception:
        return False


def provider_readiness(app: Flask, provider: str | None) -> dict[str, object]:
    """Use the selected provider's bounded configuration and capability check."""
    if provider == "openai":
        with _bounded_live_config("GPT_LIVE_ENABLED", "OPENAI_API_KEY"):
            enabled = is_gpt_live_enabled(cached=True)
        return live_follow_up_readiness(app, enabled=enabled)
    enabled = _cached_live_enabled()
    # Reuse the resolved flag so the capability check cannot re-enter
    # the shared unbounded config cache or its DB fallback.
    with config_overrides({"GEMINI_LIVE_ENABLED": enabled}):
        readiness = live_follow_up_readiness(app, enabled=enabled)
        if readiness["status"] in {"ready", "warming"} and not (
            is_live_follow_up_model_available(GEMINI_LIVE_MODEL_ID)
        ):
            readiness = {"status": "unavailable", "retry_after_ms": 30_000}
    return readiness


def preflight_live_request(payload: dict[str, object]) -> None:
    """Reject disabled transports before resolving the authorized course model."""
    # The offer determines which preflight can run without accessing a
    # course. The authorized course version must independently match it.
    if "webrtc_offer" not in payload:
        if not is_gemini_live_enabled():
            raise_param_error("live_follow_up")
        if not is_live_follow_up_model_available(GEMINI_LIVE_MODEL_ID):
            raise_param_error("follow_up_model")
