"""Persist transcript-only Live turns and non-billable client usage."""

from __future__ import annotations

import contextlib
import hashlib
import math
import re
import uuid
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from flaskr.dao import db
from flaskr.dao.uow import unit_of_work
from flaskr.service.common.models import raise_param_error
from flaskr.service.learn.agent.lesson_record import claim_for_writing
from flaskr.service.learn.ask.context import claim_follow_up_anchor
from flaskr.service.learn.const import ROLE_STUDENT, ROLE_TEACHER
from flaskr.service.learn.elements.element_types import ELEMENT_TYPE_CODES
from flaskr.service.learn.elements.payloads import (
    _deserialize_payload,
    _serialize_payload,
)
from flaskr.service.learn.learn_dtos import ElementPayloadDTO, ElementType
from flaskr.service.learn.models import LearnGeneratedBlock, LearnGeneratedElement
from flaskr.service.learn.preview_permissions import require_shifu_preview_permission
from flaskr.service.metering.api import (
    BillUsageRecord,
    UsageContext,
    record_llm_usage,
)
from flaskr.service.metering.consts import (
    BILL_USAGE_SCENE_PREVIEW,
    BILL_USAGE_SCENE_PROD,
)
from flaskr.service.shifu.consts import (
    BLOCK_TYPE_MDANSWER_VALUE,
    BLOCK_TYPE_MDASK_VALUE,
)
from sqlalchemy import func, text

from .live_follow_up_config import (
    GEMINI_LIVE_MODEL_ID,
    live_provider,
    live_usage_provider,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from flask import Flask

_LIVE_TURN_NAMESPACE = uuid.UUID("53108c61-7df0-5264-8f6c-f1438f13fd2a")


# Keep each exchange's run-local event numbers disjoint, even with multiple replies.
_LIVE_MESSAGE_SEQUENCE_STRIDE = 2048
_LIVE_MESSAGE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


class LiveFollowUpPersistenceError(RuntimeError):
    """Signal that a required transcript or usage write was not durable."""


@contextlib.contextmanager
def live_follow_up_persistence_lock(
    app: Flask, progress_record_bid: str
) -> Iterator[None]:
    """Serialize reservation, durable writes, and acknowledgement across workers.

    A connection-scoped MySQL lock cannot expire mid-write and is released on
    worker disconnect. Once acquired, a leftover Redis claim can safely be
    replaced. This follows the onboarding publication lock's database boundary.
    """
    # Replacement sessions share ordering maxima within the progress record.
    # Session-specific locks cannot fence their concurrent history allocations.
    lock_name = (
        "ai-shifu:live:" + hashlib.sha256(progress_record_bid.encode()).hexdigest()[:48]
    )
    with db.engine.connect() as connection:
        try:
            acquired = connection.execute(
                text("SELECT GET_LOCK(:name, 5)"), {"name": lock_name}
            ).scalar()
        except BaseException:
            # A cancelled acquisition may have succeeded on MySQL. Never put
            # that connection back into the pool with an unowned named lock.
            connection.invalidate()
            raise
        if acquired != 1:
            message = "Live persistence is busy"
            raise LiveFollowUpPersistenceError(message)
        try:
            # Do not reuse a request's pre-lock repeatable-read snapshot.
            with app.app_context():
                yield
        finally:
            try:
                released = connection.execute(
                    text("SELECT RELEASE_LOCK(:name)"), {"name": lock_name}
                ).scalar()
                if released != 1:
                    connection.invalidate()
            except Exception:
                # Cleanup cannot turn a durable write into a reported failure.
                with contextlib.suppress(Exception):
                    connection.invalidate()
                app.logger.warning("Live persistence lock cleanup failed")
            except BaseException:
                connection.invalidate()
                raise


def deterministic_live_turn_bid(
    session_bid: str,
    turn_index: int,
    kind: str,
) -> str:
    """Return a retry-stable UUID for one persisted artifact."""
    key = f"ai-shifu:gemini-live:{session_bid}:{int(turn_index)}:{kind}"
    return str(uuid.uuid5(_LIVE_TURN_NAMESPACE, key))


@dataclass(frozen=True)
class LiveTurnPersistenceContext:
    """Stable course and request fields shared by a Live session's turns."""

    session_bid: str
    user_bid: str
    shifu_bid: str
    outline_item_bid: str
    progress_record_bid: str
    anchor_element_bid: str
    preview_mode: bool
    learning_mode: str
    request_id: str = ""
    trace_id: str = ""
    source_is_draft: bool = False
    model: str = GEMINI_LIVE_MODEL_ID


@dataclass(frozen=True)
class LiveTurnReply:
    """A separately displayed teacher message."""

    message_id: str
    text: str


@dataclass(frozen=True)
class LiveTurnReplyResult:
    """The persisted location for a teacher message."""

    message_id: str
    element_bid: str
    block_bid: str


@dataclass(frozen=True)
class LiveTurnPersistenceInput:
    """Final transcript and usage snapshot for one terminal model turn."""

    turn_index: int
    user_transcript: str
    played_answer_transcript: str
    interrupted: bool
    usage_metadata: dict[str, Any] | None = None
    latency_ms: int = 0
    message_id: str | None = None
    replies: tuple[LiveTurnReply, ...] | None = None


@dataclass(frozen=True)
class LiveTurnPersistenceResult:
    """Identifiers written for one Live turn."""

    ask_block_bid: str = ""
    answer_block_bid: str = ""
    ask_element_bid: str = ""
    answer_element_bid: str = ""
    usage_bid: str = ""
    history_saved: bool = False
    message_id: str | None = None
    replies: tuple[LiveTurnReplyResult, ...] = ()


def parse_live_turn_messages(
    payload: dict[str, Any], *, max_transcript_chars: int
) -> tuple[str | None, tuple[LiveTurnReply, ...] | None]:
    """Validate the explicit display messages or recognize the legacy pair."""
    if "message_id" not in payload and "replies" not in payload:
        return None, None
    message_id = payload.get("message_id")
    replies = payload.get("replies")
    if (
        not isinstance(message_id, str)
        or not _LIVE_MESSAGE_ID.fullmatch(message_id)
        or not isinstance(replies, list)
        or len(replies) >= _LIVE_MESSAGE_SEQUENCE_STRIDE
        or not payload["user_transcript"].strip()
    ):
        raise_param_error("live_follow_up_turn")
    message_ids = {message_id}
    parsed: list[LiveTurnReply] = []
    for reply in replies:
        if not isinstance(reply, dict):
            raise_param_error("live_follow_up_turn")
        reply_id = reply.get("message_id")
        text = reply.get("text")
        if (
            not isinstance(reply_id, str)
            or not _LIVE_MESSAGE_ID.fullmatch(reply_id)
            or reply_id in message_ids
            or not isinstance(text, str)
            or len(text) > max_transcript_chars
            or not text.strip()
        ):
            raise_param_error("live_follow_up_turn")
        message_ids.add(reply_id)
        parsed.append(LiveTurnReply(reply_id, text))
    return message_id, tuple(parsed)


def live_turn_acknowledgement(
    session_bid: str, turn_index: int, result: LiveTurnPersistenceResult
) -> dict[str, object]:
    """Serialize both legacy element IDs and V2 speaker message identities."""
    return {
        "session_bid": session_bid,
        "turn_index": turn_index,
        "history_saved": result.history_saved,
        "ask_element_bid": result.ask_element_bid,
        "answer_element_bid": result.answer_element_bid,
        **(
            {
                "message_id": result.message_id,
                "replies": [
                    {"message_id": reply.message_id, "element_bid": reply.element_bid}
                    for reply in result.replies
                ],
            }
            if result.message_id is not None
            else {}
        ),
    }


def load_persisted_live_follow_up_turn(
    session_bid: str, turn_index: int
) -> LiveTurnPersistenceResult:
    """Rebuild a durable acknowledgement without trusting the retry's payload."""
    usage_bid = deterministic_live_turn_bid(session_bid, turn_index, "usage")
    usage = BillUsageRecord.query.filter(BillUsageRecord.usage_bid == usage_bid).first()
    if usage is None:
        message = "Live durable turn is unavailable"
        raise LiveFollowUpPersistenceError(message)
    # Usage is written only after the history transaction. Usage-only turns
    # deliberately have no generated block and must stay history-free on retry.
    if not usage.generated_block_bid:
        return LiveTurnPersistenceResult(usage_bid=usage_bid)
    result = _load_transcript_history(session_bid, turn_index)
    if result is None:
        message = "Live durable history is unavailable"
        raise LiveFollowUpPersistenceError(message)
    return replace(result, usage_bid=usage_bid)


def _load_transcript_history(
    session_bid: str, turn_index: int
) -> LiveTurnPersistenceResult | None:
    ask_element_bid = deterministic_live_turn_bid(
        session_bid, turn_index, "ask-element"
    )
    ask_element = LearnGeneratedElement.query.filter_by(
        element_bid=ask_element_bid
    ).first()
    if ask_element is None:
        return None

    message_id = _deserialize_payload(ask_element.payload).live_message_id
    if message_id is None:
        return LiveTurnPersistenceResult(
            ask_block_bid=ask_element.generated_block_bid,
            ask_element_bid=ask_element_bid,
            answer_block_bid=deterministic_live_turn_bid(
                session_bid, turn_index, "answer-block"
            ),
            answer_element_bid=deterministic_live_turn_bid(
                session_bid, turn_index, "answer-element"
            ),
            history_saved=True,
        )

    answers = (
        LearnGeneratedElement.query.filter(
            LearnGeneratedElement.run_session_bid == session_bid,
            LearnGeneratedElement.run_event_seq > ask_element.run_event_seq,
            LearnGeneratedElement.run_event_seq
            < ask_element.run_event_seq + _LIVE_MESSAGE_SEQUENCE_STRIDE,
            LearnGeneratedElement.element_type == ElementType.ANSWER.value,
        )
        .order_by(LearnGeneratedElement.run_event_seq)
        .all()
    )
    replies = tuple(
        LiveTurnReplyResult(
            payload.live_message_id, answer.element_bid, answer.generated_block_bid
        )
        for answer in answers
        if (payload := _deserialize_payload(answer.payload)).live_message_id is not None
        and payload.ask_element_bid == ask_element_bid
    )
    return LiveTurnPersistenceResult(
        ask_block_bid=ask_element.generated_block_bid,
        ask_element_bid=ask_element_bid,
        answer_block_bid=replies[0].block_bid if replies else "",
        answer_element_bid=replies[0].element_bid if replies else "",
        history_saved=True,
        message_id=message_id,
        replies=replies,
    )


def _base_element_payload(
    context: LiveTurnPersistenceContext,
    turn: LiveTurnPersistenceInput,
    *,
    ask_element_bid: str | None = None,
    message_id: str | None = None,
) -> ElementPayloadDTO:
    return ElementPayloadDTO(
        anchor_element_bid=context.anchor_element_bid,
        ask_element_bid=ask_element_bid,
        interaction_mode="live_voice",
        live_provider=live_provider(context.model),
        live_session_bid=context.session_bid,
        live_turn_index=int(turn.turn_index),
        live_message_id=message_id,
        interrupted=bool(turn.interrupted),
    )


def _new_block(
    *,
    bid: str,
    context: LiveTurnPersistenceContext,
    content: str,
    role: int,
    block_type: int,
    position: int,
) -> LearnGeneratedBlock:
    return LearnGeneratedBlock(
        generated_block_bid=bid,
        progress_record_bid=context.progress_record_bid,
        user_bid=context.user_bid,
        block_bid="",
        outline_item_bid=context.outline_item_bid,
        shifu_bid=context.shifu_bid,
        type=block_type,
        role=role,
        generated_content=content,
        position=position,
        block_content_conf=content,
        generation_prompt=content if role == ROLE_STUDENT else "",
        liked=0,
        deleted=0,
        status=1,
    )


def _new_element(
    *,
    bid: str,
    block_bid: str,
    context: LiveTurnPersistenceContext,
    content: str,
    role: str,
    element_type: ElementType,
    element_index: int,
    run_event_seq: int,
    sequence_number: int,
    payload: ElementPayloadDTO,
) -> LearnGeneratedElement:
    return LearnGeneratedElement(
        element_bid=bid,
        progress_record_bid=context.progress_record_bid,
        user_bid=context.user_bid,
        generated_block_bid=block_bid,
        outline_item_bid=context.outline_item_bid,
        shifu_bid=context.shifu_bid,
        run_session_bid=context.session_bid,
        run_event_seq=run_event_seq,
        event_type="element",
        role=role,
        element_index=element_index,
        element_type=element_type.value,
        element_type_code=ELEMENT_TYPE_CODES[element_type],
        change_type="render",
        target_element_bid="",
        is_renderable=0,
        is_new=1,
        is_marker=0,
        sequence_number=sequence_number,
        is_speakable=0,
        audio_url="",
        audio_segments="[]",
        is_navigable=0,
        is_final=1,
        content_text=content,
        payload=_serialize_payload(payload),
        deleted=0,
        status=1,
    )


def _persist_transcript_history(
    app: Flask,
    context: LiveTurnPersistenceContext,
    turn: LiveTurnPersistenceInput,
) -> LiveTurnPersistenceResult:
    user_text = turn.user_transcript
    if not user_text.strip():
        return LiveTurnPersistenceResult()

    explicit_messages = turn.replies is not None
    answer_messages = (
        turn.replies
        if turn.replies is not None
        else (LiveTurnReply("", turn.played_answer_transcript.strip()),)
    )
    event_base = turn.turn_index * (
        _LIVE_MESSAGE_SEQUENCE_STRIDE if explicit_messages else 2
    )
    ask_block_bid = deterministic_live_turn_bid(
        context.session_bid, turn.turn_index, "ask-block"
    )
    ask_element_bid = deterministic_live_turn_bid(
        context.session_bid, turn.turn_index, "ask-element"
    )
    answer_ids = tuple(
        LiveTurnReplyResult(
            reply.message_id,
            deterministic_live_turn_bid(
                context.session_bid,
                turn.turn_index,
                "answer-element" if index == 0 else f"answer-element-{index}",
            ),
            deterministic_live_turn_bid(
                context.session_bid,
                turn.turn_index,
                "answer-block" if index == 0 else f"answer-block-{index}",
            ),
        )
        for index, reply in enumerate(answer_messages)
    )
    with unit_of_work():
        if (
            claim_for_writing(
                user_bid=context.user_bid,
                shifu_bid=context.shifu_bid,
                outline_bid=context.outline_item_bid,
                progress_record_bid=context.progress_record_bid,
            )
            is None
        ):
            return LiveTurnPersistenceResult()
        if context.preview_mode or context.source_is_draft:
            require_shifu_preview_permission(app, context.user_bid, context.shifu_bid)
        anchor_element = claim_follow_up_anchor(
            context.anchor_element_bid,
            user_bid=context.user_bid,
            shifu_bid=context.shifu_bid,
            outline_bid=context.outline_item_bid,
            progress_record_bid=context.progress_record_bid,
        )
        if anchor_element is None:
            return LiveTurnPersistenceResult()
        # The entire exchange is committed together. Its first durable version
        # also wins if the distinct usage write aborts and a retry changes text.
        existing = _load_transcript_history(context.session_bid, turn.turn_index)
        if existing is not None:
            return existing
        max_block_position = int(
            db.session.query(func.max(LearnGeneratedBlock.position))
            .filter(
                LearnGeneratedBlock.progress_record_bid == context.progress_record_bid,
                LearnGeneratedBlock.deleted == 0,
            )
            .scalar()
            or 0
        )
        max_sequence_number = int(
            db.session.query(func.max(LearnGeneratedElement.sequence_number))
            .filter(
                LearnGeneratedElement.progress_record_bid
                == context.progress_record_bid,
                LearnGeneratedElement.deleted == 0,
            )
            .scalar()
            or 0
        )
        anchor_element_index = int(anchor_element.element_index or 0)

        db.session.add(
            _new_block(
                bid=ask_block_bid,
                context=context,
                content=user_text if explicit_messages else user_text.strip(),
                role=ROLE_STUDENT,
                block_type=BLOCK_TYPE_MDASK_VALUE,
                position=max_block_position + 1,
            )
        )
        db.session.add(
            _new_element(
                bid=ask_element_bid,
                block_bid=ask_block_bid,
                context=context,
                content=user_text if explicit_messages else user_text.strip(),
                role="student",
                element_type=ElementType.ASK,
                element_index=anchor_element_index,
                run_event_seq=event_base + 1,
                sequence_number=max_sequence_number + 1,
                payload=_base_element_payload(
                    context, turn, message_id=turn.message_id
                ),
            )
        )
        for offset, (reply, identifiers) in enumerate(
            zip(answer_messages, answer_ids, strict=True), 2
        ):
            db.session.add(
                _new_block(
                    bid=identifiers.block_bid,
                    context=context,
                    content=reply.text,
                    role=ROLE_TEACHER,
                    block_type=BLOCK_TYPE_MDANSWER_VALUE,
                    position=max_block_position + offset,
                )
            )
            db.session.add(
                _new_element(
                    bid=identifiers.element_bid,
                    block_bid=identifiers.block_bid,
                    context=context,
                    content=reply.text,
                    role="teacher",
                    element_type=ElementType.ANSWER,
                    element_index=anchor_element_index,
                    run_event_seq=event_base + offset,
                    sequence_number=max_sequence_number + offset,
                    payload=_base_element_payload(
                        context,
                        turn,
                        ask_element_bid=ask_element_bid,
                        message_id=reply.message_id or None,
                    ),
                )
            )

    return LiveTurnPersistenceResult(
        ask_block_bid=ask_block_bid,
        ask_element_bid=ask_element_bid,
        answer_block_bid=answer_ids[0].block_bid if answer_ids else "",
        answer_element_bid=answer_ids[0].element_bid if answer_ids else "",
        history_saved=True,
        message_id=turn.message_id,
        replies=answer_ids if explicit_messages else (),
    )


_USAGE_COUNTER_KEYS = frozenset(
    {
        "cachedContentTokenCount",
        "candidatesTokenCount",
        "promptTokenCount",
        "responseTokenCount",
        "thoughtsTokenCount",
        "toolUsePromptTokenCount",
        "totalTokenCount",
    }
)
_USAGE_DETAIL_KEYS = frozenset(
    {
        "cacheTokensDetails",
        "candidatesTokensDetails",
        "promptTokensDetails",
        "responseTokensDetails",
        "toolUsePromptTokensDetails",
    }
)
_USAGE_MODALITIES = frozenset({"AUDIO", "IMAGE", "TEXT", "VIDEO"})
_MAX_CLIENT_USAGE_COUNT = 2_147_483_647


def _safe_usage_count(value: object) -> int | None:
    if type(value) is int:
        return min(_MAX_CLIENT_USAGE_COUNT, max(0, value))
    if type(value) is float and math.isfinite(value):
        return min(_MAX_CLIENT_USAGE_COUNT, max(0, int(value)))
    return None


def _safe_usage_metadata(value: object) -> dict[str, object]:
    """Allowlist untrusted browser-reported Gemini counters and modalities."""
    if not isinstance(value, dict):
        return {}
    safe: dict[str, object] = {}
    for key in _USAGE_COUNTER_KEYS:
        count = _safe_usage_count(value.get(key))
        if count is not None:
            safe[key] = count
    for key in _USAGE_DETAIL_KEYS:
        raw_details = value.get(key)
        if not isinstance(raw_details, list):
            continue
        details: list[dict[str, object]] = []
        for item in raw_details[:16]:
            if not isinstance(item, dict):
                continue
            modality = str(item.get("modality") or "").upper()
            token_count = _safe_usage_count(item.get("tokenCount"))
            if modality not in _USAGE_MODALITIES or token_count is None:
                continue
            details.append({"modality": modality, "tokenCount": token_count})
        if details:
            safe[key] = details
    return safe


def _usage_int(usage: dict[str, Any], *keys: str) -> int:
    for key in keys:
        value = usage.get(key)
        if value is not None:
            try:
                return max(0, int(value))
            except (TypeError, ValueError):
                return 0
    return 0


def _persist_usage(
    app: Flask,
    context: LiveTurnPersistenceContext,
    turn: LiveTurnPersistenceInput,
    *,
    generated_block_bid: str,
) -> str:
    usage_bid = deterministic_live_turn_bid(
        context.session_bid, turn.turn_index, "usage"
    )
    existing = BillUsageRecord.query.filter(
        BillUsageRecord.usage_bid == usage_bid
    ).first()
    if existing is not None:
        return usage_bid

    provider = live_usage_provider(context.model)
    usage = _safe_usage_metadata(turn.usage_metadata) if provider == "gemini" else {}
    prompt_tokens = _usage_int(usage, "promptTokenCount", "prompt_token_count")
    output_tokens = _usage_int(
        usage, "responseTokenCount", "response_token_count", "candidatesTokenCount"
    )
    total_tokens = _usage_int(usage, "totalTokenCount", "total_token_count")
    cached_tokens = _usage_int(
        usage, "cachedContentTokenCount", "cached_content_token_count"
    )
    if not total_tokens:
        total_tokens = min(
            _MAX_CLIENT_USAGE_COUNT,
            prompt_tokens + output_tokens,
        )
    recorded_usage_bid = record_llm_usage(
        app,
        UsageContext(
            user_bid=context.user_bid,
            shifu_bid=context.shifu_bid,
            outline_item_bid=context.outline_item_bid,
            progress_record_bid=context.progress_record_bid,
            generated_block_bid=generated_block_bid,
            request_id=context.request_id,
            trace_id=context.trace_id,
            usage_scene=(
                BILL_USAGE_SCENE_PREVIEW
                if context.preview_mode
                else BILL_USAGE_SCENE_PROD
            ),
            billable=0,
            learning_mode=context.learning_mode,
        ),
        usage_bid=usage_bid,
        provider=provider,
        model=context.model,
        is_stream=True,
        input=prompt_tokens,
        input_cache=cached_tokens,
        output=output_tokens,
        total=total_tokens,
        latency_ms=max(0, int(turn.latency_ms or 0)),
        extra={
            "usage_source": f"{provider}_live_follow_up_client_report",
            "usage_attestation": "client_reported_untrusted",
            "interaction_mode": "live_voice",
            "live_session_bid": context.session_bid,
            "live_turn_index": int(turn.turn_index),
            **(
                {"gemini_usage": _safe_usage_metadata(usage)}
                if provider == "gemini"
                else {}
            ),
        },
    )
    if recorded_usage_bid:
        return recorded_usage_bid
    message = "Live usage persistence failed"
    raise LiveFollowUpPersistenceError(message)


def persist_live_follow_up_turn(
    app: Flask,
    context: LiveTurnPersistenceContext,
    turn: LiveTurnPersistenceInput,
) -> LiveTurnPersistenceResult:
    """Idempotently persist transcript history, then a non-billable usage row."""
    usage_bid = deterministic_live_turn_bid(
        context.session_bid, turn.turn_index, "usage"
    )
    if (
        BillUsageRecord.query.filter(BillUsageRecord.usage_bid == usage_bid).first()
        is not None
    ):
        return load_persisted_live_follow_up_turn(context.session_bid, turn.turn_index)

    result = _persist_transcript_history(app, context, turn)
    usage_bid = _persist_usage(
        app,
        context,
        turn,
        generated_block_bid=result.answer_block_bid or result.ask_block_bid,
    )
    return replace(result, usage_bid=usage_bid)
