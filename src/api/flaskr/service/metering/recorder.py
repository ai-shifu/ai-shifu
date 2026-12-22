"""Usage metering recorder.

Provides best-effort helpers to persist LLM, TTS and transcription usage.
Billing settlement stays asynchronous; request threads stop after raw
`bill_usage` persistence and may only enqueue follow-up settlement work.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from flaskr.dao import db
from flaskr.dao.uow import (
    app_context_scope,
    autonomous_unit_of_work,
    reuses_caller_session,
)
from flaskr.service.shifu.demo_courses import is_builtin_demo_shifu
from flaskr.util.uuid import generate_id
from sqlalchemy.exc import SQLAlchemyError

from .consts import (
    BILL_USAGE_SCENE_LEARN,
    BILL_USAGE_TYPE_LLM,
    BILL_USAGE_TYPE_TRANSCRIPTION,
    BILL_USAGE_TYPE_TTS,
    normalize_usage_scene,
)
from .models import BillUsageRecord

if TYPE_CHECKING:
    from flask import Flask
    from flaskr.api.dictation import TranscriptionErrorCategory, TranscriptionUsage


@dataclass(frozen=True)
class UsageContext:
    """Context fields shared by usage records."""

    user_bid: str = ""
    shifu_bid: str = ""
    outline_item_bid: str = ""
    progress_record_bid: str = ""
    generated_block_bid: str = ""
    audio_bid: str = ""
    request_id: str = ""
    trace_id: str = ""
    usage_scene: int = BILL_USAGE_SCENE_LEARN
    billable: int | None = None
    learning_mode: str = ""
    bill_to_account: bool = False


def _normalize_usage_extra(
    context: UsageContext,
    extra: dict[str, object] | None = None,
) -> dict[str, object] | None:
    payload = dict(extra or {})
    # Account payment can only be bound by the trusted request context.
    # Never let arbitrary metadata look like a legacy self-paid request.
    payload.pop("billing_payer", None)
    if context.bill_to_account:
        payload.update(billing_source="model_gateway", billing_payer="account")
    else:
        if payload.get("billing_source") == "model_gateway":
            payload.pop("billing_source")
        # Explicitly mark unbound standalone requests. Only old records can
        # lack a payer decision and need the pre-split storage decoder.
        if not str(context.shifu_bid or "").strip() and context.user_bid:
            payload["billing_payer"] = "none"
    learning_mode = str(context.learning_mode or "").strip().lower()
    if learning_mode in {"read", "listen", "classroom"}:
        payload.setdefault("learning_mode", learning_mode)
    return payload or None


def _resolve_billable(app: Flask, *, context: UsageContext) -> int:
    """Classify usage in a bounded app scope, including native engine callers.

    Cold demo lookups read configuration and course rows. Reuse any caller
    session, or close a temporary read scope before autonomous usage persistence.
    A failed lookup is logged and classified as billable, like any non-demo
    course, so recording usage does not fail the learner's finished turn. A
    database error on the caller's own session is re-raised: that transaction
    is already unusable, and hiding the error would only move the failure to
    the caller's next commit.
    """
    if context.billable is not None:
        return int(context.billable)
    if context.shifu_bid:
        on_caller_session = reuses_caller_session(app)
        try:
            with app_context_scope(app):
                if is_builtin_demo_shifu(app, context.shifu_bid):
                    return 0
        except Exception as error:
            if on_caller_session and isinstance(error, SQLAlchemyError):
                raise
            with contextlib.suppress(Exception):
                app.logger.exception(
                    "Demo course lookup failed for usage classification, shifu_bid=%s",
                    context.shifu_bid,
                )
    return 1


def _persist_usage_record(
    app: Flask, record: BillUsageRecord, *, private: bool = False
) -> bool:
    """Persist raw usage only; async settlement owns later credit mutations.

    The record lands on its own session (``autonomous_unit_of_work``): a
    /run stream may still hold half-generated blocks in the caller's
    session, and those must neither commit early nor drag the usage row
    down with them. The unit of work performs the classified cleanup inside
    the pushed context - ordinary errors roll back that session, protocol
    interrupts (including a BaseException inside the commit's network IO)
    discard the connection - so only the outcome is reported here.
    """
    try:
        with autonomous_unit_of_work(app):
            db.session.add(record)
    except Exception:
        # Never mask the persistence failure with a logging failure.
        if private:
            _log_transcription_metering_failure(app)
        else:
            with contextlib.suppress(Exception):
                app.logger.exception("Usage metering persist failed")
        return False
    return True


def _log_transcription_metering_failure(app: Flask) -> None:
    # Database exceptions can include SQL parameters and driver response text.
    with contextlib.suppress(Exception):
        app.logger.error("Transcription usage metering persist failed")


def record_transcription_usage(
    app: Flask,
    context: UsageContext,
    *,
    provider: str,
    model: str,
    outcome: Literal["transcribed", "no_speech"] | TranscriptionErrorCategory,
    usage: TranscriptionUsage | None,
) -> None:
    """Store one nonbillable attempt, using JSON for nullable reported usage."""
    try:
        fields = (
            "input_tokens",
            "output_tokens",
            "total_tokens",
            "input_audio_tokens",
            "input_text_tokens",
            "audio_duration_ms",
        )
        reported_usage = {}
        for field in fields:
            value = getattr(usage, field, None)
            reported_usage[field] = value if type(value) is int and value >= 0 else None
        extra = {"outcome": outcome, "reported_usage": reported_usage}
        if len(model) > 100:
            extra["configured_model"] = model
        if len(provider) > 32:
            extra["configured_provider"] = provider
        record = BillUsageRecord(
            usage_bid=generate_id(app),
            user_bid=context.user_bid,
            shifu_bid=context.shifu_bid,
            outline_item_bid=context.outline_item_bid,
            progress_record_bid=context.progress_record_bid,
            usage_type=BILL_USAGE_TYPE_TRANSCRIPTION,
            record_level=0,
            usage_scene=normalize_usage_scene(context.usage_scene),
            provider=provider[:32],
            model=model[:100],
            billable=0,
            status=int(outcome not in {"transcribed", "no_speech"}),
            extra=extra,
        )
        _persist_usage_record(app, record, private=True)
    except Exception:
        _log_transcription_metering_failure(app)


def _should_enqueue_usage_settlement(
    *,
    billable: int,
    status: int,
    record_level: int,
) -> bool:
    return (
        int(billable or 0) == 1
        and int(status or 0) == 0
        and int(record_level or 0) == 0
    )


def _enqueue_usage_settlement(app: Flask, *, usage_bid: str) -> None:
    normalized_usage_bid = str(usage_bid or "").strip()
    if not normalized_usage_bid:
        return
    try:
        from flaskr.common.celery_app import get_celery_app

        celery_app = get_celery_app(flask_app=app)
        task = celery_app.tasks.get("billing.settle_usage")
        if task is None:
            app.logger.warning(
                "billing.settle_usage is unavailable for usage_bid=%s",
                normalized_usage_bid,
            )
            return
        task.apply_async(kwargs={"usage_bid": normalized_usage_bid})
    except Exception:
        with contextlib.suppress(Exception):
            app.logger.exception(
                "Usage settlement enqueue failed for usage_bid=%s",
                normalized_usage_bid,
            )


def record_llm_usage(
    app: Flask,
    context: UsageContext,
    *,
    usage_bid: str | None = None,
    provider: str,
    model: str,
    is_stream: bool,
    input: int,  # noqa: A002 - mirrors the BillUsageRecord column name
    input_cache: int = 0,
    output: int,
    total: int,
    latency_ms: int = 0,
    status: int = 0,
    error_message: str = "",
    extra: dict[str, object] | None = None,
) -> str:
    """Record LLM usage."""
    resolved_usage_bid = str(usage_bid or "").strip() or generate_id(app)
    normalized_usage_scene = normalize_usage_scene(context.usage_scene)
    resolved_billable = _resolve_billable(app, context=context)
    record = BillUsageRecord(
        usage_bid=resolved_usage_bid,
        parent_usage_bid="",
        user_bid=context.user_bid or "",
        shifu_bid=context.shifu_bid or "",
        outline_item_bid=context.outline_item_bid or "",
        progress_record_bid=context.progress_record_bid or "",
        generated_block_bid=context.generated_block_bid or "",
        audio_bid=context.audio_bid or "",
        request_id=context.request_id or "",
        trace_id=context.trace_id or "",
        usage_type=BILL_USAGE_TYPE_LLM,
        record_level=0,
        usage_scene=normalized_usage_scene,
        provider=provider or "",
        model=model or "",
        is_stream=1 if is_stream else 0,
        input=int(input or 0),
        input_cache=int(input_cache or 0),
        output=int(output or 0),
        total=int(total or 0),
        word_count=0,
        duration_ms=0,
        latency_ms=int(latency_ms or 0),
        segment_index=0,
        segment_count=0,
        billable=resolved_billable,
        status=int(status or 0),
        error_message=error_message or "",
        extra=_normalize_usage_extra(context, extra),
    )
    if _persist_usage_record(app, record):
        if _should_enqueue_usage_settlement(
            billable=resolved_billable,
            status=status,
            record_level=0,
        ):
            _enqueue_usage_settlement(app, usage_bid=resolved_usage_bid)
        # Best-effort logging; ignore failures so they do not mask the result.
        with contextlib.suppress(Exception):
            usage_source = (
                (extra or {}).get("usage_source", "") if isinstance(extra, dict) else ""
            )
            app.logger.info(
                "record_llm_usage saved usage_bid=%s provider=%s model=%s stream=%s "
                "input=%s input_cache=%s output=%s total=%s latency_ms=%s status=%s "
                "scene=%s billable=%s usage_source=%s user_bid=%s request_id=%s trace_id=%s",
                resolved_usage_bid,
                provider or "",
                model or "",
                1 if is_stream else 0,
                int(input or 0),
                int(input_cache or 0),
                int(output or 0),
                int(total or 0),
                int(latency_ms or 0),
                int(status or 0),
                int(normalized_usage_scene or 0),
                int(resolved_billable or 0),
                usage_source,
                context.user_bid or "",
                context.request_id or "",
                context.trace_id or "",
            )
        return resolved_usage_bid
    return ""


def record_tts_usage(
    app: Flask,
    context: UsageContext,
    *,
    usage_bid: str | None = None,
    provider: str,
    model: str,
    is_stream: bool,
    input: int,  # noqa: A002 - mirrors the BillUsageRecord column name
    output: int,
    total: int,
    word_count: int,
    duration_ms: int,
    latency_ms: int = 0,
    record_level: int = 0,
    parent_usage_bid: str = "",
    segment_index: int = 0,
    segment_count: int = 0,
    status: int = 0,
    error_message: str = "",
    extra: dict[str, object] | None = None,
    enqueue_settlement: bool = True,
) -> str:
    """Record TTS usage."""
    resolved_usage_bid = usage_bid or generate_id(app)
    normalized_usage_scene = normalize_usage_scene(context.usage_scene)
    resolved_billable = _resolve_billable(app, context=context)
    record = BillUsageRecord(
        usage_bid=resolved_usage_bid,
        parent_usage_bid=parent_usage_bid or "",
        user_bid=context.user_bid or "",
        shifu_bid=context.shifu_bid or "",
        outline_item_bid=context.outline_item_bid or "",
        progress_record_bid=context.progress_record_bid or "",
        generated_block_bid=context.generated_block_bid or "",
        audio_bid=context.audio_bid or "",
        request_id=context.request_id or "",
        trace_id=context.trace_id or "",
        usage_type=BILL_USAGE_TYPE_TTS,
        record_level=int(record_level or 0),
        usage_scene=normalized_usage_scene,
        provider=provider or "",
        model=model or "",
        is_stream=1 if is_stream else 0,
        input=int(input or 0),
        output=int(output or 0),
        total=int(total or 0),
        word_count=int(word_count or 0),
        duration_ms=int(duration_ms or 0),
        latency_ms=int(latency_ms or 0),
        segment_index=int(segment_index or 0),
        segment_count=int(segment_count or 0),
        billable=resolved_billable,
        status=int(status or 0),
        error_message=error_message or "",
        extra=_normalize_usage_extra(context, extra),
    )
    if _persist_usage_record(app, record):
        if enqueue_settlement and _should_enqueue_usage_settlement(
            billable=resolved_billable,
            status=status,
            record_level=record_level,
        ):
            _enqueue_usage_settlement(app, usage_bid=resolved_usage_bid)
        return resolved_usage_bid
    return ""
