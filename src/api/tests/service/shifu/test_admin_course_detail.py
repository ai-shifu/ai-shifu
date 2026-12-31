"""Verify admin course detail behavior."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from flaskr.dao import db
from flaskr.dao.uow import unit_of_work
from flaskr.service.billing.consts import (
    BILLING_METRIC_LLM_INPUT_TOKENS,
    BILLING_METRIC_LLM_OUTPUT_TOKENS,
    BILLING_METRIC_TTS_INPUT_CHARS,
    BILLING_METRIC_TTS_OUTPUT_CHARS,
    BILLING_METRIC_TTS_REQUEST_COUNT,
    CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
    CREDIT_ROUNDING_MODE_CEIL,
    CREDIT_SOURCE_TYPE_USAGE,
    CREDIT_USAGE_RATE_STATUS_ACTIVE,
)
from flaskr.service.billing.models import CreditLedgerEntry, CreditUsageRate
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.service.learn.const import (
    LEARN_STATUS_COMPLETED,
    LEARN_STATUS_IN_PROGRESS,
    LEARN_STATUS_RESET,
    ROLE_STUDENT,
    ROLE_TEACHER,
)
from flaskr.service.learn.models import (
    LearnGeneratedBlock,
    LearnGeneratedElement,
    LearnLessonFeedback,
    LearnProgressRecord,
)
from flaskr.service.metering.consts import (
    BILL_USAGE_SCENE_DEBUG,
    BILL_USAGE_SCENE_LEGACY_DEBUG,
    BILL_USAGE_SCENE_PREVIEW,
    BILL_USAGE_SCENE_PROD,
    BILL_USAGE_SCENE_TRYOUT,
    BILL_USAGE_TYPE_LLM,
    BILL_USAGE_TYPE_TTS,
)
from flaskr.service.metering.models import BillUsageRecord
from flaskr.service.order.consts import ORDER_STATUS_SUCCESS, ORDER_STATUS_TO_BE_PAID
from flaskr.service.order.models import Order
from flaskr.service.promo.consts import (
    COUPON_STATUS_USED,
    PROMO_CAMPAIGN_APPLICATION_STATUS_APPLIED,
)
from flaskr.service.promo.models import CouponUsage, PromoRedemption
from flaskr.service.shifu.admin_operations.courses_detail import (
    get_operator_course_chapter_detail,
    get_operator_course_detail,
)
from flaskr.service.shifu.admin_operations.courses_shared import (
    _coerce_operator_datetime,
)
from flaskr.service.shifu.consts import (
    BLOCK_TYPE_CONTENT_VALUE,
    BLOCK_TYPE_MDANSWER_VALUE,
    BLOCK_TYPE_MDASK_VALUE,
    BLOCK_TYPE_MDCONTENT_VALUE,
    BLOCK_TYPE_MDINTERACTION_VALUE,
    UNIT_TYPE_VALUE_GUEST,
    UNIT_TYPE_VALUE_NORMAL,
    UNIT_TYPE_VALUE_TRIAL,
)
from flaskr.service.shifu.models import (
    AiCourseAuth,
    DraftOutlineItem,
    DraftShifu,
    PublishedOutlineItem,
    PublishedShifu,
)
from flaskr.service.user.models import (
    AuthCredential,
    UserToken,
)
from flaskr.service.user.models import (
    UserInfo as UserEntity,
)
from flaskr.service.user.repository import create_user_entity, upsert_credential

from tests.common.fixtures.llm_routes import install_llm_routes
from tests.common.fixtures.model_factories import (
    make_generated_block,
    make_generated_element,
    make_progress_record,
)
from tests.service.shifu.admin_operation_helpers import (
    get_json,
    get_ok,
    install_fake_bcrypt,
    mock_operator,
)

COURSE_BID = "course-detail"
COURSE_URL = f"/api/shifu/admin/operations/courses/{COURSE_BID}"
# ``_seed_progress`` derives this bid for student-1's in-progress lesson-1 row.
STUDENT_PROGRESS_BID = "progress-student-1-lesson-1-602"


def _clear_tables() -> None:
    for model in (
        CreditLedgerEntry,
        CreditUsageRate,
        BillUsageRecord,
        LearnLessonFeedback,
        LearnGeneratedElement,
        LearnGeneratedBlock,
        LearnProgressRecord,
        PromoRedemption,
        CouponUsage,
        Order,
        UserToken,
        AiCourseAuth,
        DraftOutlineItem,
        PublishedOutlineItem,
        DraftShifu,
        PublishedShifu,
        AuthCredential,
        UserEntity,
    ):
        db.session.query(model).delete()
    db.session.commit()
    db.session.remove()


@pytest.fixture(autouse=True)
def _configure_default_model_route(
    app: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Credit estimates resolve legacy course choices through configured model one."""
    _ = app  # Initialize provider configuration before installing the test route.
    install_llm_routes(monkeypatch, {"gpt-test": ("openai", "gpt-test")})


@pytest.fixture(autouse=True)
def _pin_app_timezone_to_utc(app: object) -> object:
    original_tz = app.config.get("TZ")
    app.config["TZ"] = "UTC"
    try:
        yield
    finally:
        if original_tz is None:
            app.config.pop("TZ", None)
        else:
            app.config["TZ"] = original_tz


@pytest.fixture(autouse=True)
def _mock_bcrypt_module(monkeypatch: pytest.MonkeyPatch) -> None:
    install_fake_bcrypt(monkeypatch)


@pytest.fixture(autouse=True)
def _authenticate_operator(monkeypatch: pytest.MonkeyPatch) -> None:
    """Treat every request as an operator; denial tests re-mock as non-operator."""
    mock_operator(monkeypatch)


@pytest.fixture(autouse=True)
def _isolate_tables(app: object) -> object:
    with app.app_context():
        _clear_tables()
    yield
    with app.app_context():
        _clear_tables()


def _seed_user(app: object, *, user_bid: str, email: str = "", phone: str = "") -> None:
    identify = email or phone or user_bid
    create_user_entity(
        user_bid=user_bid,
        identify=identify,
        nickname=f"user-{user_bid[:6]}",
        language="en-US",
        state=1,
    )
    if email:
        upsert_credential(
            app,
            user_bid=user_bid,
            provider_name="email",
            subject_id=email,
            subject_format="email",
            identifier=email,
            metadata={},
            verified=True,
        )
    if phone:
        upsert_credential(
            app,
            user_bid=user_bid,
            provider_name="phone",
            subject_id=phone,
            subject_format="phone",
            identifier=phone,
            metadata={},
            verified=True,
        )
    db.session.flush()


def _set_user_flags(
    *, user_bid: str, is_creator: int = 0, is_operator: int = 0
) -> None:
    user = (
        UserEntity.query.filter(
            UserEntity.user_bid == user_bid, UserEntity.deleted == 0
        )
        .order_by(UserEntity.id.desc())
        .first()
    )
    assert user is not None
    user.is_creator = is_creator
    user.is_operator = is_operator
    db.session.flush()


def _seed_progress(
    *,
    shifu_bid: str = COURSE_BID,
    outline_item_bid: str,
    user_bid: str,
    status: int,
    created_at: datetime,
    updated_at: datetime | None = None,
) -> None:
    db.session.add(
        make_progress_record(
            progress_record_bid=f"progress-{user_bid}-{outline_item_bid}-{status}",
            shifu_bid=shifu_bid,
            outline_item_bid=outline_item_bid,
            user_bid=user_bid,
            status=status,
            created_at=created_at,
            updated_at=updated_at or created_at,
        )
    )


def _seed_ask_pair(
    *,
    shifu_bid: str = COURSE_BID,
    outline_item_bid: str = "lesson-1",
    progress_record_bid: str = STUDENT_PROGRESS_BID,
    user_bid: str = "student-1",
    ask_bid: str,
    ask_content: str,
    ask_position: int,
    ask_created_at: datetime,
    answer_bid: str,
    answer_content: str,
    answer_created_at: datetime,
    answer_type: int = BLOCK_TYPE_MDANSWER_VALUE,
) -> None:
    db.session.add(
        make_generated_block(
            generated_block_bid=ask_bid,
            progress_record_bid=progress_record_bid,
            user_bid=user_bid,
            outline_item_bid=outline_item_bid,
            shifu_bid=shifu_bid,
            type=BLOCK_TYPE_MDASK_VALUE,
            role=ROLE_STUDENT,
            generated_content=ask_content,
            position=ask_position,
            status=1,
            created_at=ask_created_at,
            updated_at=ask_created_at,
        )
    )
    db.session.add(
        make_generated_block(
            generated_block_bid=answer_bid,
            progress_record_bid=progress_record_bid,
            user_bid=user_bid,
            outline_item_bid=outline_item_bid,
            shifu_bid=shifu_bid,
            type=answer_type,
            role=ROLE_TEACHER,
            generated_content=answer_content,
            position=ask_position,
            status=1,
            created_at=answer_created_at,
            updated_at=answer_created_at,
        )
    )


def _seed_credit_usage(
    *,
    usage_bid: str,
    user_bid: str,
    shifu_bid: str = COURSE_BID,
    outline_item_bid: str,
    usage_type: int,
    provider: str,
    model: str,
    consumed_credits: Decimal,
    created_at: datetime,
    progress_record_bid: str = "",
    generated_block_bid: str = "",
    usage_scene: int = BILL_USAGE_SCENE_PROD,
    record_level: int = 0,
    extra: dict | None = None,
) -> None:
    db.session.add(
        BillUsageRecord(
            usage_bid=usage_bid,
            parent_usage_bid="",
            user_bid=user_bid,
            shifu_bid=shifu_bid,
            outline_item_bid=outline_item_bid,
            progress_record_bid=progress_record_bid,
            generated_block_bid=generated_block_bid,
            audio_bid="",
            request_id="",
            trace_id="",
            usage_type=usage_type,
            record_level=record_level,
            usage_scene=usage_scene,
            provider=provider,
            model=model,
            is_stream=1,
            input=100,
            input_cache=0,
            output=200,
            total=300,
            word_count=0,
            duration_ms=0,
            latency_ms=500,
            segment_index=0,
            segment_count=0,
            billable=1,
            status=0,
            error_message="",
            extra=extra or {},
            created_at=created_at,
            updated_at=created_at,
        )
    )
    db.session.add(
        CreditLedgerEntry(
            ledger_bid=f"ledger-{usage_bid}",
            creator_bid="creator-1",
            wallet_bid="wallet-1",
            wallet_bucket_bid="bucket-1",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
            source_type=CREDIT_SOURCE_TYPE_USAGE,
            source_bid=usage_bid,
            idempotency_key=f"usage:{usage_bid}:consume",
            amount=-consumed_credits,
            balance_after=Decimal(100),
            expires_at=None,
            consumable_from=created_at,
            metadata_json={},
            created_at=created_at,
            updated_at=created_at,
        )
    )


def _seed_teacher_output_block(
    *,
    generated_block_bid: str,
    shifu_bid: str = COURSE_BID,
    outline_item_bid: str = "lesson-1",
    progress_record_bid: str = STUDENT_PROGRESS_BID,
    user_bid: str = "student-1",
    block_type: int,
    position: int,
    created_at: datetime,
    generated_content: str = "",
    block_content_conf: str = "",
    status: int = 1,
) -> None:
    db.session.add(
        make_generated_block(
            generated_block_bid=generated_block_bid,
            progress_record_bid=progress_record_bid,
            user_bid=user_bid,
            outline_item_bid=outline_item_bid,
            shifu_bid=shifu_bid,
            type=block_type,
            role=ROLE_TEACHER,
            generated_content=generated_content,
            position=position,
            block_content_conf=block_content_conf,
            status=status,
            created_at=created_at,
            updated_at=created_at,
        )
    )


def _seed_generated_element(
    *,
    element_bid: str,
    progress_record_bid: str,
    user_bid: str,
    generated_block_bid: str,
    outline_item_bid: str,
    shifu_bid: str = COURSE_BID,
    created_at: datetime,
    run_session_bid: str = "listen-run-1",
    run_event_seq: int = 1,
    event_type: str = "element",
    role: str = "teacher",
    element_index: int = 3,
    element_type: str = "text",
    element_type_code: int = 0,
    change_type: str = "render",
    target_element_bid: str = "",
    is_renderable: int = 1,
    is_new: int = 1,
    is_marker: int = 0,
    sequence_number: int = 1,
    is_speakable: int = 0,
    is_navigable: int = 1,
    is_final: int = 1,
    content_text: str = "",
    payload: str = "{}",
    status: int = 1,
) -> None:
    db.session.add(
        make_generated_element(
            element_bid=element_bid,
            progress_record_bid=progress_record_bid,
            user_bid=user_bid,
            generated_block_bid=generated_block_bid,
            outline_item_bid=outline_item_bid,
            shifu_bid=shifu_bid,
            run_session_bid=run_session_bid,
            run_event_seq=run_event_seq,
            event_type=event_type,
            role=role,
            element_index=element_index,
            element_type=element_type,
            element_type_code=element_type_code,
            change_type=change_type,
            target_element_bid=target_element_bid,
            is_renderable=is_renderable,
            is_new=is_new,
            is_marker=is_marker,
            sequence_number=sequence_number,
            is_speakable=is_speakable,
            is_navigable=is_navigable,
            is_final=is_final,
            content_text=content_text,
            payload=payload,
            status=status,
            created_at=created_at,
            updated_at=created_at,
        )
    )


def _seed_ask_anchor_element(
    *,
    shifu_bid: str = COURSE_BID,
    outline_item_bid: str = "lesson-1",
    progress_record_bid: str = STUDENT_PROGRESS_BID,
    user_bid: str = "student-1",
    answer_generated_block_bid: str,
    anchor_element_bid: str,
    anchor_element_type: str,
    anchor_content_text: str,
    created_at: datetime,
) -> None:
    _seed_generated_element(
        element_bid=anchor_element_bid,
        progress_record_bid=progress_record_bid,
        user_bid=user_bid,
        generated_block_bid="source-block-1",
        outline_item_bid=outline_item_bid,
        shifu_bid=shifu_bid,
        created_at=created_at,
        role="teacher",
        element_type=anchor_element_type,
        content_text=anchor_content_text,
        payload="{}",
    )
    payload = json.dumps({"anchor_element_bid": anchor_element_bid}, ensure_ascii=False)
    _seed_generated_element(
        element_bid="ask-element-1",
        progress_record_bid=progress_record_bid,
        user_bid=user_bid,
        generated_block_bid=answer_generated_block_bid,
        outline_item_bid=outline_item_bid,
        shifu_bid=shifu_bid,
        created_at=created_at,
        run_event_seq=2,
        role="student",
        element_type="ask",
        is_renderable=0,
        sequence_number=2,
        is_navigable=0,
        content_text="listen ask",
        payload=payload,
    )
    _seed_generated_element(
        element_bid="answer-element-1",
        progress_record_bid=progress_record_bid,
        user_bid=user_bid,
        generated_block_bid=answer_generated_block_bid,
        outline_item_bid=outline_item_bid,
        shifu_bid=shifu_bid,
        created_at=created_at,
        run_event_seq=3,
        role="teacher",
        element_type="answer",
        is_renderable=0,
        sequence_number=3,
        is_navigable=0,
        content_text="listen answer",
        payload=payload,
    )


def _seed_paid_order(
    *,
    shifu_bid: str = COURSE_BID,
    user_bid: str,
    paid_price: str,
    payable_price: str | None = None,
    created_at: datetime,
) -> None:
    resolved_payable_price = payable_price if payable_price is not None else paid_price
    db.session.add(
        Order(
            order_bid=f"order-{user_bid}-{shifu_bid}",
            shifu_bid=shifu_bid,
            user_bid=user_bid,
            paid_price=Decimal(paid_price),
            payable_price=Decimal(resolved_payable_price),
            status=ORDER_STATUS_SUCCESS,
            created_at=created_at,
            updated_at=created_at,
        )
    )


def _seed_coupon_usage(
    *,
    coupon_usage_bid: str,
    order_bid: str,
    shifu_bid: str = COURSE_BID,
    user_bid: str,
    code: str = "FULLREDEEM",
) -> None:
    db.session.add(
        CouponUsage(
            coupon_usage_bid=coupon_usage_bid,
            coupon_bid=f"coupon-{coupon_usage_bid}",
            user_bid=user_bid,
            shifu_bid=shifu_bid,
            order_bid=order_bid,
            code=code,
            status=COUPON_STATUS_USED,
            deleted=0,
        )
    )


def _seed_promo_redemption(
    *,
    redemption_bid: str,
    promo_bid: str,
    order_bid: str,
    shifu_bid: str = COURSE_BID,
    user_bid: str,
    discount_amount: str,
    promo_name: str = "Full Redeem Promo",
) -> None:
    db.session.add(
        PromoRedemption(
            redemption_bid=redemption_bid,
            promo_bid=promo_bid,
            order_bid=order_bid,
            user_bid=user_bid,
            shifu_bid=shifu_bid,
            promo_name=promo_name,
            discount_amount=Decimal(discount_amount),
            status=PROMO_CAMPAIGN_APPLICATION_STATUS_APPLIED,
            deleted=0,
        )
    )


def _seed_course_permission(
    *, shifu_bid: str = COURSE_BID, user_bid: str, created_at: datetime
) -> None:
    db.session.add(
        AiCourseAuth(
            course_auth_id=f"auth-{user_bid}-{shifu_bid}",
            course_id=shifu_bid,
            user_id=user_bid,
            auth_type='["view"]',
            status=1,
            created_at=created_at,
            updated_at=created_at,
        )
    )


def _seed_user_token(*, user_bid: str, token: str, created_at: datetime) -> None:
    db.session.add(
        UserToken(
            user_id=user_bid,
            token=token,
            created=created_at,
            updated=created_at,
        )
    )
    db.session.flush()


def _seed_course(
    *,
    shifu_bid: str = COURSE_BID,
    creator_user_bid: str = "creator-1",
    created_at: datetime,
    updated_at: datetime | None = None,
    llm: str = "gpt-test",
    llm_system_prompt: str = "",
    tts_enabled: int = 0,
    tts_provider: str = "",
    tts_model: str = "",
    published: bool = True,
) -> None:
    db.session.add(
        DraftShifu(
            shifu_bid=shifu_bid,
            title="Draft Detail Course",
            description="draft",
            avatar_res_bid="",
            keywords="",
            llm=llm,
            llm_temperature=Decimal(0),
            llm_system_prompt=llm_system_prompt,
            price=Decimal("199.00"),
            tts_enabled=tts_enabled,
            tts_provider=tts_provider,
            tts_model=tts_model,
            deleted=0,
            created_at=created_at,
            created_user_bid=creator_user_bid,
            updated_at=updated_at or created_at,
            updated_user_bid=creator_user_bid,
        )
    )
    if not published:
        return
    db.session.add(
        PublishedShifu(
            shifu_bid=shifu_bid,
            title="Published Detail Course",
            description="published",
            avatar_res_bid="",
            keywords="",
            llm=llm,
            llm_temperature=Decimal(0),
            llm_system_prompt=llm_system_prompt,
            price=Decimal("99.00"),
            tts_enabled=tts_enabled,
            tts_provider=tts_provider,
            tts_model=tts_model,
            deleted=0,
            created_at=created_at,
            created_user_bid=creator_user_bid,
            updated_at=created_at,
            updated_user_bid=creator_user_bid,
        )
    )


def _seed_credit_usage_rate(
    *,
    rate_bid: str,
    usage_type: int,
    provider: str,
    model: str,
    billing_metric: int,
    credits_per_unit: str,
    effective_from: datetime,
    unit_size: int = 1,
) -> None:
    db.session.add(
        CreditUsageRate(
            rate_bid=rate_bid,
            usage_type=usage_type,
            provider=provider,
            model=model,
            usage_scene=BILL_USAGE_SCENE_PROD,
            billing_metric=billing_metric,
            unit_size=unit_size,
            credits_per_unit=Decimal(credits_per_unit),
            rounding_mode=CREDIT_ROUNDING_MODE_CEIL,
            effective_from=effective_from,
            effective_to=None,
            status=CREDIT_USAGE_RATE_STATUS_ACTIVE,
            deleted=0,
        )
    )


def _seed_outline(
    *,
    shifu_bid: str = COURSE_BID,
    model: object = DraftOutlineItem,
    outline_item_bid: str,
    title: str,
    position: str,
    parent_bid: str = "",
    hidden: int = 0,
    item_type: int = UNIT_TYPE_VALUE_NORMAL,
    updated_at: datetime,
    updated_user_bid: str = "creator-1",
    content: str = "",
    follow_up_context: str = "",
    deleted: int = 0,
) -> None:
    db.session.add(
        model(
            outline_item_bid=outline_item_bid,
            shifu_bid=shifu_bid,
            title=title,
            parent_bid=parent_bid,
            position=position,
            hidden=hidden,
            type=item_type,
            ask_enabled_status=0,
            ask_llm_system_prompt=follow_up_context,
            content=content,
            deleted=deleted,
            created_at=updated_at,
            created_user_bid="creator-1",
            updated_at=updated_at,
            updated_user_bid=updated_user_bid,
        )
    )


def _seed_chapter_with_lesson(*, updated_at: datetime) -> None:
    """Seed draft ``chapter-1`` with its single normal lesson ``lesson-1``."""
    _seed_outline(
        outline_item_bid="chapter-1",
        title="Chapter 1",
        position="1",
        updated_at=updated_at,
    )
    _seed_outline(
        outline_item_bid="lesson-1",
        parent_bid="chapter-1",
        title="Lesson 1",
        position="1.1",
        updated_at=updated_at,
    )


def _seed_student_lesson(
    app: object, *, created_at: datetime, updated_at: datetime | None = None
) -> None:
    """Seed creator-1's course with student-1 learning ``lesson-1``.

    student-1's progress row is ``STUDENT_PROGRESS_BID``, created 2026-04-04 10:00.
    """
    _seed_user(app, user_bid="creator-1", phone="13800001234")
    _seed_user(app, user_bid="student-1", phone="13900001235")
    _set_user_flags(user_bid="creator-1", is_creator=1)
    _seed_course(created_at=created_at, updated_at=updated_at)
    _seed_chapter_with_lesson(updated_at=updated_at or created_at)
    _seed_progress(
        outline_item_bid="lesson-1",
        user_bid="student-1",
        status=LEARN_STATUS_IN_PROGRESS,
        created_at=datetime(2026, 4, 4, 10, 0, 0),
    )


def _lesson_feedback(
    feedback_bid: str,
    *,
    outline_item_bid: str,
    progress_record_bid: str,
    user_bid: str,
    score: int,
    comment: str,
    mode: str,
    created_at: datetime,
    updated_at: datetime | None = None,
    deleted: int = 0,
) -> LearnLessonFeedback:
    return LearnLessonFeedback(
        bid=feedback_bid,
        lesson_feedback_bid=feedback_bid,
        shifu_bid=COURSE_BID,
        outline_item_bid=outline_item_bid,
        progress_record_bid=progress_record_bid,
        user_bid=user_bid,
        score=score,
        comment=comment,
        mode=mode,
        deleted=deleted,
        created_at=created_at,
        updated_at=updated_at or created_at,
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param(
            "2026-05-20 16:40:51",
            datetime(2026, 5, 20, 16, 40, 51),
            id="mysql-string",
        ),
        pytest.param(
            "2026-05-22T10:00:00+08:00",
            datetime(2026, 5, 22, 2, 0, 0),
            id="offset-string-to-utc",
        ),
        pytest.param(
            datetime(2026, 5, 22, 10, 0, 0, tzinfo=UTC),
            datetime(2026, 5, 22, 10, 0, 0),
            id="aware-datetime-to-naive-utc",
        ),
    ],
)
def test_coerce_operator_datetime_normalizes_to_naive_utc(
    app: object, value: object, expected: datetime
) -> None:
    with app.app_context():
        assert _coerce_operator_datetime(value) == expected


def test_admin_operation_course_detail_route_returns_latest_detail(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)
    updated_at = datetime(2026, 4, 3, 15, 30, 0)

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_user(app, user_bid="modifier-1", phone="13900001234")
        _seed_course(created_at=created_at, updated_at=updated_at)
        _seed_outline(
            outline_item_bid="chapter-1",
            title="Chapter 1",
            position="1",
            item_type=UNIT_TYPE_VALUE_GUEST,
            updated_at=updated_at,
        )
        _seed_outline(
            outline_item_bid="lesson-1",
            title="Lesson 1",
            parent_bid="chapter-1",
            position="1.1",
            item_type=UNIT_TYPE_VALUE_TRIAL,
            updated_at=updated_at,
            updated_user_bid="modifier-1",
            content="# Lesson 1 content",
        )
        _seed_outline(
            outline_item_bid="lesson-2",
            title="Lesson 2",
            parent_bid="chapter-1",
            position="1.2",
            hidden=1,
            updated_at=updated_at,
            updated_user_bid="modifier-1",
        )
        _seed_outline(
            model=PublishedOutlineItem,
            outline_item_bid="published-chapter",
            title="Published Chapter",
            position="1",
            updated_at=created_at,
        )
        db.session.add_all(
            [
                make_progress_record(
                    progress_record_bid="progress-1",
                    shifu_bid=COURSE_BID,
                    outline_item_bid="lesson-1",
                    user_bid="learner-1",
                    status=LEARN_STATUS_COMPLETED,
                    created_at=updated_at,
                    updated_at=updated_at,
                ),
                make_progress_record(
                    progress_record_bid="progress-2",
                    shifu_bid=COURSE_BID,
                    outline_item_bid="lesson-1",
                    user_bid="learner-2",
                    status=LEARN_STATUS_IN_PROGRESS,
                    created_at=updated_at,
                    updated_at=updated_at,
                ),
                make_progress_record(
                    progress_record_bid="progress-3",
                    shifu_bid=COURSE_BID,
                    outline_item_bid="lesson-1",
                    user_bid="learner-reset",
                    status=LEARN_STATUS_RESET,
                    created_at=updated_at,
                    updated_at=updated_at,
                ),
                Order(
                    order_bid="order-1",
                    shifu_bid=COURSE_BID,
                    user_bid="learner-1",
                    paid_price=Decimal("88.00"),
                    status=ORDER_STATUS_SUCCESS,
                    deleted=0,
                    created_at=updated_at,
                    updated_at=updated_at,
                ),
                Order(
                    order_bid="order-2",
                    shifu_bid=COURSE_BID,
                    user_bid="learner-2",
                    paid_price=Decimal("66.00"),
                    status=ORDER_STATUS_TO_BE_PAID,
                    deleted=0,
                    created_at=updated_at,
                    updated_at=updated_at,
                ),
                make_generated_block(
                    generated_block_bid="follow-1",
                    progress_record_bid="progress-1",
                    user_bid="learner-1",
                    outline_item_bid="lesson-1",
                    shifu_bid=COURSE_BID,
                    type=BLOCK_TYPE_MDASK_VALUE,
                    role=ROLE_STUDENT,
                    generated_content="Question 1",
                    position=1,
                    status=1,
                    created_at=updated_at,
                    updated_at=updated_at,
                ),
                make_generated_block(
                    generated_block_bid="follow-ignore-role",
                    progress_record_bid="progress-1",
                    user_bid="learner-1",
                    outline_item_bid="lesson-1",
                    shifu_bid=COURSE_BID,
                    type=BLOCK_TYPE_MDASK_VALUE,
                    role=ROLE_TEACHER,
                    generated_content="Ignore",
                    position=2,
                    status=1,
                    created_at=updated_at,
                    updated_at=updated_at,
                ),
                make_generated_block(
                    generated_block_bid="follow-ignore-type",
                    progress_record_bid="progress-2",
                    user_bid="learner-2",
                    outline_item_bid="lesson-1",
                    shifu_bid=COURSE_BID,
                    type=BLOCK_TYPE_CONTENT_VALUE,
                    role=ROLE_STUDENT,
                    generated_content="Ignore",
                    position=3,
                    status=1,
                    created_at=updated_at,
                    updated_at=updated_at,
                ),
                _lesson_feedback(
                    "feedback-1",
                    outline_item_bid="lesson-1",
                    progress_record_bid="progress-1",
                    user_bid="learner-1",
                    score=5,
                    comment="Great",
                    mode="read",
                    created_at=updated_at,
                ),
                _lesson_feedback(
                    "feedback-2",
                    outline_item_bid="lesson-2",
                    progress_record_bid="progress-2",
                    user_bid="learner-2",
                    score=3,
                    comment="Okay",
                    mode="read",
                    created_at=updated_at,
                ),
                _lesson_feedback(
                    "feedback-deleted",
                    outline_item_bid="lesson-1",
                    progress_record_bid="progress-2",
                    user_bid="learner-2",
                    score=4,
                    comment="Ignore",
                    mode="read",
                    deleted=1,
                    created_at=updated_at,
                ),
            ]
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/detail")
    assert payload["data"]["basic_info"] == {
        "shifu_bid": "course-detail",
        "course_name": "Draft Detail Course",
        "course_status": "published",
        "creator_user_bid": "creator-1",
        "creator_mobile": "13800001234",
        "creator_email": "",
        "creator_nickname": "user-creato",
        "created_at": "2026-04-01T09:00:00Z",
        "updated_at": "2026-04-03T15:30:00Z",
    }
    assert payload["data"]["metrics"] == {
        "learner_count": 2,
        "order_count": 1,
        "order_amount": "88",
        "follow_up_count": 1,
        "rating_score": "4.0",
        "credit_consumed_total": 0,
        "credit_usage_count": 0,
        "credit_user_count": 0,
        "completed_credit_user_count": 0,
        "completed_user_avg_credits": None,
    }
    assert payload["data"]["chapters"] == [
        {
            "outline_item_bid": "chapter-1",
            "title": "Chapter 1",
            "parent_bid": "",
            "position": "1",
            "node_type": "chapter",
            "learning_permission": "guest",
            "is_visible": True,
            "content_status": "empty",
            "follow_up_count": 1,
            "rating_score": "",
            "rating_count": 2,
            "modifier_user_bid": "creator-1",
            "modifier_mobile": "13800001234",
            "modifier_email": "",
            "modifier_nickname": "user-creato",
            "updated_at": "2026-04-03T15:30:00Z",
            "children": [
                {
                    "outline_item_bid": "lesson-1",
                    "title": "Lesson 1",
                    "parent_bid": "chapter-1",
                    "position": "1.1",
                    "node_type": "lesson",
                    "learning_permission": "free",
                    "is_visible": True,
                    "content_status": "has",
                    "follow_up_count": 1,
                    "rating_score": "5.0",
                    "rating_count": 1,
                    "modifier_user_bid": "modifier-1",
                    "modifier_mobile": "13900001234",
                    "modifier_email": "",
                    "modifier_nickname": "user-modifi",
                    "updated_at": "2026-04-03T15:30:00Z",
                    "children": [],
                },
                {
                    "outline_item_bid": "lesson-2",
                    "title": "Lesson 2",
                    "parent_bid": "chapter-1",
                    "position": "1.2",
                    "node_type": "lesson",
                    "learning_permission": "paid",
                    "is_visible": False,
                    "content_status": "empty",
                    "follow_up_count": 0,
                    "rating_score": "3.0",
                    "rating_count": 1,
                    "modifier_user_bid": "modifier-1",
                    "modifier_mobile": "13900001234",
                    "modifier_email": "",
                    "modifier_nickname": "user-modifi",
                    "updated_at": "2026-04-03T15:30:00Z",
                    "children": [],
                },
            ],
        }
    ]


@pytest.mark.parametrize(
    ("request_price", "output_price", "tts_range", "listen_range"),
    [
        pytest.param(None, "1", (27, 33), (74, 118), id="character-price"),
        pytest.param("0", "1", (0, 0), (47, 85), id="free-request"),
        pytest.param(None, "0", (0, 0), (47, 85), id="free-output-before-paid-input"),
        pytest.param("2", "1", (4, 4), (51, 89), id="one-request-per-lesson"),
    ],
)
def test_admin_operation_course_detail_estimates_credit_cost_by_learning_mode(
    app: object,
    test_client: object,
    monkeypatch: pytest.MonkeyPatch,
    request_price: str | None,
    output_price: str,
    tts_range: tuple[int, int],
    listen_range: tuple[int, int],
) -> None:
    monkeypatch.setattr(
        "flaskr.service.shifu.admin_operations.courses_credit_estimate.get_current_models",
        lambda _app: [
            {
                "model": "gpt-test",
                "display_name": "GPT Test",
                "credit_multiplier_label": "3x",
            }
        ],
    )
    monkeypatch.setattr(
        "flaskr.service.shifu.admin_operations.courses_credit_estimate.get_all_provider_configs",
        lambda: {
            "model_options": [
                {
                    "provider": "minimax",
                    "model": "speech-test",
                    "label": "MiniMax Speech Test",
                    "credit_multiplier_label": "3x",
                }
            ]
        },
    )
    calculated_at = datetime(2026, 5, 1, 12, 0, 0)
    monkeypatch.setattr(
        "flaskr.service.shifu.admin_operations.courses_credit_estimate.now_utc",
        lambda: calculated_at,
    )

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_course(
            created_at=datetime(2026, 4, 1, 9, 0, 0),
            llm="gpt-test",
            llm_system_prompt="abcde",
            tts_enabled=0,
            tts_provider="minimax",
            tts_model="speech-test",
        )
        _seed_outline(
            outline_item_bid="chapter-1",
            title="Chapter",
            position="1",
            follow_up_context="Chapter summary",
            updated_at=datetime(2026, 4, 1, 10, 0, 0),
        )
        _seed_outline(
            outline_item_bid="lesson-1",
            title="Lesson 1",
            parent_bid="chapter-1",
            position="1.1",
            updated_at=datetime(2026, 4, 1, 10, 0, 0),
            content="abcdefghij",
            follow_up_context="First lesson summary",
        )
        _seed_outline(
            outline_item_bid="lesson-2",
            title="Lesson 2",
            parent_bid="chapter-1",
            position="1.2",
            updated_at=datetime(2026, 4, 1, 10, 0, 0),
            content="abcdefghijklmnopqrst",
            follow_up_context="Second lesson summary",
        )
        _seed_outline(
            outline_item_bid="lesson-hidden",
            title="Hidden",
            parent_bid="chapter-1",
            position="1.3",
            hidden=1,
            updated_at=datetime(2026, 4, 1, 10, 0, 0),
            content="this hidden content is ignored",
        )
        _seed_outline(
            outline_item_bid="chapter-hidden-only",
            title="Hidden-only Chapter",
            position="2",
            updated_at=datetime(2026, 4, 1, 10, 0, 0),
            content="this visible chapter content is ignored",
        )
        _seed_outline(
            outline_item_bid="hidden-only-child",
            title="Hidden-only Child",
            parent_bid="chapter-hidden-only",
            position="2.1",
            hidden=1,
            updated_at=datetime(2026, 4, 1, 10, 0, 0),
            content="hidden child content is ignored",
        )
        for billing_metric in (
            BILLING_METRIC_LLM_INPUT_TOKENS,
            BILLING_METRIC_LLM_OUTPUT_TOKENS,
        ):
            _seed_credit_usage_rate(
                rate_bid=f"rate-llm-baseline-{billing_metric}",
                usage_type=BILL_USAGE_TYPE_LLM,
                provider="*",
                model="*",
                billing_metric=billing_metric,
                credits_per_unit="1",
                effective_from=datetime(2026, 1, 1, 0, 0, 0),
            )
        _seed_credit_usage_rate(
            rate_bid="rate-llm-input-gpt-test",
            usage_type=BILL_USAGE_TYPE_LLM,
            provider="*",
            model="gpt-test",
            billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
            credits_per_unit="1",
            effective_from=datetime(2026, 1, 1, 0, 0, 0),
        )
        _seed_credit_usage_rate(
            rate_bid="rate-llm-output-gpt-test",
            usage_type=BILL_USAGE_TYPE_LLM,
            provider="*",
            model="gpt-test",
            billing_metric=BILLING_METRIC_LLM_OUTPUT_TOKENS,
            credits_per_unit="2",
            effective_from=datetime(2026, 1, 1, 0, 0, 0),
        )
        _seed_credit_usage_rate(
            rate_bid="rate-tts-baseline-output",
            usage_type=BILL_USAGE_TYPE_TTS,
            provider="*",
            model="*",
            billing_metric=BILLING_METRIC_TTS_OUTPUT_CHARS,
            credits_per_unit="1",
            effective_from=datetime(2026, 1, 1, 0, 0, 0),
        )
        for metric, price in (
            (BILLING_METRIC_TTS_REQUEST_COUNT, request_price),
            (BILLING_METRIC_TTS_OUTPUT_CHARS, output_price),
            (BILLING_METRIC_TTS_INPUT_CHARS, "1"),
        ):
            if price is not None:
                _seed_credit_usage_rate(
                    rate_bid=f"rate-tts-minimax-{metric}",
                    usage_type=BILL_USAGE_TYPE_TTS,
                    provider="minimax",
                    model="speech-test",
                    billing_metric=metric,
                    credits_per_unit=price,
                    effective_from=datetime(2026, 1, 1, 0, 0, 0),
                )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/detail")
    estimate = payload["data"]["estimated_credit_cost"]
    # Generated follow-up context must not affect teaching prompt counts.
    # Each lesson uses the five-character course prompt and rounds independently.
    assert estimate["read"]["min"] == 47
    assert estimate["read"]["max"] == 85
    assert estimate["classroom"]["min"] == 47
    assert estimate["classroom"]["max"] == 85
    assert estimate["listen"]["enabled"] is False
    assert (estimate["listen"]["min"], estimate["listen"]["max"]) == listen_range
    assert estimate["listen"]["llm"] == {
        "min": 47,
        "max": 85,
        "model": "gpt-test",
        "model_label": "GPT Test",
        "multiplier": "3x",
    }
    assert estimate["listen"]["tts"] == {
        "min": tts_range[0],
        "max": tts_range[1],
        "model": "speech-test",
        "model_label": "MiniMax Speech Test",
        "multiplier": "3x",
    }
    assert estimate["assumptions"] == {
        "visible_lesson_count": 2,
        "prompt_char_count": 10,
        "content_char_count": 30,
        "calculated_at": "2026-05-01T12:00:00Z",
    }


def test_admin_operation_course_detail_route_sorts_numeric_positions_and_surfaces_unknown_permission(
    app: object, test_client: object
) -> None:
    updated_at = datetime(2026, 4, 3, 15, 30, 0)

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_course(created_at=updated_at)
        _seed_outline(
            outline_item_bid="chapter-10",
            title="Chapter 10",
            position="10",
            updated_at=updated_at,
        )
        _seed_outline(
            outline_item_bid="chapter-2",
            title="Chapter 2",
            position="2",
            updated_at=updated_at,
        )
        _seed_outline(
            outline_item_bid="lesson-2",
            title="Lesson 2",
            parent_bid="chapter-2",
            position="2.2",
            item_type=0,
            updated_at=updated_at,
        )
        _seed_outline(
            outline_item_bid="lesson-10",
            title="Lesson 10",
            parent_bid="chapter-2",
            position="2.10",
            item_type=UNIT_TYPE_VALUE_TRIAL,
            updated_at=updated_at,
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/detail")
    assert [chapter["outline_item_bid"] for chapter in payload["data"]["chapters"]] == [
        "chapter-2",
        "chapter-10",
    ]
    assert [
        lesson["outline_item_bid"]
        for lesson in payload["data"]["chapters"][0]["children"]
    ] == ["lesson-2", "lesson-10"]
    assert payload["data"]["chapters"][0]["children"][0]["learning_permission"] == (
        "unknown"
    )


@pytest.mark.parametrize(
    "path",
    [
        f"{COURSE_URL}/prompt",
        f"{COURSE_URL}/detail",
        f"{COURSE_URL}/chapters/lesson-1/detail",
        f"{COURSE_URL}/users?page=1&page_size=20",
        f"{COURSE_URL}/ratings?page=1&page_size=20",
        f"{COURSE_URL}/asks?page=1&page_size=20",
        f"{COURSE_URL}/asks/ask-1/detail",
        f"{COURSE_URL}/follow-ups?page=1&page_size=20",
        f"{COURSE_URL}/follow-ups/ask-1/detail",
    ],
)
def test_admin_operation_course_detail_routes_require_operator(
    test_client: object, monkeypatch: object, path: object
) -> None:
    mock_operator(monkeypatch, is_operator=False)

    payload = get_json(test_client, path)
    assert payload["code"] == 401


def test_admin_operation_course_prompt_route_returns_course_prompt(
    app: object, test_client: object
) -> None:
    updated_at = datetime(2026, 4, 3, 15, 30, 0)

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_course(created_at=updated_at)
        DraftShifu.query.filter(DraftShifu.shifu_bid == COURSE_BID).update(
            {DraftShifu.llm_system_prompt: "course system prompt"},
            synchronize_session=False,
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/prompt")
    assert payload["data"] == {
        "course_prompt": "course system prompt",
    }


@pytest.mark.parametrize("published", [False, True])
@pytest.mark.parametrize(
    ("course_prompt", "expected"),
    [
        ("course system prompt", "course system prompt"),
        ("  course system prompt\n", "course system prompt"),
        (" \n", ""),
    ],
)
def test_admin_operation_course_chapter_detail_route_returns_course_prompt(
    app: object,
    test_client: object,
    course_prompt: str,
    published: bool,
    expected: str,
) -> None:
    """Follow-up context never replaces even a blank course prompt."""
    updated_at = datetime(2026, 4, 3, 15, 30, 0)

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_course(
            created_at=updated_at, llm_system_prompt=course_prompt, published=published
        )
        _seed_outline(
            outline_item_bid="chapter-1",
            title="Chapter 1",
            position="1",
            follow_up_context="Chapter summary",
            updated_at=updated_at,
        )
        _seed_outline(
            outline_item_bid="lesson-1",
            title="Lesson 1",
            position="1.1",
            parent_bid="chapter-1",
            updated_at=updated_at,
            content="# Lesson 1 content",
            follow_up_context="Lesson summary",
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/chapters/lesson-1/detail")
    assert payload["data"] == {
        "outline_item_bid": "lesson-1",
        "title": "Lesson 1",
        "content": "# Lesson 1 content",
        "llm_system_prompt": expected,
    }


def test_admin_operation_course_detail_route_keeps_empty_draft_outline(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)
    updated_at = datetime(2026, 4, 3, 15, 30, 0)

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_course(created_at=created_at, updated_at=updated_at)
        _seed_outline(
            model=PublishedOutlineItem,
            outline_item_bid="published-chapter",
            title="Published Chapter",
            position="1",
            updated_at=created_at,
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/detail")
    assert payload["data"]["basic_info"]["course_name"] == "Draft Detail Course"
    assert payload["data"]["chapters"] == []


def test_admin_operation_course_detail_route_ignores_soft_deleted_latest_outline_revision(
    app: object, test_client: object
) -> None:
    updated_at = datetime(2026, 4, 3, 15, 30, 0)

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_course(created_at=updated_at)
        for title, deleted in (("Chapter 1", 0), ("Chapter 1 deleted", 1)):
            _seed_outline(
                outline_item_bid="chapter-1",
                title=title,
                position="1",
                item_type=UNIT_TYPE_VALUE_GUEST,
                updated_at=updated_at,
                deleted=deleted,
            )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/detail")
    assert payload["data"]["chapters"] == []


@pytest.mark.parametrize(
    ("seed_course", "path", "error_key"),
    [
        pytest.param(
            False,
            "/api/shifu/admin/operations/courses/missing-course/detail",
            "server.shifu.shifuNotFound",
            id="detail-missing-course",
        ),
        pytest.param(
            False,
            "/api/shifu/admin/operations/courses/missing-course/credit-usages"
            "?page=1&page_size=20&view=grouped&keyword=&mode=&start_time=&end_time=",
            "server.shifu.shifuNotFound",
            id="credit-usages-missing-course",
        ),
        pytest.param(
            True,
            f"{COURSE_URL}/chapters/missing-lesson/detail",
            "server.shifu.outlineItemNotFound",
            id="chapter-detail-missing-outline-item",
        ),
    ],
)
def test_admin_operation_course_routes_reject_missing_resources(
    app: object, test_client: object, seed_course: bool, path: str, error_key: str
) -> None:
    if seed_course:
        with app.app_context():
            _seed_user(app, user_bid="creator-1", phone="13800001234")
            _seed_course(created_at=datetime(2026, 4, 3, 15, 30, 0))
            db.session.commit()

    payload = get_json(test_client, path)
    assert payload["code"] == ERROR_CODE[error_key]


@pytest.mark.parametrize(
    "load_detail",
    [
        pytest.param(
            lambda app: get_operator_course_detail(app, shifu_bid="   "),
            id="course-detail",
        ),
        pytest.param(
            lambda app: get_operator_course_chapter_detail(
                app, shifu_bid="   ", outline_item_bid="lesson-1"
            ),
            id="chapter-detail",
        ),
    ],
)
def test_get_operator_course_details_reject_blank_shifu_bid_with_params_error(
    app: object, load_detail: object
) -> None:
    with pytest.raises(AppError) as exc_info:
        load_detail(app)

    assert exc_info.value.code == ERROR_CODE["server.common.paramsError"]


def test_admin_operation_course_users_route_returns_course_related_users(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)
    updated_at = datetime(2026, 4, 3, 15, 30, 0)

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_user(app, user_bid="student-1", phone="13900001234")
        _seed_user(app, user_bid="student-2", email="student2@example.com")
        _set_user_flags(user_bid="creator-1", is_creator=1)
        _seed_course(created_at=created_at, updated_at=updated_at)
        _seed_outline(
            outline_item_bid="chapter-1",
            title="Chapter 1",
            position="1",
            item_type=UNIT_TYPE_VALUE_GUEST,
            updated_at=updated_at,
        )
        _seed_outline(
            outline_item_bid="lesson-1",
            title="Lesson 1",
            parent_bid="chapter-1",
            position="1.1",
            item_type=UNIT_TYPE_VALUE_TRIAL,
            updated_at=updated_at,
        )
        _seed_outline(
            outline_item_bid="lesson-2",
            title="Lesson 2",
            parent_bid="chapter-1",
            position="1.2",
            updated_at=updated_at,
        )
        _seed_progress(
            outline_item_bid="lesson-1",
            user_bid="student-1",
            status=LEARN_STATUS_IN_PROGRESS,
            created_at=datetime(2026, 4, 4, 10, 0, 0),
            updated_at=datetime(2026, 4, 4, 10, 5, 0),
        )
        _seed_progress(
            outline_item_bid="lesson-1",
            user_bid="student-2",
            status=LEARN_STATUS_COMPLETED,
            created_at=datetime(2026, 4, 2, 9, 0, 0),
            updated_at=datetime(2026, 4, 2, 9, 10, 0),
        )
        _seed_progress(
            outline_item_bid="lesson-2",
            user_bid="student-2",
            status=LEARN_STATUS_COMPLETED,
            created_at=datetime(2026, 4, 3, 9, 0, 0),
            updated_at=datetime(2026, 4, 3, 9, 10, 0),
        )
        _seed_paid_order(
            user_bid="student-1",
            paid_price="99.00",
            created_at=datetime(2026, 4, 5, 8, 0, 0),
        )
        _seed_course_permission(
            user_bid="student-2", created_at=datetime(2026, 4, 2, 8, 30, 0)
        )
        _seed_user_token(
            user_bid="student-1",
            token="token-1",
            created_at=datetime(2026, 4, 5, 9, 0, 0),
        )
        _seed_user_token(
            user_bid="creator-1",
            token="token-creator",
            created_at=datetime(2026, 4, 6, 9, 0, 0),
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/users?page=1&page_size=20")
    assert payload["data"]["total"] == 3

    items_by_user_bid = {item["user_bid"]: item for item in payload["data"]["items"]}
    assert set(items_by_user_bid) == {"creator-1", "student-1", "student-2"}

    creator_item = items_by_user_bid["creator-1"]
    assert creator_item["mobile"] == "13800001234"
    assert creator_item["user_role"] == "creator"
    assert creator_item["learning_status"] == "not_started"
    assert creator_item["learned_lesson_count"] == 0
    assert creator_item["total_lesson_count"] == 2
    assert creator_item["joined_at"] == "2026-04-01T09:00:00Z"
    assert creator_item["last_login_at"] == "2026-04-06T09:00:00Z"

    paid_item = items_by_user_bid["student-1"]
    assert paid_item["mobile"] == "13900001234"
    assert paid_item["user_role"] == "student"
    assert paid_item["learned_lesson_count"] == 1
    assert paid_item["total_lesson_count"] == 2
    assert paid_item["learning_status"] == "learning"
    assert paid_item["is_paid"] is True
    assert paid_item["total_paid_amount"] == "99"
    assert paid_item["joined_at"] == "2026-04-04T10:00:00Z"
    assert paid_item["last_learning_at"] == "2026-04-04T10:05:00Z"
    assert paid_item["last_login_at"] == "2026-04-05T09:00:00Z"

    completed_item = items_by_user_bid["student-2"]
    assert completed_item["email"] == "student2@example.com"
    assert completed_item["user_role"] == "student"
    assert completed_item["learned_lesson_count"] == 2
    assert completed_item["total_lesson_count"] == 2
    assert completed_item["learning_status"] == "completed"
    assert completed_item["is_paid"] is False
    assert completed_item["joined_at"] == "2026-04-02T08:30:00Z"


def test_admin_operation_course_users_route_applies_filters(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)
    updated_at = datetime(2026, 4, 3, 15, 30, 0)

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_user(app, user_bid="student-1", phone="13900001234")
        _set_user_flags(user_bid="creator-1", is_creator=1)
        _seed_course(created_at=created_at, updated_at=updated_at)
        _seed_outline(
            outline_item_bid="lesson-1",
            title="Lesson 1",
            position="1",
            updated_at=updated_at,
        )
        _seed_progress(
            outline_item_bid="lesson-1",
            user_bid="student-1",
            status=LEARN_STATUS_COMPLETED,
            created_at=datetime(2026, 4, 4, 10, 0, 0),
            updated_at=datetime(2026, 4, 4, 10, 5, 0),
        )
        _seed_paid_order(
            user_bid="student-1",
            paid_price="299.00",
            created_at=datetime(2026, 4, 5, 8, 0, 0),
        )
        db.session.commit()

    payload = get_ok(
        test_client,
        f"{COURSE_URL}/users?page=1&page_size=20"
        "&payment_status=paid&learning_status=completed&keyword=1390",
    )
    assert payload["data"]["total"] == 1
    item = payload["data"]["items"][0]
    assert item["user_bid"] == "student-1"
    assert item["total_paid_amount"] == "299"


def test_admin_operation_course_users_route_marks_redeem_orders_as_paid(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)
    updated_at = datetime(2026, 4, 3, 15, 30, 0)

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_user(app, user_bid="redeem-user", phone="13900001235")
        _seed_user(app, user_bid="zero-user", phone="13900001236")
        _set_user_flags(user_bid="creator-1", is_creator=1)
        _seed_course(created_at=created_at, updated_at=updated_at)
        _seed_outline(
            outline_item_bid="lesson-1",
            title="Lesson 1",
            position="1",
            updated_at=updated_at,
        )
        _seed_paid_order(
            user_bid="redeem-user",
            paid_price="0.00",
            payable_price="199.00",
            created_at=datetime(2026, 4, 4, 10, 0, 0),
        )
        _seed_paid_order(
            user_bid="zero-user",
            paid_price="0.00",
            payable_price="0.00",
            created_at=datetime(2026, 4, 5, 10, 0, 0),
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/users?page=1&page_size=20")

    items_by_user_bid = {item["user_bid"]: item for item in payload["data"]["items"]}
    assert items_by_user_bid["redeem-user"]["is_paid"] is True
    assert items_by_user_bid["redeem-user"]["total_paid_amount"] == "199"
    assert items_by_user_bid["zero-user"]["is_paid"] is False
    assert items_by_user_bid["zero-user"]["total_paid_amount"] == "0"

    paid_only_payload = get_ok(
        test_client, f"{COURSE_URL}/users?page=1&page_size=20&payment_status=paid"
    )
    assert paid_only_payload["data"]["total"] == 1
    assert paid_only_payload["data"]["items"][0]["user_bid"] == "redeem-user"


def test_admin_operation_course_detail_metrics_include_credit_usage_and_completed_average(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_user(app, user_bid="student-completed", phone="13900001235")
        _seed_user(app, user_bid="student-learning", phone="13900001236")
        _set_user_flags(user_bid="creator-1", is_creator=1)
        _seed_course(created_at=created_at)
        _seed_outline(
            outline_item_bid="chapter-1",
            title="Chapter 1",
            position="1",
            updated_at=created_at,
        )
        for lesson_bid, position in [("lesson-1", "1.1"), ("lesson-2", "1.2")]:
            _seed_outline(
                outline_item_bid=lesson_bid,
                parent_bid="chapter-1",
                title=lesson_bid,
                position=position,
                updated_at=created_at,
            )
            _seed_progress(
                outline_item_bid=lesson_bid,
                user_bid="student-completed",
                status=LEARN_STATUS_COMPLETED,
                created_at=created_at,
            )
        _seed_progress(
            outline_item_bid="lesson-1",
            user_bid="student-learning",
            status=LEARN_STATUS_COMPLETED,
            created_at=created_at,
        )
        _seed_progress(
            outline_item_bid="lesson-2",
            user_bid="student-learning",
            status=LEARN_STATUS_IN_PROGRESS,
            created_at=created_at,
        )
        _seed_credit_usage(
            usage_bid="usage-completed",
            user_bid="student-completed",
            outline_item_bid="lesson-1",
            progress_record_bid="progress-completed",
            usage_type=BILL_USAGE_TYPE_LLM,
            provider="openai",
            model="gpt-4.1",
            consumed_credits=Decimal(12),
            created_at=datetime(2026, 4, 4, 10, 0, 0),
            extra={"generation_name": "lesson_runtime/run_llm/Lesson 1"},
        )
        _seed_credit_usage(
            usage_bid="usage-learning",
            user_bid="student-learning",
            outline_item_bid="lesson-1",
            progress_record_bid="progress-learning",
            usage_type=BILL_USAGE_TYPE_LLM,
            provider="openai",
            model="gpt-4.1",
            consumed_credits=Decimal(8),
            created_at=datetime(2026, 4, 4, 11, 0, 0),
            extra={"generation_name": "lesson_runtime/run_llm/Lesson 1"},
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/detail")
    assert payload["data"]["metrics"]["credit_consumed_total"] == 20
    assert payload["data"]["metrics"]["credit_usage_count"] == 2
    assert payload["data"]["metrics"]["credit_user_count"] == 2
    assert payload["data"]["metrics"]["completed_credit_user_count"] == 1
    assert payload["data"]["metrics"]["completed_user_avg_credits"] == 12


def test_admin_operation_course_credit_usages_route_returns_grouped_rows_and_filters(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_user(
            app, user_bid="student-1", phone="13900001235", email="student1@example.com"
        )
        _seed_user(
            app, user_bid="student-2", phone="13900001236", email="student2@example.com"
        )
        _set_user_flags(user_bid="creator-1", is_creator=1)
        _seed_course(created_at=created_at)
        _seed_chapter_with_lesson(updated_at=created_at)
        _seed_outline(
            outline_item_bid="chapter-2",
            title="Chapter 2",
            position="2",
            updated_at=created_at,
        )
        _seed_outline(
            outline_item_bid="lesson-2",
            parent_bid="chapter-2",
            title="Lesson 2",
            position="2.1",
            updated_at=created_at,
        )

        _seed_credit_usage(
            usage_bid="usage-learn-1",
            user_bid="student-1",
            outline_item_bid="lesson-1",
            progress_record_bid="progress-1",
            usage_type=BILL_USAGE_TYPE_LLM,
            provider="openai",
            model="gpt-4.1",
            consumed_credits=Decimal(5),
            created_at=datetime(2026, 4, 4, 10, 0, 0),
            extra={"generation_name": "lesson_runtime/run_llm/Lesson 1"},
        )
        _seed_credit_usage(
            usage_bid="usage-learn-2",
            user_bid="student-2",
            outline_item_bid="lesson-2",
            progress_record_bid="progress-3",
            usage_type=BILL_USAGE_TYPE_LLM,
            provider="openai",
            model="gpt-4.1-mini",
            consumed_credits=Decimal(2),
            created_at=datetime(2026, 4, 3, 8, 0, 0),
            extra={},
        )
        _seed_credit_usage(
            usage_bid="usage-ask-1",
            user_bid="student-2",
            outline_item_bid="lesson-2",
            progress_record_bid="progress-2",
            generated_block_bid="answer-ask-1",
            usage_type=BILL_USAGE_TYPE_LLM,
            provider="openai",
            model="gpt-4.1-mini",
            consumed_credits=Decimal(3),
            created_at=datetime(2026, 4, 5, 11, 0, 0),
            extra={"generation_name": "lesson_ask/user_follow_ask/Lesson 2"},
        )
        _seed_credit_usage(
            usage_bid="usage-listen-1",
            user_bid="student-1",
            outline_item_bid="lesson-1",
            progress_record_bid="progress-1",
            generated_block_bid="audio-block-1",
            usage_type=BILL_USAGE_TYPE_TTS,
            provider="volcengine",
            model="cancan-2.0",
            consumed_credits=Decimal(12),
            created_at=datetime(2026, 4, 6, 12, 0, 0),
        )
        _seed_credit_usage(
            usage_bid="usage-preview-1",
            user_bid="student-1",
            outline_item_bid="lesson-1",
            progress_record_bid="progress-preview",
            usage_type=BILL_USAGE_TYPE_LLM,
            provider="openai",
            model="gpt-4.1-nano",
            consumed_credits=Decimal(1),
            created_at=datetime(2026, 4, 7, 12, 0, 0),
            usage_scene=BILL_USAGE_SCENE_PREVIEW,
            extra={"generation_name": "lesson_preview/run_llm/Lesson 1"},
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/credit-usages?page=1&page_size=20")
    assert payload["data"]["view"] == "grouped"
    assert payload["data"]["total"] == 5
    assert [item["group_key"] for item in payload["data"]["items"]] == [
        "student-1:lesson-1:preview:learn",
        "student-1:lesson-1:learn:listen",
        "student-2:lesson-2:learn:ask",
        "student-1:lesson-1:learn:learn",
        "student-2:lesson-2:learn:learn",
    ]
    assert payload["data"]["items"][0]["usage_bid"] == "usage-preview-1"
    assert payload["data"]["items"][0]["usage_scene"] == "preview"
    assert payload["data"]["items"][0]["usage_mode"] == "learn"
    assert payload["data"]["items"][0]["consumed_credits"] == 1
    assert payload["data"]["items"][1]["usage_bid"] == "usage-listen-1"
    assert payload["data"]["items"][1]["usage_scene"] == "learn"
    assert payload["data"]["items"][1]["usage_mode"] == "listen"
    assert payload["data"]["items"][1]["usage_count"] == 1
    assert payload["data"]["items"][1]["model_variant_count"] == 1
    assert payload["data"]["items"][1]["consumed_credits"] == 12
    assert payload["data"]["items"][2]["usage_mode"] == "ask"
    assert payload["data"]["items"][2]["email"] == "student2@example.com"
    assert payload["data"]["items"][2]["chapter_title"] == "Chapter 2"
    assert payload["data"]["items"][3]["usage_mode"] == "learn"
    assert payload["data"]["items"][3]["consumed_credits"] == 5

    filtered_payload = get_ok(
        test_client,
        f"{COURSE_URL}/credit-usages?page=1&page_size=20"
        "&keyword=student2@example.com&mode=ask&start_time=2026-04-05&end_time=2026-04-05",
    )
    assert filtered_payload["data"]["total"] == 1
    assert (
        filtered_payload["data"]["items"][0]["group_key"]
        == "student-2:lesson-2:learn:ask"
    )
    assert filtered_payload["data"]["items"][0]["usage_bid"] == "usage-ask-1"

    phone_filtered_payload = get_ok(
        test_client,
        f"{COURSE_URL}/credit-usages?page=1&page_size=20"
        "&keyword=13900001235&mode=listen",
    )
    assert phone_filtered_payload["data"]["total"] == 1
    assert (
        phone_filtered_payload["data"]["items"][0]["group_key"]
        == "student-1:lesson-1:learn:listen"
    )
    assert phone_filtered_payload["data"]["items"][0]["usage_count"] == 1
    assert phone_filtered_payload["data"]["items"][0]["consumed_credits"] == 12

    learn_filtered_payload = get_ok(
        test_client, f"{COURSE_URL}/credit-usages?page=1&page_size=20&mode=learn"
    )
    assert learn_filtered_payload["data"]["total"] == 3
    assert [item["group_key"] for item in learn_filtered_payload["data"]["items"]] == [
        "student-1:lesson-1:preview:learn",
        "student-1:lesson-1:learn:learn",
        "student-2:lesson-2:learn:learn",
    ]
    assert learn_filtered_payload["data"]["items"][0]["usage_scene"] == "preview"
    assert learn_filtered_payload["data"]["items"][0]["usage_mode"] == "learn"
    assert learn_filtered_payload["data"]["items"][0]["consumed_credits"] == 1

    preview_filtered_payload = get_ok(
        test_client,
        f"{COURSE_URL}/credit-usages?page=1&page_size=20&usage_scene=preview",
    )
    assert preview_filtered_payload["data"]["total"] == 1
    assert (
        preview_filtered_payload["data"]["items"][0]["group_key"]
        == "student-1:lesson-1:preview:learn"
    )

    paged_payload = get_ok(
        test_client, f"{COURSE_URL}/credit-usages?page=2&page_size=2"
    )
    assert paged_payload["data"]["total"] == 5
    assert [item["group_key"] for item in paged_payload["data"]["items"]] == [
        "student-2:lesson-2:learn:ask",
        "student-1:lesson-1:learn:learn",
    ]

    partial_phone_filtered_payload = get_ok(
        test_client,
        f"{COURSE_URL}/credit-usages?page=1&page_size=20&keyword=1390000123",
    )
    assert partial_phone_filtered_payload["data"]["total"] == 0

    nickname_filtered_payload = get_ok(
        test_client, f"{COURSE_URL}/credit-usages?page=1&page_size=20&keyword=studen"
    )
    assert nickname_filtered_payload["data"]["total"] == 5

    raw_payload = get_ok(
        test_client, f"{COURSE_URL}/credit-usages?page=1&page_size=20&view=raw"
    )
    assert raw_payload["data"]["view"] == "raw"
    assert raw_payload["data"]["total"] == 5
    assert [item["group_key"] for item in raw_payload["data"]["items"]] == [
        "usage-preview-1",
        "usage-listen-1",
        "usage-ask-1",
        "usage-learn-1",
        "usage-learn-2",
    ]
    assert raw_payload["data"]["items"][0]["usage_scene"] == "preview"
    assert raw_payload["data"]["items"][0]["usage_mode"] == "learn"


def test_course_credit_usages_group_and_filter_old_and_new_course_level_activity(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9)
    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _set_user_flags(user_bid="creator-1", is_creator=1)
        _seed_course(created_at=created_at)
        with unit_of_work():
            for bid, scene, kind, extra in (
                ("old-ask", BILL_USAGE_SCENE_LEGACY_DEBUG, BILL_USAGE_TYPE_LLM, {}),
                ("new-ask", BILL_USAGE_SCENE_TRYOUT, BILL_USAGE_TYPE_LLM, {}),
                ("audio", BILL_USAGE_SCENE_TRYOUT, BILL_USAGE_TYPE_TTS, {}),
                ("old-audio", BILL_USAGE_SCENE_PREVIEW, BILL_USAGE_TYPE_TTS, {}),
                ("editor-audio", BILL_USAGE_SCENE_DEBUG, BILL_USAGE_TYPE_TTS, {}),
                ("editor-blank", BILL_USAGE_SCENE_DEBUG, BILL_USAGE_TYPE_LLM, {}),
                ("hidden-debug", BILL_USAGE_SCENE_DEBUG, BILL_USAGE_TYPE_TTS, {}),
                ("hidden-audio", BILL_USAGE_SCENE_PREVIEW, BILL_USAGE_TYPE_TTS, {}),
                (
                    "summary",
                    BILL_USAGE_SCENE_LEGACY_DEBUG,
                    BILL_USAGE_TYPE_LLM,
                    {"generation_name": "shifu_summary"},
                ),
                ("lesson", BILL_USAGE_SCENE_PROD, BILL_USAGE_TYPE_LLM, {}),
                ("preview", BILL_USAGE_SCENE_PREVIEW, BILL_USAGE_TYPE_LLM, {}),
            ):
                _seed_credit_usage(
                    usage_bid=bid,
                    user_bid="creator-1",
                    outline_item_bid="hidden" if bid.startswith("hidden-") else "",
                    usage_scene=scene,
                    usage_type=kind,
                    provider="openai",
                    model="gpt-4.1",
                    consumed_credits=Decimal(1),
                    created_at=created_at,
                    extra=extra,
                )

    url = f"{COURSE_URL}/credit-usages"
    metrics = get_ok(test_client, f"{COURSE_URL}/detail")["data"]["metrics"]
    assert metrics["credit_consumed_total"] == metrics["credit_usage_count"] == 6
    grouped = get_ok(test_client, f"{url}?usage_scene=all&mode=all")["data"]
    assert grouped["total"] == 5
    assert {
        (row["usage_scene"], row["usage_mode"]): row["usage_count"]
        for row in grouped["items"]
    } == {
        ("tryout", "test_ask"): 2,
        ("tryout", "audition"): 1,
        ("preview", "audition"): 1,
        ("debug", "audition"): 1,
        ("publish", "other"): 1,
    }
    for scene, expected in (("debug", "editor-audio"), ("preview", "old-audio")):
        audition = get_ok(
            test_client,
            f"{url}/details?user_bid=creator-1&usage_scene={scene}&mode=audition",
        )["data"]
        assert audition["total"] == 1
        assert audition["items"][0]["usage_bid"] == expected
        assert audition["items"][0]["usage_mode"] == "audition"
    raw = get_ok(test_client, f"{url}?view=raw&usage_scene=tryout&mode=test_ask")[
        "data"
    ]
    assert {
        (row["usage_bid"], row["usage_scene"], row["usage_mode"])
        for row in raw["items"]
    } == {("old-ask", "tryout", "test_ask"), ("new-ask", "tryout", "test_ask")}
    details = get_ok(
        test_client,
        f"{url}/details?user_bid=creator-1&outline_item_bid=&usage_scene=tryout&mode=test_ask&page=2&page_size=1",
    )["data"]
    assert details["total"] == 2
    assert details["items"][0]["usage_bid"] == "old-ask"
    assert details["items"][0]["usage_mode"] == "test_ask"
    assert details["items"][0]["usage_scene"] == "tryout"
    other_user = get_ok(
        test_client,
        f"{url}/details?user_bid=unrelated&usage_scene=tryout&mode=test_ask",
    )["data"]
    assert other_user["total"] == 0


@pytest.mark.parametrize(
    ("scene", "kind", "lesson"),
    [
        (BILL_USAGE_SCENE_PROD, BILL_USAGE_TYPE_LLM, "lesson-1"),
        (BILL_USAGE_SCENE_DEBUG, BILL_USAGE_TYPE_LLM, "lesson-1"),
        (BILL_USAGE_SCENE_DEBUG, BILL_USAGE_TYPE_TTS, ""),
        (BILL_USAGE_SCENE_TRYOUT, BILL_USAGE_TYPE_LLM, ""),
        (BILL_USAGE_SCENE_PREVIEW, BILL_USAGE_TYPE_TTS, ""),
    ],
)
def test_credit_usage_details_match_group_date_range_before_pagination(
    app: object, test_client: object, scene: int, kind: int, lesson: str
) -> None:
    created_at = datetime(2026, 4, 1)
    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_course(created_at=created_at)
        with unit_of_work():
            _seed_chapter_with_lesson(updated_at=created_at)
            for bid, timestamp in (
                ("before", datetime(2026, 4, 6, 23, 59, 59)),
                ("first", datetime(2026, 4, 7)),
                ("last", datetime(2026, 4, 8, 23, 59, 59)),
                ("after", datetime(2026, 4, 9)),
            ):
                _seed_credit_usage(
                    usage_bid=bid,
                    user_bid="creator-1",
                    outline_item_bid=lesson,
                    usage_scene=scene,
                    usage_type=kind,
                    provider="test",
                    model="model",
                    consumed_credits=Decimal(1),
                    created_at=timestamp,
                )

    url = f"{COURSE_URL}/credit-usages"
    dates = "start_time=2026-04-07&end_time=2026-04-08"
    (group,) = get_ok(test_client, f"{url}?{dates}")["data"]["items"]
    assert group["usage_count"] == 2
    for page, expected in enumerate(("last", "first"), start=1):
        detail = get_ok(
            test_client,
            f"{url}/details?{dates}&page={page}&page_size=1"
            f"&user_bid={group['user_bid']}&outline_item_bid={lesson}"
            f"&usage_scene={group['usage_scene']}&mode={group['usage_mode']}",
        )["data"]
        assert detail["total"] == detail["page_count"] == group["usage_count"]
        assert [row["usage_bid"] for row in detail["items"]] == [expected]


def test_admin_operation_course_credit_usage_model_labels_are_cached_per_request(
    app: object, test_client: object, monkeypatch: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)
    load_counts = {"llm": 0, "tts": 0}

    def fake_get_current_models(_app: object) -> object:
        load_counts["llm"] += 1
        return [
            {"model": "gpt-known", "display_name": "GPT Known"},
            {"model": "shared-model", "display_name": "Shared Model"},
        ]

    def fake_get_all_provider_configs() -> object:
        load_counts["tts"] += 1
        return {
            "providers": [],
            "model_options": [
                {
                    "provider": "volcengine",
                    "model": "seed-tts-2.0",
                    "label": "Flagship Voice",
                }
            ],
        }

    monkeypatch.setattr(
        "flaskr.service.shifu.admin_operations.courses_credit_usage.get_current_models",
        fake_get_current_models,
    )
    monkeypatch.setattr(
        "flaskr.service.shifu.admin_operations.courses_credit_usage.get_all_provider_configs",
        fake_get_all_provider_configs,
    )
    install_llm_routes(
        monkeypatch,
        {
            "gpt-known": ("openai", "gpt-known"),
            "shared-model": ("gemini", "shared-model"),
        },
    )

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_user(app, user_bid="student-1", phone="13900001235")
        _set_user_flags(user_bid="creator-1", is_creator=1)
        _seed_course(created_at=created_at)
        _seed_chapter_with_lesson(updated_at=created_at)
        usage_specs = [
            ("usage-llm-1", BILL_USAGE_TYPE_LLM, "openai", "gpt-known", "4"),
            ("usage-llm-2", BILL_USAGE_TYPE_LLM, "gemini", "shared-model", "3"),
            ("usage-tts-1", BILL_USAGE_TYPE_TTS, "volcengine", "seed-tts-2.0", "2"),
            ("usage-legacy-1", BILL_USAGE_TYPE_LLM, "legacy", "old-model-260101", "1"),
        ]
        for index, (usage_bid, usage_type, provider, model, credit_amount) in enumerate(
            usage_specs
        ):
            _seed_credit_usage(
                usage_bid=usage_bid,
                user_bid="student-1",
                outline_item_bid="lesson-1",
                progress_record_bid=f"progress-{index}",
                usage_type=usage_type,
                provider=provider,
                model=model,
                consumed_credits=Decimal(credit_amount),
                created_at=datetime(2026, 4, 4, 10, index, 0),
                extra={"generation_name": f"lesson_runtime/run_llm/{index}"},
            )
        db.session.commit()

    raw_payload = get_ok(
        test_client, f"{COURSE_URL}/credit-usages?page=1&page_size=20&view=raw"
    )
    assert load_counts == {"llm": 1, "tts": 1}
    raw_labels = {
        item["usage_bid"]: item["model_label"] for item in raw_payload["data"]["items"]
    }
    assert raw_labels["usage-llm-1"] == "GPT Known"
    assert raw_labels["usage-llm-2"] == "Shared Model"
    assert raw_labels["usage-tts-1"] == "Flagship Voice"
    assert raw_labels["usage-legacy-1"] == "Old-Model"

    grouped_payload = get_ok(
        test_client, f"{COURSE_URL}/credit-usages?page=1&page_size=20"
    )
    assert load_counts == {"llm": 2, "tts": 2}
    grouped_labels = {
        item["usage_bid"]: item["model_label"]
        for item in grouped_payload["data"]["items"]
    }
    assert grouped_labels["usage-tts-1"] == "Flagship Voice"
    assert grouped_labels["usage-legacy-1"] == "Old-Model"

    detail_payload = get_ok(
        test_client,
        f"{COURSE_URL}/credit-usages/details"
        "?page=1&page_size=20&user_bid=student-1&outline_item_bid=lesson-1",
    )
    assert load_counts == {"llm": 3, "tts": 3}
    detail_labels = {
        item["usage_bid"]: item["model_label"]
        for item in detail_payload["data"]["items"]
    }
    assert detail_labels == raw_labels


def test_admin_operation_course_credit_usages_ignores_blank_model_variant(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_user(
            app, user_bid="student-1", phone="13900001235", email="student1@example.com"
        )
        _set_user_flags(user_bid="creator-1", is_creator=1)
        _seed_course(created_at=created_at)
        _seed_chapter_with_lesson(updated_at=created_at)
        _seed_credit_usage(
            usage_bid="usage-blank-model",
            user_bid="student-1",
            outline_item_bid="lesson-1",
            usage_type=BILL_USAGE_TYPE_LLM,
            provider="",
            model="",
            consumed_credits=Decimal(5),
            created_at=datetime(2026, 4, 4, 10, 0, 0),
            extra={"generation_name": "lesson_runtime/run_llm/Lesson 1"},
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/credit-usages?page=1&page_size=20")
    assert payload["data"]["total"] == 1
    assert payload["data"]["items"][0]["model_variant_count"] == 0


def test_admin_operation_course_credit_usage_details_route_returns_rows_and_summary(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_user(app, user_bid="student-1", phone="13900001235")
        _set_user_flags(user_bid="creator-1", is_creator=1)
        _seed_course(created_at=created_at)
        _seed_chapter_with_lesson(updated_at=created_at)
        _seed_credit_usage(
            usage_bid="usage-detail-1",
            user_bid="student-1",
            outline_item_bid="lesson-1",
            progress_record_bid="progress-1",
            generated_block_bid="block-detail-1",
            usage_type=BILL_USAGE_TYPE_LLM,
            provider="openai",
            model="gpt-4.1",
            consumed_credits=Decimal(5),
            created_at=datetime(2026, 4, 4, 10, 0, 0),
            extra={"generation_name": "lesson_runtime/run_llm/Lesson 1"},
        )
        _seed_generated_element(
            element_bid="element-detail-collision",
            progress_record_bid="progress-other",
            user_bid="student-other",
            generated_block_bid="block-detail-1",
            outline_item_bid="lesson-other",
            shifu_bid="other-course",
            created_at=datetime(2026, 4, 4, 10, 0, 1),
            content_text="Wrong course output",
        )
        _seed_generated_element(
            element_bid="element-detail-1",
            progress_record_bid="progress-1",
            user_bid="student-1",
            generated_block_bid="block-detail-1",
            outline_item_bid="lesson-1",
            created_at=datetime(2026, 4, 4, 10, 0, 1),
            content_text="Generated answer",
        )
        db.session.commit()

    payload = get_ok(
        test_client,
        f"{COURSE_URL}/credit-usages/details"
        "?page=1&page_size=10&user_bid=student-1&outline_item_bid=lesson-1&mode=learn",
    )
    assert payload["data"]["page"] == 1
    assert payload["data"]["page_size"] == 10
    assert payload["data"]["total"] == 1
    assert payload["data"]["page_count"] == 1
    item = payload["data"]["items"][0]
    assert item["usage_bid"] == "usage-detail-1"
    assert item["consumed_credits"] == 5
    assert item["input_tokens"] == 100
    assert item["output_tokens"] == 200
    assert item["provider"] == "openai"
    assert item["model"] == "gpt-4.1"
    assert item["model_label"] == "GPT-4.1"
    assert item["output_summary"] == "Generated answer"


def test_admin_operation_course_credit_usage_details_route_paginates_and_filters_mode(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_user(app, user_bid="student-1", phone="13900001235")
        _set_user_flags(user_bid="creator-1", is_creator=1)
        _seed_course(created_at=created_at)
        _seed_outline(
            outline_item_bid="lesson-1",
            title="Lesson 1",
            position="1",
            updated_at=created_at,
        )
        for index in range(3):
            _seed_credit_usage(
                usage_bid=f"usage-detail-{index}",
                user_bid="student-1",
                outline_item_bid="lesson-1",
                usage_type=BILL_USAGE_TYPE_LLM,
                provider="openai",
                model="gpt-4.1",
                consumed_credits=Decimal(1),
                created_at=datetime(2026, 4, 4, 10, index, 0),
                extra={"generation_name": "lesson_runtime/run_llm/Lesson 1"},
            )
        _seed_credit_usage(
            usage_bid="usage-detail-listen",
            user_bid="student-1",
            outline_item_bid="lesson-1",
            usage_type=BILL_USAGE_TYPE_TTS,
            provider="volcengine",
            model="cancan-2.0",
            consumed_credits=Decimal(2),
            created_at=datetime(2026, 4, 4, 11, 0, 0),
        )
        db.session.commit()

    payload = get_ok(
        test_client,
        f"{COURSE_URL}/credit-usages/details"
        "?page=2&page_size=2&user_bid=student-1&outline_item_bid=lesson-1&mode=learn",
    )
    assert payload["data"]["total"] == 3
    assert payload["data"]["page_count"] == 2
    assert [item["usage_bid"] for item in payload["data"]["items"]] == [
        "usage-detail-0"
    ]
    assert payload["data"]["items"][0]["output_summary"] == ""


def test_admin_operation_course_credit_usages_grouped_view_keeps_rows_without_progress_separate(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 2, 9, 0, 0)

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_user(app, user_bid="student-1", phone="13900001235")
        _set_user_flags(user_bid="creator-1", is_creator=1)
        _seed_course(created_at=created_at)
        _seed_chapter_with_lesson(updated_at=created_at)
        _seed_credit_usage(
            usage_bid="usage-no-progress-1",
            user_bid="student-1",
            outline_item_bid="lesson-1",
            progress_record_bid="",
            usage_type=BILL_USAGE_TYPE_LLM,
            provider="openai",
            model="gpt-4.1",
            consumed_credits=Decimal(2),
            created_at=datetime(2026, 4, 4, 10, 0, 0),
            extra={"generation_name": "lesson_runtime/run_llm/Lesson 1"},
        )
        _seed_credit_usage(
            usage_bid="usage-no-progress-2",
            user_bid="student-1",
            outline_item_bid="lesson-1",
            progress_record_bid="",
            usage_type=BILL_USAGE_TYPE_LLM,
            provider="openai",
            model="gpt-4.1-mini",
            consumed_credits=Decimal(3),
            created_at=datetime(2026, 4, 4, 11, 0, 0),
            extra={"generation_name": "lesson_runtime/run_llm/Lesson 1"},
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/credit-usages?page=1&page_size=20")
    assert payload["data"]["view"] == "grouped"
    assert payload["data"]["total"] == 1
    assert [item["group_key"] for item in payload["data"]["items"]] == [
        "student-1:lesson-1:learn:learn",
    ]
    assert payload["data"]["items"][0]["usage_count"] == 2
    assert payload["data"]["items"][0]["consumed_credits"] == 5


def test_admin_operation_course_credit_usages_route_aggregates_split_ledgers(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 2, 9, 0, 0)

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_user(
            app, user_bid="student-1", phone="13900001235", email="student1@example.com"
        )
        _set_user_flags(user_bid="creator-1", is_creator=1)
        _seed_course(created_at=created_at)
        _seed_chapter_with_lesson(updated_at=created_at)
        _seed_credit_usage(
            usage_bid="usage-split-1",
            user_bid="student-1",
            outline_item_bid="lesson-1",
            progress_record_bid="progress-1",
            usage_type=BILL_USAGE_TYPE_LLM,
            provider="openai",
            model="gpt-4.1",
            consumed_credits=Decimal(5),
            created_at=datetime(2026, 4, 4, 10, 0, 0),
            extra={"generation_name": "lesson_runtime/run_llm/Lesson 1"},
        )
        db.session.add(
            CreditLedgerEntry(
                ledger_bid="ledger-usage-split-1-extra",
                creator_bid="creator-1",
                wallet_bid="wallet-1",
                wallet_bucket_bid="bucket-2",
                entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
                source_type=CREDIT_SOURCE_TYPE_USAGE,
                source_bid="usage-split-1",
                idempotency_key="usage:usage-split-1:consume:extra",
                amount=Decimal(-3),
                balance_after=Decimal(97),
                expires_at=None,
                consumable_from=datetime(2026, 4, 4, 10, 0, 0),
                metadata_json={},
                created_at=datetime(2026, 4, 4, 10, 0, 1),
                updated_at=datetime(2026, 4, 4, 10, 0, 1),
            )
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/credit-usages?page=1&page_size=20")
    assert payload["data"]["total"] == 1
    assert len(payload["data"]["items"]) == 1
    assert payload["data"]["items"][0]["usage_bid"] == "usage-split-1"
    assert payload["data"]["items"][0]["consumed_credits"] == 8


def test_admin_operation_course_asks_route_returns_summary_and_filters(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)
    updated_at = datetime(2026, 4, 3, 15, 30, 0)

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_user(app, user_bid="student-1", phone="13900001235")
        _seed_user(app, user_bid="student-2", email="student2@example.com")
        _set_user_flags(user_bid="creator-1", is_creator=1)
        _seed_course(created_at=created_at, updated_at=updated_at)
        _seed_chapter_with_lesson(updated_at=updated_at)
        _seed_outline(
            outline_item_bid="chapter-2",
            title="Chapter 2",
            position="2",
            updated_at=updated_at,
        )
        _seed_outline(
            outline_item_bid="lesson-2",
            parent_bid="chapter-2",
            title="Lesson 2",
            position="2.1",
            updated_at=updated_at,
        )
        _seed_progress(
            outline_item_bid="lesson-1",
            user_bid="student-1",
            status=LEARN_STATUS_IN_PROGRESS,
            created_at=datetime(2026, 4, 4, 10, 0, 0),
        )
        _seed_progress(
            outline_item_bid="lesson-2",
            user_bid="student-2",
            status=LEARN_STATUS_IN_PROGRESS,
            created_at=datetime(2026, 4, 5, 11, 0, 0),
        )
        _seed_ask_pair(
            ask_bid="ask-1",
            ask_content="Why is chapter one calculated like this?",
            ask_position=1,
            ask_created_at=datetime(2026, 4, 4, 10, 1, 0),
            answer_bid="answer-1",
            answer_content="Because chapter one uses the base branch.",
            answer_created_at=datetime(2026, 4, 4, 10, 1, 3),
        )
        _seed_teacher_output_block(
            generated_block_bid="source-interaction-2",
            block_type=BLOCK_TYPE_MDINTERACTION_VALUE,
            position=2,
            created_at=datetime(2026, 4, 4, 10, 1, 30),
            block_content_conf="Please describe your understanding before step two.",
        )
        _seed_ask_pair(
            ask_bid="ask-2",
            ask_content="Can you explain the second step?",
            ask_position=2,
            ask_created_at=datetime(2026, 4, 4, 10, 2, 0),
            answer_bid="answer-2",
            answer_content="The second step expands the formula.",
            answer_created_at=datetime(2026, 4, 4, 10, 2, 3),
        )
        _seed_ask_pair(
            outline_item_bid="lesson-2",
            progress_record_bid="progress-student-2-lesson-2-602",
            user_bid="student-2",
            ask_bid="ask-3",
            ask_content="Why is chapter two different?",
            ask_position=1,
            ask_created_at=datetime(2026, 4, 5, 11, 1, 0),
            answer_bid="answer-3",
            answer_content="Chapter two uses a different content response block.",
            answer_created_at=datetime(2026, 4, 5, 11, 1, 2),
            answer_type=BLOCK_TYPE_MDCONTENT_VALUE,
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/asks?page=1&page_size=20")
    assert (
        payload["data"]
        == get_ok(test_client, f"{COURSE_URL}/follow-ups?page=1&page_size=20")["data"]
    )
    assert payload["data"]["summary"] == {
        "follow_up_count": 3,
        "user_count": 2,
        "lesson_count": 2,
        "latest_follow_up_at": "2026-04-05T11:01:00Z",
    }
    assert payload["data"]["total"] == 3
    assert [item["generated_block_bid"] for item in payload["data"]["items"]] == [
        "ask-3",
        "ask-2",
        "ask-1",
    ]
    assert payload["data"]["items"][0]["follow_up_content"] == (
        "Why is chapter two different?"
    )
    assert payload["data"]["items"][0]["turn_index"] == 1
    assert payload["data"]["items"][0]["has_source_output"] is False
    assert payload["data"]["items"][1]["turn_index"] == 2
    assert payload["data"]["items"][1]["has_source_output"] is True
    assert payload["data"]["items"][1]["chapter_title"] == "Chapter 1"
    assert payload["data"]["items"][1]["lesson_title"] == "Lesson 1"
    assert payload["data"]["items"][2]["has_source_output"] is False

    paged_payload = get_ok(test_client, f"{COURSE_URL}/asks?page=2&page_size=1")
    assert paged_payload["data"]["summary"] == {
        "follow_up_count": 3,
        "user_count": 2,
        "lesson_count": 2,
        "latest_follow_up_at": "2026-04-05T11:01:00Z",
    }
    assert paged_payload["data"]["total"] == 3
    assert [item["generated_block_bid"] for item in paged_payload["data"]["items"]] == [
        "ask-2",
    ]
    assert paged_payload["data"]["items"][0]["turn_index"] == 2
    assert paged_payload["data"]["items"][0]["has_source_output"] is True

    filtered_payload = get_ok(
        test_client,
        f"{COURSE_URL}/asks?page=1&page_size=20"
        "&keyword=student2@example.com&chapter_keyword=Chapter 2"
        "&start_time=2026-04-05&end_time=2026-04-05",
    )
    assert filtered_payload["data"]["summary"] == {
        "follow_up_count": 1,
        "user_count": 1,
        "lesson_count": 1,
        "latest_follow_up_at": "2026-04-05T11:01:00Z",
    }
    assert filtered_payload["data"]["items"][0]["generated_block_bid"] == "ask-3"
    assert filtered_payload["data"]["items"][0]["has_source_output"] is False

    lightweight_filtered_payload = get_ok(
        test_client,
        f"{COURSE_URL}/asks?page=1&page_size=20"
        "&keyword=student2@example.com&chapter_keyword=Chapter 2"
        "&start_time=2026-04-05&end_time=2026-04-05&include_summary=false",
    )
    assert lightweight_filtered_payload["data"]["summary"] == {
        "follow_up_count": 1,
        "user_count": 0,
        "lesson_count": 0,
        "latest_follow_up_at": None,
    }
    assert lightweight_filtered_payload["data"]["total"] == 1
    assert (
        lightweight_filtered_payload["data"]["items"][0]["generated_block_bid"]
        == "ask-3"
    )

    lesson_filtered_payload = get_ok(
        test_client,
        f"{COURSE_URL}/asks?page=1&page_size=20&chapter_keyword=Lesson 2",
    )
    assert lesson_filtered_payload["data"]["total"] == 1
    assert lesson_filtered_payload["data"]["items"][0]["generated_block_bid"] == "ask-3"

    resolved_filtered_payload = get_ok(
        test_client,
        f"{COURSE_URL}/asks?page=1&page_size=20&source_status=resolved",
    )
    assert resolved_filtered_payload["data"]["total"] == 1
    assert resolved_filtered_payload["data"]["items"][0]["generated_block_bid"] == (
        "ask-2"
    )

    missing_filtered_payload = get_ok(
        test_client,
        f"{COURSE_URL}/asks?page=1&page_size=20&source_status=missing",
    )
    assert missing_filtered_payload["data"]["total"] == 2
    assert [
        item["generated_block_bid"]
        for item in missing_filtered_payload["data"]["items"]
    ] == [
        "ask-3",
        "ask-1",
    ]

    phone_filtered_payload = get_ok(
        test_client, f"{COURSE_URL}/asks?page=1&page_size=20&keyword=13900001235"
    )
    assert phone_filtered_payload["data"]["total"] == 2
    assert [
        item["generated_block_bid"] for item in phone_filtered_payload["data"]["items"]
    ] == [
        "ask-2",
        "ask-1",
    ]

    user_bid_filtered_payload = get_ok(
        test_client, f"{COURSE_URL}/asks?page=1&page_size=20&keyword=student-1"
    )
    assert user_bid_filtered_payload["data"]["total"] == 0


def test_admin_operation_course_asks_route_supports_google_email_credentials(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        create_user_entity(
            user_bid="google-student-1",
            identify="google-student-1",
            nickname="Google Student",
            language="en-US",
            state=1,
        )
        upsert_credential(
            app,
            user_bid="google-student-1",
            provider_name="google",
            subject_id="google-student@example.com",
            subject_format="email",
            identifier="google-student@example.com",
            metadata={},
            verified=True,
        )
        _set_user_flags(user_bid="creator-1", is_creator=1)
        _seed_course(created_at=created_at)
        _seed_chapter_with_lesson(updated_at=created_at)
        _seed_progress(
            outline_item_bid="lesson-1",
            user_bid="google-student-1",
            status=LEARN_STATUS_IN_PROGRESS,
            created_at=datetime(2026, 4, 4, 10, 0, 0),
        )
        _seed_ask_pair(
            progress_record_bid="progress-google-student-1-lesson-1-602",
            user_bid="google-student-1",
            ask_bid="ask-google-1",
            ask_content="Can I search by my Google email?",
            ask_position=1,
            ask_created_at=datetime(2026, 4, 4, 10, 1, 0),
            answer_bid="answer-google-1",
            answer_content="Yes, Google email should resolve correctly.",
            answer_created_at=datetime(2026, 4, 4, 10, 1, 2),
        )
        db.session.commit()

    payload = get_ok(
        test_client,
        f"{COURSE_URL}/asks?page=1&page_size=20&keyword=google-student@example.com",
    )
    assert payload["data"]["total"] == 1
    assert payload["data"]["items"][0]["user_bid"] == "google-student-1"
    assert payload["data"]["items"][0]["email"] == "google-student@example.com"


def test_admin_operation_course_ratings_route_returns_summary_and_filters(
    app: object, test_client: object
) -> None:
    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_user(
            app, user_bid="student-1", phone="13900001235", email="student1@example.com"
        )
        _seed_user(
            app, user_bid="student-2", phone="13900001236", email="student2@example.com"
        )
        _seed_course(created_at=datetime(2026, 4, 1, 9, 0, 0))
        _seed_outline(
            outline_item_bid="chapter-1",
            title="Chapter 1",
            position="1",
            updated_at=datetime(2026, 4, 1, 9, 0, 0),
        )
        _seed_outline(
            outline_item_bid="chapter-2",
            title="Chapter 2",
            position="2",
            updated_at=datetime(2026, 4, 1, 9, 0, 0),
        )
        _seed_outline(
            outline_item_bid="lesson-1",
            title="Lesson 1",
            parent_bid="chapter-1",
            position="1.1",
            updated_at=datetime(2026, 4, 1, 9, 0, 0),
        )
        _seed_outline(
            outline_item_bid="lesson-2",
            title="Lesson 2",
            parent_bid="chapter-2",
            position="2.1",
            updated_at=datetime(2026, 4, 1, 9, 0, 0),
        )
        db.session.add_all(
            [
                _lesson_feedback(
                    "feedback-1",
                    outline_item_bid="lesson-1",
                    progress_record_bid="progress-1",
                    user_bid="student-1",
                    score=5,
                    comment="Very helpful",
                    mode="read",
                    created_at=datetime(2026, 4, 4, 10, 0, 0),
                    updated_at=datetime(2026, 4, 4, 10, 3, 0),
                ),
                _lesson_feedback(
                    "feedback-2",
                    outline_item_bid="lesson-2",
                    progress_record_bid="progress-2",
                    user_bid="student-2",
                    score=3,
                    comment="Needs more examples",
                    mode="listen",
                    created_at=datetime(2026, 4, 5, 11, 0, 0),
                    updated_at=datetime(2026, 4, 5, 11, 2, 0),
                ),
                _lesson_feedback(
                    "feedback-3",
                    outline_item_bid="lesson-2",
                    progress_record_bid="progress-4",
                    user_bid="student-1",
                    score=4,
                    comment="",
                    mode="read",
                    created_at=datetime(2026, 4, 6, 9, 0, 0),
                    updated_at=datetime(2026, 4, 6, 9, 5, 0),
                ),
                _lesson_feedback(
                    "feedback-deleted",
                    outline_item_bid="lesson-2",
                    progress_record_bid="progress-3",
                    user_bid="student-2",
                    score=1,
                    comment="Ignore deleted feedback",
                    mode="read",
                    deleted=1,
                    created_at=datetime(2026, 4, 6, 11, 0, 0),
                    updated_at=datetime(2026, 4, 6, 11, 2, 0),
                ),
            ]
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/ratings?page=1&page_size=20")
    assert payload["data"]["summary"] == {
        "average_score": "4.0",
        "rating_count": 3,
        "user_count": 2,
        "latest_rated_at": "2026-04-06T09:05:00Z",
    }
    assert [item["lesson_feedback_bid"] for item in payload["data"]["items"]] == [
        "feedback-3",
        "feedback-2",
        "feedback-1",
    ]
    assert payload["data"]["items"][1]["chapter_title"] == "Chapter 2"
    assert payload["data"]["items"][1]["lesson_title"] == "Lesson 2"
    assert payload["data"]["items"][1]["mode"] == "listen"
    assert payload["data"]["items"][1]["rated_at"] == "2026-04-05T11:02:00Z"

    filtered_payload = get_ok(
        test_client,
        f"{COURSE_URL}/ratings?page=1&page_size=20"
        "&keyword=student2@example.com&chapter_keyword=Chapter 2"
        "&score=3&mode=listen&start_time=2026-04-05&end_time=2026-04-05",
    )
    assert filtered_payload["data"]["summary"] == {
        "average_score": "3.0",
        "rating_count": 1,
        "user_count": 1,
        "latest_rated_at": "2026-04-05T11:02:00Z",
    }
    assert filtered_payload["data"]["items"][0]["lesson_feedback_bid"] == "feedback-2"

    lightweight_filtered_payload = get_ok(
        test_client,
        f"{COURSE_URL}/ratings?page=1&page_size=20"
        "&keyword=student2@example.com&chapter_keyword=Chapter 2"
        "&score=3&mode=listen&start_time=2026-04-05&end_time=2026-04-05"
        "&include_summary=false",
    )
    assert lightweight_filtered_payload["data"]["summary"] == {
        "average_score": "",
        "rating_count": 0,
        "user_count": 0,
        "latest_rated_at": None,
    }
    assert lightweight_filtered_payload["data"]["total"] == 1
    assert (
        lightweight_filtered_payload["data"]["items"][0]["lesson_feedback_bid"]
        == "feedback-2"
    )

    commented_low_score_payload = get_ok(
        test_client,
        f"{COURSE_URL}/ratings?page=1&page_size=20&has_comment=true&sort_by=score_asc",
    )
    assert commented_low_score_payload["data"]["summary"] == {
        "average_score": "4.0",
        "rating_count": 2,
        "user_count": 2,
        "latest_rated_at": "2026-04-05T11:02:00Z",
    }
    assert [
        item["lesson_feedback_bid"]
        for item in commented_low_score_payload["data"]["items"]
    ] == [
        "feedback-2",
        "feedback-1",
    ]

    nickname_filtered_payload = get_ok(
        test_client, f"{COURSE_URL}/ratings?page=1&page_size=20&keyword=user-st"
    )
    assert nickname_filtered_payload["data"]["total"] == 3


def test_admin_operation_course_ask_detail_route_returns_timeline(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)
    updated_at = datetime(2026, 4, 3, 15, 30, 0)

    with app.app_context():
        _seed_student_lesson(app, created_at=created_at, updated_at=updated_at)
        _seed_ask_pair(
            ask_bid="ask-1",
            ask_content="First question",
            ask_position=1,
            ask_created_at=datetime(2026, 4, 4, 10, 1, 0),
            answer_bid="answer-1",
            answer_content="First answer",
            answer_created_at=datetime(2026, 4, 4, 10, 1, 3),
        )
        _seed_teacher_output_block(
            generated_block_bid="source-content-2",
            block_type=BLOCK_TYPE_MDCONTENT_VALUE,
            position=2,
            created_at=datetime(2026, 4, 4, 10, 1, 30),
            generated_content="Please tell me your current understanding.",
        )
        _seed_ask_pair(
            ask_bid="ask-2",
            ask_content="Second question",
            ask_position=2,
            ask_created_at=datetime(2026, 4, 4, 10, 2, 0),
            answer_bid="answer-2",
            answer_content="Second answer",
            answer_created_at=datetime(2026, 4, 4, 10, 2, 2),
            answer_type=BLOCK_TYPE_MDCONTENT_VALUE,
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/asks/ask-2/detail")
    assert (
        payload["data"]
        == get_ok(test_client, f"{COURSE_URL}/follow-ups/ask-2/detail")["data"]
    )
    assert payload["data"]["basic_info"]["generated_block_bid"] == "ask-2"
    assert payload["data"]["basic_info"]["turn_index"] == 2
    assert payload["data"]["basic_info"]["chapter_title"] == "Chapter 1"
    assert payload["data"]["basic_info"]["lesson_title"] == "Lesson 1"
    assert payload["data"]["current_record"] == {
        "source_output_content": "Please tell me your current understanding.",
        "source_output_type": "content",
        "source_position": 2,
        "source_element_bid": "",
        "source_element_type": "",
        "follow_up_content": "Second question",
        "answer_content": "Second answer",
    }
    assert payload["data"]["timeline"] == [
        {
            "role": "student",
            "content": "First question",
            "created_at": "2026-04-04T10:01:00Z",
            "is_current": False,
        },
        {
            "role": "teacher",
            "content": "First answer",
            "created_at": "2026-04-04T10:01:03Z",
            "is_current": False,
        },
        {
            "role": "student",
            "content": "Second question",
            "created_at": "2026-04-04T10:02:00Z",
            "is_current": True,
        },
        {
            "role": "teacher",
            "content": "Second answer",
            "created_at": "2026-04-04T10:02:02Z",
            "is_current": True,
        },
    ]


def test_admin_operation_course_ask_detail_route_skips_intermediate_blocks_when_resolving_answer(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)

    with app.app_context():
        _seed_student_lesson(app, created_at=created_at)
        db.session.add(
            make_generated_block(
                generated_block_bid="ask-gap-1",
                progress_record_bid="progress-student-1-lesson-1-602",
                user_bid="student-1",
                outline_item_bid="lesson-1",
                shifu_bid=COURSE_BID,
                type=BLOCK_TYPE_MDASK_VALUE,
                role=ROLE_STUDENT,
                generated_content="Question with an intermediate block",
                position=7,
                status=1,
                created_at=datetime(2026, 4, 4, 10, 2, 0),
                updated_at=datetime(2026, 4, 4, 10, 2, 0),
            )
        )
        _seed_teacher_output_block(
            generated_block_bid="source-interaction-gap-1",
            block_type=BLOCK_TYPE_MDINTERACTION_VALUE,
            position=7,
            created_at=datetime(2026, 4, 4, 10, 2, 1),
            block_content_conf="Intermediate prompt block",
        )
        db.session.add(
            make_generated_block(
                generated_block_bid="answer-gap-1",
                progress_record_bid="progress-student-1-lesson-1-602",
                user_bid="student-1",
                outline_item_bid="lesson-1",
                shifu_bid=COURSE_BID,
                type=BLOCK_TYPE_MDANSWER_VALUE,
                role=ROLE_TEACHER,
                generated_content="Answer after an intermediate block",
                position=7,
                status=1,
                created_at=datetime(2026, 4, 4, 10, 2, 3),
                updated_at=datetime(2026, 4, 4, 10, 2, 3),
            )
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/asks/ask-gap-1/detail")
    assert payload["data"]["current_record"]["answer_content"] == (
        "Answer after an intermediate block"
    )
    assert payload["data"]["timeline"] == [
        {
            "role": "student",
            "content": "Question with an intermediate block",
            "created_at": "2026-04-04T10:02:00Z",
            "is_current": True,
        },
        {
            "role": "teacher",
            "content": "Answer after an intermediate block",
            "created_at": "2026-04-04T10:02:03Z",
            "is_current": True,
        },
    ]


def test_admin_operation_course_ask_detail_route_prefers_interaction_source_content(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)

    with app.app_context():
        _seed_student_lesson(app, created_at=created_at)
        _seed_teacher_output_block(
            generated_block_bid="source-interaction-1",
            block_type=BLOCK_TYPE_MDINTERACTION_VALUE,
            position=3,
            created_at=datetime(2026, 4, 4, 10, 1, 0),
            block_content_conf="Please tell me your current understanding of Spring Festival.",
        )
        _seed_ask_pair(
            ask_bid="ask-3",
            ask_content="I know a little bit.",
            ask_position=3,
            ask_created_at=datetime(2026, 4, 4, 10, 2, 0),
            answer_bid="answer-3",
            answer_content="Thanks for sharing.",
            answer_created_at=datetime(2026, 4, 4, 10, 2, 2),
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/asks/ask-3/detail")
    assert payload["data"]["current_record"]["source_output_content"] == (
        "Please tell me your current understanding of Spring Festival."
    )
    assert payload["data"]["current_record"]["source_output_type"] == "interaction"
    assert payload["data"]["current_record"]["source_position"] == 3


def test_admin_operation_course_ask_detail_route_reads_mdcontent_answer_from_block_content_conf(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)

    with app.app_context():
        _seed_student_lesson(app, created_at=created_at)
        db.session.add(
            make_generated_block(
                generated_block_bid="ask-mdcontent-1",
                progress_record_bid="progress-student-1-lesson-1-602",
                user_bid="student-1",
                outline_item_bid="lesson-1",
                shifu_bid=COURSE_BID,
                type=BLOCK_TYPE_MDASK_VALUE,
                role=ROLE_STUDENT,
                generated_content="Can you restate that content answer?",
                position=5,
                status=1,
                created_at=datetime(2026, 4, 4, 10, 2, 0),
                updated_at=datetime(2026, 4, 4, 10, 2, 0),
            )
        )
        _seed_teacher_output_block(
            generated_block_bid="answer-mdcontent-1",
            block_type=BLOCK_TYPE_MDCONTENT_VALUE,
            position=5,
            created_at=datetime(2026, 4, 4, 10, 2, 2),
            generated_content="",
            block_content_conf="The content answer is stored in block_content_conf.",
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/asks/ask-mdcontent-1/detail")
    assert payload["data"]["current_record"]["answer_content"] == (
        "The content answer is stored in block_content_conf."
    )
    assert payload["data"]["timeline"] == [
        {
            "role": "student",
            "content": "Can you restate that content answer?",
            "created_at": "2026-04-04T10:02:00Z",
            "is_current": True,
        },
        {
            "role": "teacher",
            "content": "The content answer is stored in block_content_conf.",
            "created_at": "2026-04-04T10:02:02Z",
            "is_current": True,
        },
    ]


def test_admin_operation_course_ask_detail_route_reads_inactive_block_source(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)

    with app.app_context():
        _seed_student_lesson(app, created_at=created_at)
        _seed_teacher_output_block(
            generated_block_bid="source-content-history",
            block_type=BLOCK_TYPE_MDCONTENT_VALUE,
            position=5,
            created_at=datetime(2026, 4, 4, 10, 1, 0),
            generated_content="Historical prompt that was later superseded.",
            status=0,
        )
        _seed_ask_pair(
            ask_bid="ask-history-1",
            ask_content="Question about a superseded prompt",
            ask_position=5,
            ask_created_at=datetime(2026, 4, 4, 10, 2, 0),
            answer_bid="answer-history-1",
            answer_content="Answer for historical prompt",
            answer_created_at=datetime(2026, 4, 4, 10, 2, 2),
            answer_type=BLOCK_TYPE_MDCONTENT_VALUE,
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/asks/ask-history-1/detail")
    assert payload["data"]["current_record"]["source_output_content"] == (
        "Historical prompt that was later superseded."
    )
    assert payload["data"]["current_record"]["source_output_type"] == "content"
    assert payload["data"]["current_record"]["source_position"] == 5


def test_admin_operation_course_ask_detail_route_reads_listen_anchor_source(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)

    with app.app_context():
        _seed_student_lesson(app, created_at=created_at)
        _seed_ask_pair(
            ask_bid="ask-listen-1",
            ask_content="Can you explain this image?",
            ask_position=4,
            ask_created_at=datetime(2026, 4, 4, 10, 2, 0),
            answer_bid="answer-listen-1",
            answer_content="This image shows the main Spring Festival decorations.",
            answer_created_at=datetime(2026, 4, 4, 10, 2, 3),
        )
        _seed_ask_anchor_element(
            answer_generated_block_bid="answer-listen-1",
            anchor_element_bid="anchor-element-1",
            anchor_element_type="img",
            anchor_content_text="Spring Festival poster image",
            created_at=datetime(2026, 4, 4, 10, 1, 30),
        )
        _seed_generated_element(
            element_bid="anchor-element-1",
            progress_record_bid="progress-foreign",
            user_bid="student-foreign",
            generated_block_bid="foreign-source-block-1",
            outline_item_bid="lesson-foreign",
            shifu_bid="course-foreign",
            created_at=datetime(2026, 4, 4, 10, 1, 45),
            role="teacher",
            element_type="img",
            content_text="Foreign image description that should stay isolated",
            payload="{}",
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/asks/ask-listen-1/detail")
    assert payload["data"]["current_record"]["source_output_content"] == (
        "Spring Festival poster image"
    )
    assert payload["data"]["current_record"]["source_output_type"] == "element"
    assert payload["data"]["current_record"]["source_position"] == 4
    assert payload["data"]["current_record"]["source_element_bid"] == "anchor-element-1"
    assert payload["data"]["current_record"]["source_element_type"] == "img"


def test_admin_operation_course_ask_detail_route_scopes_anchor_source_to_progress_record(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)

    with app.app_context():
        _seed_student_lesson(app, created_at=created_at)
        db.session.add(
            make_progress_record(
                progress_record_bid="progress-student-1-lesson-1-603",
                shifu_bid=COURSE_BID,
                outline_item_bid="lesson-1",
                user_bid="student-1",
                status=LEARN_STATUS_IN_PROGRESS,
                created_at=datetime(2026, 4, 4, 10, 5, 0),
                updated_at=datetime(2026, 4, 4, 10, 5, 0),
            )
        )
        _seed_ask_pair(
            ask_bid="ask-listen-progress-1",
            ask_content="Can you explain this image from the current attempt?",
            ask_position=4,
            ask_created_at=datetime(2026, 4, 4, 10, 2, 0),
            answer_bid="answer-listen-progress-1",
            answer_content="This image shows the current attempt source.",
            answer_created_at=datetime(2026, 4, 4, 10, 2, 3),
        )
        _seed_ask_anchor_element(
            answer_generated_block_bid="answer-listen-progress-1",
            anchor_element_bid="shared-anchor-element-1",
            anchor_element_type="img",
            anchor_content_text="Current progress image description",
            created_at=datetime(2026, 4, 4, 10, 1, 20),
        )
        _seed_generated_element(
            element_bid="shared-anchor-element-1",
            progress_record_bid="progress-student-1-lesson-1-603",
            user_bid="student-1",
            generated_block_bid="other-progress-source-block-1",
            outline_item_bid="lesson-1",
            created_at=datetime(2026, 4, 4, 10, 1, 50),
            role="teacher",
            element_type="img",
            content_text="Other progress image description that should stay isolated",
            payload="{}",
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/asks/ask-listen-progress-1/detail")
    assert payload["data"]["current_record"]["source_output_content"] == (
        "Current progress image description"
    )
    assert payload["data"]["current_record"]["source_element_bid"] == (
        "shared-anchor-element-1"
    )
    assert payload["data"]["current_record"]["source_element_type"] == "img"


def test_admin_operation_course_ask_detail_route_reads_historical_anchor_snapshot(
    app: object, test_client: object
) -> None:
    created_at = datetime(2026, 4, 1, 9, 0, 0)

    with app.app_context():
        _seed_student_lesson(app, created_at=created_at)
        _seed_ask_pair(
            ask_bid="ask-listen-history-1",
            ask_content="Please explain the picture",
            ask_position=6,
            ask_created_at=datetime(2026, 4, 4, 10, 2, 0),
            answer_bid="answer-listen-history-1",
            answer_content="This is the old answer",
            answer_created_at=datetime(2026, 4, 4, 10, 2, 3),
        )
        _seed_ask_anchor_element(
            answer_generated_block_bid="answer-listen-history-1",
            anchor_element_bid="anchor-element-history-1",
            anchor_element_type="img",
            anchor_content_text="Historical image description",
            created_at=datetime(2026, 4, 4, 10, 1, 30),
        )
        LearnGeneratedElement.query.filter(
            LearnGeneratedElement.element_bid == "anchor-element-history-1",
            LearnGeneratedElement.target_element_bid == "",
        ).update(
            {LearnGeneratedElement.status: 0},
            synchronize_session=False,
        )
        _seed_generated_element(
            element_bid="anchor-element-history-2",
            target_element_bid="anchor-element-history-1",
            progress_record_bid="progress-student-1-lesson-1-602",
            user_bid="student-1",
            generated_block_bid="source-block-2",
            outline_item_bid="lesson-1",
            created_at=datetime(2026, 4, 4, 10, 5, 0),
            role="teacher",
            element_type="img",
            content_text="New image description after reload",
            status=1,
        )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/asks/ask-listen-history-1/detail")
    assert payload["data"]["current_record"]["source_output_content"] == (
        "Historical image description"
    )
    assert payload["data"]["current_record"]["source_output_type"] == "element"
    assert payload["data"]["current_record"]["source_element_bid"] == (
        "anchor-element-history-1"
    )


def _seed_success_orders(
    orders: tuple[tuple[str, str, str, str | None], ...], created_at: datetime
) -> None:
    """Seed ``(name, payable_price, paid_price, payment_channel)`` success orders.

    A ``None`` channel keeps the model default.
    """
    for name, payable_price, paid_price, channel in orders:
        extra = {} if channel is None else {"payment_channel": channel}
        db.session.add(
            Order(
                order_bid=f"order-{name}",
                shifu_bid=COURSE_BID,
                user_bid=f"user-{name}",
                payable_price=Decimal(payable_price),
                paid_price=Decimal(paid_price),
                status=ORDER_STATUS_SUCCESS,
                deleted=0,
                created_at=created_at,
                updated_at=created_at,
                **extra,
            )
        )


@pytest.mark.parametrize(
    ("orders", "redemption", "expected_count", "expected_amount"),
    [
        pytest.param(
            (
                ("direct-paid", "88.00", "88.00", None),
                ("full-coupon", "66.00", "0.00", None),
                ("activation", "0.00", "0.00", None),
            ),
            "coupon",
            3,
            "154",
            id="full-coupon-redemption",
        ),
        pytest.param(
            (
                ("direct-paid", "88.00", "88.00", None),
                ("full-promo", "66.00", "0.00", None),
            ),
            "promo",
            2,
            "154",
            id="full-promo-redemption",
        ),
        pytest.param(
            (
                ("direct-paid", "88.00", "88.00", None),
                ("partial-discount", "49.00", "19.00", None),
                ("external-paid", "66.00", "0.00", None),
            ),
            None,
            3,
            "173",
            id="prefers-paid-price-then-payable-price",
        ),
        pytest.param(
            (
                ("manual-paid", "88.00", "88.00", "manual"),
                ("manual-external-redeem", "66.00", "0.00", "manual"),
                ("openapi-external-redeem", "99.00", "0.00", "open_api"),
                ("activation-zero", "0.00", "0.00", "manual"),
            ),
            None,
            4,
            "253",
            id="successful-orders-across-channels",
        ),
    ],
)
def test_admin_operation_course_detail_order_metrics(
    app: object,
    test_client: object,
    orders: tuple[tuple[str, str, str, str | None], ...],
    redemption: str | None,
    expected_count: int,
    expected_amount: str,
) -> None:
    """Order metrics count every successful order and fall back to payable price."""
    created_at = datetime(2026, 4, 1, 9, 0, 0)

    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_course(created_at=created_at)
        _seed_success_orders(orders, created_at)
        if redemption == "coupon":
            _seed_coupon_usage(
                coupon_usage_bid="coupon-usage-full-coupon",
                order_bid="order-full-coupon",
                user_bid="user-full-coupon",
            )
        elif redemption == "promo":
            _seed_promo_redemption(
                redemption_bid="promo-redemption-full",
                promo_bid="promo-full",
                order_bid="order-full-promo",
                user_bid="user-full-promo",
                discount_amount="66.00",
            )
        db.session.commit()

    payload = get_ok(test_client, f"{COURSE_URL}/detail")
    assert payload["data"]["metrics"]["order_count"] == expected_count
    assert payload["data"]["metrics"]["order_amount"] == expected_amount


_PAGE = "page=1&page_size=20"


@pytest.mark.parametrize(
    ("route", "query", "field"),
    [
        pytest.param("users", "page=abc&page_size=20", "page", id="users-page-not-int"),
        pytest.param(
            "users", "page=1&page_size=xyz", "page_size", id="users-page-size-not-int"
        ),
        pytest.param("users", "page=0&page_size=20", "page", id="users-page-zero"),
        pytest.param(
            "users", "page=1&page_size=0", "page_size", id="users-page-size-zero"
        ),
        pytest.param(
            "credit-usages", f"{_PAGE}&mode=invalid_mode", "mode", id="credit-mode"
        ),
        pytest.param(
            "credit-usages",
            f"{_PAGE}&usage_scene=invalid_scene",
            "usage_scene",
            id="credit-usage-scene",
        ),
        pytest.param(
            "credit-usages",
            f"{_PAGE}&start_time=2026-05-02&end_time=2026-05-01",
            "start_time",
            id="credit-inverted-time-range",
        ),
        pytest.param(
            "credit-usages/details",
            f"{_PAGE}&user_bid=creator-1&usage_scene=tryout"
            "&start_time=2026-05-02&end_time=2026-05-01",
            "start_time",
            id="credit-details-inverted-time-range",
        ),
        pytest.param(
            "credit-usages/details",
            f"{_PAGE}&user_bid=creator-1&usage_scene=tryout&end_time=bad",
            "end_time",
            id="credit-details-invalid-end-time",
        ),
        pytest.param(
            "credit-usages", f"{_PAGE}&view=invalid_view", "view", id="credit-view"
        ),
        pytest.param(
            "asks",
            f"{_PAGE}&start_time=2026-05-02&end_time=2026-05-01",
            "start_time",
            id="asks-inverted-time-range",
        ),
        pytest.param(
            "asks",
            f"{_PAGE}&source_status=invalid",
            "source_status",
            id="asks-source-status",
        ),
        pytest.param("ratings", f"{_PAGE}&score=999", "score", id="ratings-score"),
        pytest.param(
            "ratings", f"{_PAGE}&mode=invalid_mode", "mode", id="ratings-mode"
        ),
        pytest.param(
            "ratings",
            f"{_PAGE}&has_comment=not_bool",
            "has_comment",
            id="ratings-has-comment",
        ),
        pytest.param(
            "ratings", f"{_PAGE}&sort_by=bad_sort", "sort_by", id="ratings-sort-by"
        ),
        pytest.param(
            "ratings",
            f"{_PAGE}&start_time=2026-05-02&end_time=2026-05-01",
            "start_time",
            id="ratings-inverted-time-range",
        ),
    ],
)
def test_admin_operation_course_list_routes_reject_invalid_params(
    app: object, test_client: object, route: str, query: str, field: str
) -> None:
    with app.app_context():
        _seed_user(app, user_bid="creator-1", phone="13800001234")
        _seed_course(created_at=datetime(2026, 4, 1, 9, 0, 0))
        db.session.commit()

    payload = get_json(test_client, f"{COURSE_URL}/{route}?{query}")
    assert payload["code"] == ERROR_CODE["server.common.paramsError"]
    assert payload["message"] == f"Params Error {field}"
