"""Verify operator user search, filters, and resolved account metadata."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
from flaskr.dao import db
from flaskr.service.billing import (
    referral_reward_grants as referral_reward_grants_module,
)
from flaskr.service.billing.api import grant_manual_plan_to_user
from flaskr.service.billing.bucket_categories import resolve_credit_bucket_priority
from flaskr.service.billing.consts import (
    BILLING_CHECKOUT_TYPE_SUBSCRIPTION_PREORDER,
    BILLING_METADATA_CHECKOUT_TYPE_KEY,
    BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY,
    BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_ORDER_TYPE_SUBSCRIPTION_START,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
    BILLING_PRODUCT_STATUS_INACTIVE,
    BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    BILLING_SUBSCRIPTION_STATUS_PAST_DUE,
    CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
    CREDIT_BUCKET_CATEGORY_TOPUP,
    CREDIT_BUCKET_STATUS_ACTIVE,
    CREDIT_LEDGER_ENTRY_TYPE_ADJUSTMENT,
    CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
    CREDIT_LEDGER_ENTRY_TYPE_EXPIRE,
    CREDIT_LEDGER_ENTRY_TYPE_GRANT,
    CREDIT_LEDGER_ENTRY_TYPE_REFUND,
    CREDIT_SOURCE_TYPE_MANUAL,
    CREDIT_SOURCE_TYPE_SUBSCRIPTION,
    CREDIT_SOURCE_TYPE_TOPUP,
    CREDIT_SOURCE_TYPE_USAGE,
)
from flaskr.service.billing.models import (
    BillingOrder,
    BillingProduct,
    BillingRenewalEvent,
    BillingSubscription,
    CreditLedgerEntry,
    CreditWallet,
    CreditWalletBucket,
)
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.service.learn.models import (
    LearnGeneratedBlock,
    LearnGeneratedElement,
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
from flaskr.service.order.consts import (
    LEARN_STATUS_COMPLETED,
    LEARN_STATUS_IN_PROGRESS,
    ORDER_STATUS_SUCCESS,
)
from flaskr.service.order.models import Order
from flaskr.service.shifu import admin_user_courses as user_courses_module
from flaskr.service.shifu import admin_user_credits as user_credit_queries_module
from flaskr.service.shifu import admin_user_profiles as user_profiles_module
from flaskr.service.shifu.admin_dtos_users import (
    AdminOperationUserCreditDeductionRequestDTO,
    AdminOperationUserCreditGrantRequestDTO,
    AdminOperationUserListDTO,
    AdminOperationUserOverviewDTO,
    AdminOperationUserPackageGrantRequestDTO,
    AdminOperationUserSummaryDTO,
)
from flaskr.service.shifu.admin_operations import user_credits as user_credits_module
from flaskr.service.shifu.admin_operations.user_credits import (
    deduct_operator_user_credits,
    get_operator_user_credit_usage_detail,
    get_operator_user_credits,
    get_operator_user_grant_bootstrap,
    grant_operator_user_credits,
    grant_operator_user_package,
)
from flaskr.service.shifu.admin_operations.users import (
    get_operator_user_detail,
    get_operator_user_overview,
    list_operator_users,
)
from flaskr.service.shifu.models import (
    AiCourseAuth,
    DraftShifu,
    PublishedOutlineItem,
    PublishedShifu,
)
from flaskr.service.user.consts import (
    CREDENTIAL_STATE_UNVERIFIED,
    CREDENTIAL_STATE_VERIFIED,
    USER_STATE_PAID,
    USER_STATE_REGISTERED,
    USER_STATE_TRAIL,
    USER_STATE_UNREGISTERED,
)
from flaskr.service.user.models import (
    AuthCredential,
    UserToken,
)
from flaskr.service.user.models import (
    UserInfo as UserEntity,
)
from flaskr.service.user.repository import create_user_entity, upsert_credential
from flaskr.util.datetime import now_utc, to_naive_utc, to_utc_iso

from tests.common.fixtures.billing_products import build_bill_products
from tests.common.fixtures.model_factories import (
    make_billing_order,
    make_generated_block,
    make_generated_element,
    make_progress_record,
)
from tests.service.shifu.admin_operation_helpers import (
    get_json,
    get_ok,
    install_fake_bcrypt,
    mock_operator,
    post_json,
    post_ok,
)

_TABLES = (
    CreditLedgerEntry,
    BillUsageRecord,
    LearnGeneratedElement,
    LearnGeneratedBlock,
    BillingRenewalEvent,
    BillingOrder,
    BillingSubscription,
    BillingProduct,
    CreditWalletBucket,
    CreditWallet,
    LearnProgressRecord,
    AiCourseAuth,
    PublishedOutlineItem,
    UserToken,
    Order,
    PublishedShifu,
    DraftShifu,
    AuthCredential,
    UserEntity,
)

if TYPE_CHECKING:
    from collections.abc import Iterator


def _clear_tables() -> None:
    for model in _TABLES:
        db.session.query(model).delete()
    db.session.commit()
    db.session.remove()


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


def _z(value: datetime) -> str:
    """Match ``to_utc_iso`` for an operator timestamp."""
    serialized = to_utc_iso(value)
    assert serialized is not None
    return serialized


def _build_active_window(
    *,
    start_days_ago: int = 14,
    end_days_ahead: int = 30,
) -> tuple[datetime, datetime]:
    now = now_utc().replace(microsecond=0)
    return now - timedelta(days=start_days_ago), now + timedelta(days=end_days_ahead)


def _seed_user(
    app: object,
    user_bid: str,
    identify: str,
    nickname: str,
    *,
    state: int,
    language: str = "en-US",
    is_creator: bool = False,
    is_operator: bool = False,
    created_at: datetime,
    updated_at: datetime | None = None,
    login: str = "",
    providers: list[tuple[str, str]] | None = None,
    credential_created_at: datetime | None = None,
) -> None:
    """Seed a user and its verified credentials.

    ``updated_at`` defaults to one hour after ``created_at``. ``login`` is a
    shortcut for one credential of that provider whose identifier is
    ``identify``; ``providers`` lists ``(provider, identifier)`` pairs instead.
    """
    if updated_at is None:
        updated_at = created_at + timedelta(hours=1)
    if login:
        providers = [(login, identify)]
    entity = create_user_entity(
        user_bid=user_bid,
        identify=identify,
        nickname=nickname,
        language=language,
        state=state,
    )
    entity.is_creator = 1 if is_creator else 0
    entity.is_operator = 1 if is_operator else 0
    entity.created_at = created_at
    entity.updated_at = updated_at
    db.session.flush()

    for provider_name, identifier in providers or []:
        credential = upsert_credential(
            app,
            user_bid=user_bid,
            provider_name=provider_name,
            subject_id=identifier,
            subject_format=provider_name,
            identifier=identifier,
            metadata={},
            verified=True,
        )
        if credential_created_at:
            credential.created_at = credential_created_at
            credential.updated_at = credential_created_at
    db.session.commit()
    db.session.remove()


def _seed_paid_creator(
    app: object,
    user_bid: str,
    identify: str,
    nickname: str,
    *,
    created_at: datetime = datetime(2026, 4, 9, 9, 0, 0),
) -> None:
    """Seed a paid creator who signs in with the email ``identify``."""
    _seed_user(
        app,
        user_bid,
        identify,
        nickname,
        state=USER_STATE_PAID,
        is_creator=True,
        created_at=created_at,
        login="email",
    )


def _seed_course(
    *,
    model: object,
    shifu_bid: str,
    title: str,
    creator_user_bid: str,
    created_at: datetime,
    updated_at: datetime,
) -> object:
    course = model(
        shifu_bid=shifu_bid,
        title=title,
        created_user_bid=creator_user_bid,
        updated_user_bid=creator_user_bid,
    )
    course.created_at = created_at
    course.updated_at = updated_at
    db.session.add(course)
    db.session.commit()
    db.session.remove()
    return course


def _seed_success_order(
    *,
    order_bid: str,
    shifu_bid: str,
    user_bid: str,
    created_at: datetime,
    paid_price: str = "0.00",
    payable_price: str = "0.00",
) -> object:
    order = Order(
        order_bid=order_bid,
        shifu_bid=shifu_bid,
        user_bid=user_bid,
        status=ORDER_STATUS_SUCCESS,
        paid_price=Decimal(paid_price),
        payable_price=Decimal(payable_price),
    )
    order.created_at = created_at
    order.updated_at = created_at
    db.session.add(order)
    db.session.commit()
    db.session.remove()
    return order


def _seed_published_outline_item(
    *,
    shifu_bid: str,
    outline_item_bid: str,
    title: str,
    parent_bid: str,
    position: str,
    hidden: int = 0,
) -> object:
    outline_item = PublishedOutlineItem(
        shifu_bid=shifu_bid,
        outline_item_bid=outline_item_bid,
        title=title,
        parent_bid=parent_bid,
        position=position,
        hidden=hidden,
    )
    db.session.add(outline_item)
    db.session.commit()
    db.session.remove()
    return outline_item


def _seed_credit_wallet(
    *, creator_bid: str, wallet_bid: str = "", available_credits: str
) -> object:
    wallet_bid = wallet_bid or f"wallet-{creator_bid}"
    wallet = CreditWallet(
        wallet_bid=wallet_bid,
        creator_bid=creator_bid,
        available_credits=Decimal(available_credits),
    )
    db.session.add(wallet)
    db.session.commit()
    db.session.remove()
    return wallet


def _seed_billing_order(
    *, creator_bid: str, bill_order_bid: str, metadata_json: dict | None = None
) -> object:
    order = make_billing_order(
        bill_order_bid=bill_order_bid,
        creator_bid=creator_bid,
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_START,
        product_bid="product-1",
        subscription_bid="subscription-1",
        payment_provider="manual",
        channel="manual",
        status=BILLING_ORDER_STATUS_PAID,
        metadata_json=metadata_json or {},
    )
    db.session.add(order)
    db.session.commit()
    db.session.remove()
    return order


def _seed_billing_subscription(
    *,
    creator_bid: str,
    subscription_bid: str,
    current_period_start_at: datetime,
    current_period_end_at: datetime,
    product_bid: str = "product-1",
    status: int = BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    billing_provider: str = "manual",
    provider_subscription_id: str = "",
    provider_customer_id: str = "",
) -> object:
    subscription = BillingSubscription(
        subscription_bid=subscription_bid,
        creator_bid=creator_bid,
        product_bid=product_bid,
        status=status,
        billing_provider=billing_provider,
        provider_subscription_id=provider_subscription_id,
        provider_customer_id=provider_customer_id,
        current_period_start_at=current_period_start_at,
        current_period_end_at=current_period_end_at,
        cancel_at_period_end=0,
        next_product_bid="",
        metadata_json={},
    )
    db.session.add(subscription)
    db.session.commit()
    db.session.remove()
    return subscription


def _seed_credit_wallet_bucket(
    *,
    creator_bid: str,
    wallet_bid: str = "",
    bucket_bid: str,
    available_credits: str,
    bucket_category: int,
    source_type: int,
    effective_from: datetime,
    effective_to: datetime | None = None,
) -> object:
    wallet_bid = wallet_bid or f"wallet-{creator_bid}"
    bucket = CreditWalletBucket(
        wallet_bucket_bid=bucket_bid,
        wallet_bid=wallet_bid,
        creator_bid=creator_bid,
        bucket_category=bucket_category,
        source_type=source_type,
        source_bid=f"source-{bucket_bid}",
        priority=10,
        original_credits=Decimal(available_credits),
        available_credits=Decimal(available_credits),
        reserved_credits=Decimal(0),
        consumed_credits=Decimal(0),
        expired_credits=Decimal(0),
        effective_from=effective_from,
        effective_to=effective_to,
        status=CREDIT_BUCKET_STATUS_ACTIVE,
    )
    db.session.add(bucket)
    db.session.commit()
    db.session.remove()
    return bucket


def _seed_credit_ledger_entry(
    *,
    creator_bid: str,
    wallet_bid: str = "",
    wallet_bucket_bid: str,
    ledger_bid: str,
    entry_type: int,
    source_type: int,
    source_bid: str,
    amount: str,
    balance_after: str,
    created_at: datetime,
    expires_at: datetime | None = None,
    consumable_from: datetime | None = None,
    metadata_json: dict | None = None,
    idempotency_key: str = "",
) -> object:
    wallet_bid = wallet_bid or f"wallet-{creator_bid}"
    entry = CreditLedgerEntry(
        ledger_bid=ledger_bid,
        creator_bid=creator_bid,
        wallet_bid=wallet_bid,
        wallet_bucket_bid=wallet_bucket_bid,
        entry_type=entry_type,
        source_type=source_type,
        source_bid=source_bid,
        idempotency_key=idempotency_key or f"idempotency-{ledger_bid}",
        amount=Decimal(amount),
        balance_after=Decimal(balance_after),
        expires_at=expires_at,
        consumable_from=consumable_from,
        metadata_json=metadata_json or {},
    )
    entry.created_at = created_at
    entry.updated_at = created_at
    db.session.add(entry)
    db.session.commit()
    db.session.remove()
    return entry


def _seed_bill_usage_record(
    *,
    usage_bid: str,
    user_bid: str,
    shifu_bid: str,
    progress_record_bid: str,
    outline_item_bid: str,
    usage_type: int,
    usage_scene: int,
    created_at: datetime,
    extra: dict | None = None,
    generated_block_bid: str = "",
    parent_usage_bid: str = "",
    record_level: int = 0,
    total: int = 0,
    input_tokens: int = 0,
    output_tokens: int = 0,
    word_count: int = 0,
    duration_ms: int = 0,
    segment_index: int = 0,
    segment_count: int = 0,
) -> object:
    usage = BillUsageRecord(
        usage_bid=usage_bid,
        parent_usage_bid=parent_usage_bid,
        user_bid=user_bid,
        shifu_bid=shifu_bid,
        outline_item_bid=outline_item_bid,
        progress_record_bid=progress_record_bid,
        generated_block_bid=generated_block_bid,
        audio_bid="",
        request_id=f"request-{usage_bid}",
        trace_id=f"trace-{usage_bid}",
        usage_type=usage_type,
        record_level=record_level,
        usage_scene=usage_scene,
        provider="openai",
        model="gpt-4o-mini",
        input=input_tokens,
        output=output_tokens,
        total=total,
        word_count=word_count,
        duration_ms=duration_ms,
        segment_index=segment_index,
        segment_count=segment_count,
        billable=1,
        status=0,
        extra=extra or {},
    )
    usage.created_at = created_at
    usage.updated_at = created_at
    db.session.add(usage)
    db.session.commit()
    db.session.remove()
    return usage


def _seed_generated_block(
    *,
    generated_block_bid: str,
    progress_record_bid: str,
    user_bid: str,
    shifu_bid: str,
    outline_item_bid: str,
    generated_content: str,
    created_at: datetime,
) -> object:
    block = make_generated_block(
        generated_block_bid=generated_block_bid,
        progress_record_bid=progress_record_bid,
        user_bid=user_bid,
        shifu_bid=shifu_bid,
        outline_item_bid=outline_item_bid,
        generated_content=generated_content,
        status=1,
    )
    block.created_at = created_at
    block.updated_at = created_at
    db.session.add(block)
    db.session.commit()
    db.session.remove()
    return block


def _seed_generated_element(
    *,
    element_bid: str,
    generated_block_bid: str,
    progress_record_bid: str,
    user_bid: str,
    shifu_bid: str,
    outline_item_bid: str,
    content_text: str,
    audio_segments: str,
    sequence_number: int,
    created_at: datetime,
) -> object:
    element = make_generated_element(
        element_bid=element_bid,
        generated_block_bid=generated_block_bid,
        progress_record_bid=progress_record_bid,
        user_bid=user_bid,
        shifu_bid=shifu_bid,
        outline_item_bid=outline_item_bid,
        element_type="text",
        is_speakable=1,
        content_text=content_text,
        audio_segments=audio_segments,
        sequence_number=sequence_number,
    )
    element.created_at = created_at
    element.updated_at = created_at
    db.session.add(element)
    db.session.commit()
    db.session.remove()
    return element


def _seed_learn_progress(
    *,
    shifu_bid: str,
    outline_item_bid: str,
    user_bid: str,
    status: int,
    created_at: datetime,
) -> object:
    progress_record = make_progress_record(
        progress_record_bid=f"progress-{user_bid}-{outline_item_bid}-{status}",
        shifu_bid=shifu_bid,
        outline_item_bid=outline_item_bid,
        user_bid=user_bid,
        status=status,
    )
    progress_record.created_at = created_at
    progress_record.updated_at = created_at
    db.session.add(progress_record)
    db.session.commit()
    db.session.remove()
    return progress_record


def _seed_course_auth(
    *, course_id: str, user_id: str, created_at: datetime, status: int = 1
) -> object:
    course_auth = AiCourseAuth(
        course_auth_id=f"course-auth-{user_id}-{course_id}",
        course_id=course_id,
        user_id=user_id,
        auth_type="[1]",
        status=status,
    )
    course_auth.created_at = created_at
    course_auth.updated_at = created_at
    db.session.add(course_auth)
    db.session.commit()
    db.session.remove()
    return course_auth


def _seed_user_token(*, user_bid: str, token: str, created_at: datetime) -> object:
    user_token = UserToken(
        user_id=user_bid,
        token=token,
    )
    user_token.created = created_at
    user_token.updated = created_at
    db.session.add(user_token)
    db.session.commit()
    db.session.remove()
    return user_token


def _user_credits(app: object, user_bid: str, filters: dict | None = None) -> object:
    """First page (20 rows) of ``user_bid``'s credit ledger."""
    kwargs = {} if filters is None else {"filters": filters}
    return get_operator_user_credits(
        app, user_bid=user_bid, page_index=1, page_size=20, **kwargs
    )


def _grant_credits(app: object, user_bid: str, payload: object) -> object:
    return grant_operator_user_credits(
        app, user_bid=user_bid, operator_user_bid="operator-1", payload=payload
    )


def _grant_package(app: object, user_bid: str, payload: object) -> object:
    return grant_operator_user_package(
        app, user_bid=user_bid, operator_user_bid="operator-1", payload=payload
    )


@pytest.fixture
def package_grant_user(app: object) -> str:
    """Provide a paid creator and two monthly plans worth 5 and 100 credits."""
    user_bid = "package-grant-creator"
    with app.app_context():
        db.session.add_all(
            build_bill_products(
                product_bids=[
                    "bill-product-plan-monthly",
                    "bill-product-plan-monthly-pro",
                ]
            )
        )
        _seed_paid_creator(app, user_bid, "package-grant@example.com", "Grant")
    return user_bid


def _deduct_credits(app: object, user_bid: str, payload: object) -> object:
    return deduct_operator_user_credits(
        app, user_bid=user_bid, operator_user_bid="operator-1", payload=payload
    )


class _ForbiddenUserQuery:
    def filter(self, *_args: object, **_kwargs: object) -> None:
        message = "expected no user query when users=[] is provided"
        raise AssertionError(message)


def _forbid_user_queries(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail the test if the code under test queries ``UserEntity``."""
    monkeypatch.setattr(
        user_profiles_module.UserEntity,
        "query",
        _ForbiddenUserQuery(),
        raising=False,
    )


@contextmanager
def _app_timezone(app: object, tz: str) -> Iterator[None]:
    original_tz = app.config.get("TZ")
    app.config["TZ"] = tz
    try:
        yield
    finally:
        app.config["TZ"] = original_tz


def test_list_operator_users_returns_paginated_summaries_with_resolved_metadata(
    app: object,
) -> None:
    with app.app_context():
        _seed_user(
            app,
            "user-regular",
            "13800138000",
            "Regular User",
            state=USER_STATE_REGISTERED,
            language="zh-CN",
            created_at=datetime(2026, 4, 1, 9, 0, 0),
            updated_at=datetime(2026, 4, 2, 9, 0, 0),
            login="phone",
        )
        _seed_user(
            app,
            "user-operator",
            "operator@example.com",
            "Operator User",
            state=USER_STATE_PAID,
            language="en-US",
            is_creator=True,
            is_operator=True,
            created_at=datetime(2026, 4, 3, 9, 0, 0),
            updated_at=datetime(2026, 4, 4, 9, 0, 0),
            providers=[
                ("google", "operator@example.com"),
                ("email", "operator@example.com"),
            ],
        )

        result = list_operator_users(app, 1, 1, {})

    assert isinstance(result, AdminOperationUserListDTO)
    assert result.total == 2
    assert len(result.data) == 1
    item = result.data[0]
    assert isinstance(item, AdminOperationUserSummaryDTO)
    assert item.user_bid == "user-operator"
    assert item.mobile == ""
    assert item.email == "operator@example.com"
    assert item.nickname == "Operator User"
    assert item.user_status == "paid"
    assert item.user_role == "operator"
    assert item.user_roles == ["operator", "creator"]
    assert item.login_methods == ["google", "email"]
    assert item.registration_source == "google"
    assert item.language == "en-US"
    assert item.learning_courses == []
    assert item.created_courses == []
    assert item.total_paid_amount == "0"
    assert item.last_login_at is None
    assert item.last_learning_at is None
    assert item.created_at == datetime(2026, 4, 3, 9, 0, 0)
    assert item.updated_at == datetime(2026, 4, 4, 9, 0, 0)


def test_list_operator_users_filters_by_identifier_status_role_and_created_time(
    app: object,
) -> None:
    with app.app_context():
        _seed_user(
            app,
            "user-a",
            "13900001111",
            "Alice",
            state=USER_STATE_REGISTERED,
            is_creator=True,
            created_at=datetime(2026, 4, 1, 9, 0, 0),
            login="phone",
        )
        _seed_user(
            app,
            "user-b",
            "13900002222",
            "Bob",
            state=USER_STATE_TRAIL,
            created_at=datetime(2026, 4, 5, 9, 0, 0),
            login="phone",
        )
        result = list_operator_users(
            app,
            1,
            20,
            {
                "identifier": "1111",
                "user_status": "registered",
                "user_role": "creator",
                "start_time": datetime(2026, 4, 1, 0, 0, 0),
                "end_time": datetime(2026, 4, 2, 23, 59, 59),
            },
        )

    assert result.total == 1
    assert [item.user_bid for item in result.data] == ["user-a"]
    assert result.data[0].mobile == "13900001111"
    assert result.data[0].user_role == "creator"
    assert result.data[0].user_roles == ["creator"]
    assert result.data[0].user_status == "registered"
    assert result.data[0].registration_source == "phone"
    assert result.data[0].learning_courses == []
    assert result.data[0].created_courses == []


def test_list_operator_users_filters_creator_role_includes_operator_creators(
    app: object,
) -> None:
    with app.app_context():
        _seed_user(
            app,
            "operator-creator",
            "13900003333",
            "Operator Creator",
            state=USER_STATE_REGISTERED,
            is_creator=True,
            is_operator=True,
            created_at=datetime(2026, 4, 3, 9, 0, 0),
            login="phone",
        )
        _seed_user(
            app,
            "creator-only",
            "13900004444",
            "Creator Only",
            state=USER_STATE_REGISTERED,
            is_creator=True,
            created_at=datetime(2026, 4, 2, 9, 0, 0),
            login="phone",
        )

        result = list_operator_users(
            app,
            1,
            20,
            {
                "user_role": "creator",
            },
        )

    assert [item.user_bid for item in result.data] == [
        "operator-creator",
        "creator-only",
    ]
    assert result.data[0].user_roles == ["operator", "creator"]
    assert result.data[1].user_roles == ["creator"]


def test_list_operator_users_filters_by_email_identifier(app: object) -> None:
    with app.app_context():
        _seed_user(
            app,
            "user-email",
            "user@example.com",
            "Email User",
            state=USER_STATE_REGISTERED,
            created_at=datetime(2026, 4, 6, 9, 0, 0),
            login="email",
        )

        result = list_operator_users(
            app,
            1,
            20,
            {
                "identifier": "user@example.com",
            },
        )

    assert result.total == 1
    assert result.data[0].user_bid == "user-email"
    assert result.data[0].email == "user@example.com"
    assert result.data[0].user_roles == ["regular"]
    assert result.data[0].registration_source == "email"
    assert result.data[0].learning_courses == []
    assert result.data[0].created_courses == []


def test_list_operator_users_filters_by_combined_user_query(app: object) -> None:
    with app.app_context():
        _seed_user(
            app,
            "user-query-email",
            "query@example.com",
            "Email Query",
            state=USER_STATE_REGISTERED,
            created_at=datetime(2026, 4, 6, 9, 0, 0),
            login="email",
        )
        _seed_user(
            app,
            "user-query-nickname",
            "13900005555",
            "Nickname Query",
            state=USER_STATE_REGISTERED,
            created_at=datetime(2026, 4, 7, 9, 0, 0),
            login="phone",
        )

        email_result = list_operator_users(
            app,
            1,
            20,
            {
                "user_query": "query@example.com",
            },
        )
        nickname_result = list_operator_users(
            app,
            1,
            20,
            {
                "user_query": "Nickname",
            },
        )

    assert [item.user_bid for item in email_result.data] == ["user-query-email"]
    assert [item.user_bid for item in nickname_result.data] == ["user-query-nickname"]


def test_list_operator_users_returns_overview_summary_and_applies_quick_filters(
    app: object, monkeypatch: object
) -> None:
    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz: object = None) -> datetime:
            return cls(2026, 5, 6, 12, 0, 0, tzinfo=tz)

    monkeypatch.setattr(user_profiles_module, "datetime", FixedDateTime)
    # The recent-window helper now defaults to now_utc(); pin it to the same
    # fixed clock in the modules that read it.
    monkeypatch.setattr(user_profiles_module, "now_utc", FixedDateTime.now)
    monkeypatch.setattr(user_credit_queries_module, "now_utc", FixedDateTime.now)

    with app.app_context():
        _seed_user(
            app,
            "user-guest",
            "guest@example.com",
            "Guest User",
            state=USER_STATE_UNREGISTERED,
            created_at=datetime(2026, 5, 5, 9, 0, 0),
            login="email",
        )
        _seed_user(
            app,
            "user-creator",
            "creator@example.com",
            "Creator User",
            state=USER_STATE_REGISTERED,
            is_creator=True,
            created_at=datetime(2026, 5, 1, 9, 0, 0),
            login="email",
            credential_created_at=datetime(2026, 5, 1, 9, 0, 0),
        )
        _seed_user(
            app,
            "user-learner",
            "learner@example.com",
            "Learner User",
            state=USER_STATE_REGISTERED,
            created_at=datetime(2026, 4, 20, 9, 0, 0),
            login="email",
            credential_created_at=datetime(2026, 4, 20, 9, 0, 0),
        )
        _seed_user(
            app,
            "user-paid",
            "paid@example.com",
            "Paid User",
            state=USER_STATE_PAID,
            created_at=datetime(2026, 4, 1, 9, 0, 0),
            login="email",
            credential_created_at=datetime(2026, 5, 2, 8, 0, 0),
        )
        _seed_learn_progress(
            shifu_bid="course-learning-active",
            outline_item_bid="lesson-learning-active",
            user_bid="user-learner",
            status=LEARN_STATUS_IN_PROGRESS,
            created_at=datetime(2026, 5, 4, 8, 0, 0),
        )
        _seed_success_order(
            order_bid="order-paid-recent",
            shifu_bid="course-paid-recent",
            user_bid="user-paid",
            created_at=datetime(2026, 5, 3, 8, 0, 0),
        )

        overview = get_operator_user_overview(app)
        result = list_operator_users(app, 1, 20, {})
        learner_result = list_operator_users(app, 1, 20, {"quick_filter": "learner"})
        recent_paid_result = list_operator_users(
            app, 1, 20, {"quick_filter": "paid_last_30d"}
        )
        registered_result = list_operator_users(
            app, 1, 20, {"quick_filter": "registered"}
        )
        recent_registered_result = list_operator_users(
            app, 1, 20, {"quick_filter": "registered_last_30d"}
        )

    assert isinstance(result, AdminOperationUserListDTO)
    assert isinstance(overview, AdminOperationUserOverviewDTO)
    assert overview.total_user_count == 4
    assert overview.registered_user_count == 3
    assert overview.creator_user_count == 1
    assert overview.learner_user_count == 2
    assert overview.paid_user_count == 1
    assert overview.created_last_30d_user_count == 3
    assert overview.registered_last_30d_user_count == 3
    assert overview.learning_active_30d_user_count == 1
    assert overview.paid_last_30d_user_count == 1
    assert overview.guest_user_count == 1
    assert [item.user_bid for item in registered_result.data] == [
        "user-creator",
        "user-learner",
        "user-paid",
    ]
    assert [item.user_bid for item in recent_registered_result.data] == [
        "user-creator",
        "user-learner",
        "user-paid",
    ]
    assert [item.user_bid for item in learner_result.data] == [
        "user-learner",
        "user-paid",
    ]
    assert [item.user_bid for item in recent_paid_result.data] == ["user-paid"]


def test_list_operator_users_recent_windows_exclude_future_records_and_keep_microseconds(
    app: object, monkeypatch: object
) -> None:
    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz: object = None) -> datetime:
            return cls(2026, 5, 6, 23, 59, 59, 250000, tzinfo=tz)

    monkeypatch.setattr(user_profiles_module, "datetime", FixedDateTime)
    # Keep the now_utc()-based window helper on the same fixed clock.
    monkeypatch.setattr(user_profiles_module, "now_utc", FixedDateTime.now)
    monkeypatch.setattr(user_credit_queries_module, "now_utc", FixedDateTime.now)

    with app.app_context():
        _seed_user(
            app,
            "user-created-in-range",
            "created-in-range@example.com",
            "Created In Range",
            state=USER_STATE_REGISTERED,
            created_at=datetime(2026, 5, 6, 23, 59, 59, 125000),
            updated_at=datetime(2026, 5, 6, 23, 59, 59, 125000),
            login="email",
            credential_created_at=datetime(2026, 5, 6, 23, 59, 59, 125000),
        )
        _seed_user(
            app,
            "user-created-future",
            "created-future@example.com",
            "Created Future",
            state=USER_STATE_REGISTERED,
            created_at=datetime(2026, 5, 6, 23, 59, 59, 750000),
            updated_at=datetime(2026, 5, 6, 23, 59, 59, 750000),
            login="email",
            credential_created_at=datetime(2026, 5, 6, 23, 59, 59, 750000),
        )
        _seed_user(
            app,
            "user-learning-in-range",
            "learning-in-range@example.com",
            "Learning In Range",
            state=USER_STATE_REGISTERED,
            created_at=datetime(2026, 4, 1, 9, 0, 0),
            updated_at=datetime(2026, 4, 1, 9, 0, 0),
            login="email",
            credential_created_at=datetime(2026, 4, 1, 9, 0, 0),
        )
        _seed_user(
            app,
            "user-learning-future",
            "learning-future@example.com",
            "Learning Future",
            state=USER_STATE_REGISTERED,
            created_at=datetime(2026, 4, 1, 10, 0, 0),
            updated_at=datetime(2026, 4, 1, 10, 0, 0),
            login="email",
            credential_created_at=datetime(2026, 4, 1, 10, 0, 0),
        )
        _seed_user(
            app,
            "user-paid-in-range",
            "paid-in-range@example.com",
            "Paid In Range",
            state=USER_STATE_PAID,
            created_at=datetime(2026, 4, 1, 8, 0, 0),
            updated_at=datetime(2026, 4, 1, 8, 0, 0),
            login="email",
            credential_created_at=datetime(2026, 4, 1, 8, 0, 0),
        )
        _seed_user(
            app,
            "user-paid-future",
            "paid-future@example.com",
            "Paid Future",
            state=USER_STATE_PAID,
            created_at=datetime(2026, 4, 1, 9, 0, 0),
            updated_at=datetime(2026, 4, 1, 9, 0, 0),
            login="email",
            credential_created_at=datetime(2026, 4, 1, 9, 0, 0),
        )
        _seed_learn_progress(
            shifu_bid="course-learning-in-range",
            outline_item_bid="lesson-learning-in-range",
            user_bid="user-learning-in-range",
            status=LEARN_STATUS_IN_PROGRESS,
            created_at=datetime(2026, 5, 6, 23, 59, 59, 125000),
        )
        _seed_learn_progress(
            shifu_bid="course-learning-future",
            outline_item_bid="lesson-learning-future",
            user_bid="user-learning-future",
            status=LEARN_STATUS_IN_PROGRESS,
            created_at=datetime(2026, 5, 6, 23, 59, 59, 750000),
        )
        _seed_success_order(
            order_bid="order-paid-in-range",
            shifu_bid="course-paid-in-range",
            user_bid="user-paid-in-range",
            created_at=datetime(2026, 5, 6, 23, 59, 59, 125000),
        )
        _seed_success_order(
            order_bid="order-paid-future",
            shifu_bid="course-paid-future",
            user_bid="user-paid-future",
            created_at=datetime(2026, 5, 6, 23, 59, 59, 750000),
        )

        overview = get_operator_user_overview(app)
        created_last_30d_result = list_operator_users(
            app, 1, 20, {"quick_filter": "created_last_30d"}
        )
        learning_active_result = list_operator_users(
            app, 1, 20, {"quick_filter": "learning_active_30d"}
        )
        paid_last_30d_result = list_operator_users(
            app, 1, 20, {"quick_filter": "paid_last_30d"}
        )

    assert overview.created_last_30d_user_count == 1
    assert overview.learning_active_30d_user_count == 1
    assert overview.paid_last_30d_user_count == 1
    assert [item.user_bid for item in created_last_30d_result.data] == [
        "user-created-in-range"
    ]
    assert [item.user_bid for item in learning_active_result.data] == [
        "user-learning-in-range"
    ]
    assert [item.user_bid for item in paid_last_30d_result.data] == [
        "user-paid-in-range"
    ]


def test_list_operator_users_caps_page_size(app: object) -> None:
    with app.app_context():
        _seed_user(
            app,
            "user-page-size-a",
            "13810000001",
            "Page Size A",
            state=USER_STATE_REGISTERED,
            created_at=datetime(2026, 4, 1, 9, 0, 0),
            login="phone",
        )
        _seed_user(
            app,
            "user-page-size-b",
            "13810000002",
            "Page Size B",
            state=USER_STATE_REGISTERED,
            created_at=datetime(2026, 4, 2, 9, 0, 0),
            login="phone",
        )

        result = list_operator_users(app, 1, 999, {})

    assert isinstance(result, AdminOperationUserListDTO)
    assert result.page_size == 100
    assert result.total == 2
    assert len(result.data) == 2


def test_list_operator_users_returns_learning_and_created_courses(app: object) -> None:
    with app.app_context():
        _seed_user(
            app,
            "creator-user",
            "13800001111",
            "Creator User",
            state=USER_STATE_REGISTERED,
            is_creator=True,
            created_at=datetime(2026, 4, 8, 9, 0, 0),
            login="phone",
        )
        _seed_user(
            app,
            "learner-user",
            "13900002222",
            "Learner User",
            state=USER_STATE_PAID,
            created_at=datetime(2026, 4, 7, 9, 0, 0),
            login="phone",
        )
        _seed_course(
            model=DraftShifu,
            shifu_bid="course-created-draft",
            title="Draft Course",
            creator_user_bid="creator-user",
            created_at=datetime(2026, 4, 8, 11, 0, 0),
            updated_at=datetime(2026, 4, 8, 11, 30, 0),
        )
        _seed_course(
            model=PublishedShifu,
            shifu_bid="course-created-published",
            title="Published Course",
            creator_user_bid="creator-user",
            created_at=datetime(2026, 4, 6, 11, 0, 0),
            updated_at=datetime(2026, 4, 9, 11, 30, 0),
        )
        _seed_course(
            model=PublishedShifu,
            shifu_bid="course-learned",
            title="Learned Course",
            creator_user_bid="creator-user",
            created_at=datetime(2026, 4, 5, 11, 0, 0),
            updated_at=datetime(2026, 4, 5, 11, 30, 0),
        )
        _seed_success_order(
            order_bid="order-1",
            shifu_bid="course-learned",
            user_bid="learner-user",
            created_at=datetime(2026, 4, 10, 9, 0, 0),
        )
        _seed_success_order(
            order_bid="order-2",
            shifu_bid="course-created-published",
            user_bid="creator-user",
            created_at=datetime(2026, 4, 10, 10, 0, 0),
        )

        result = list_operator_users(app, 1, 20, {})
        creator_detail = get_operator_user_detail(app, "creator-user")
        learner_detail = get_operator_user_detail(app, "learner-user")

    assert result.total == 2
    assert [item.user_bid for item in result.data] == ["creator-user", "learner-user"]
    creator_item = result.data[0]
    learner_item = result.data[1]
    assert creator_item.user_role == "creator"
    assert learner_item.user_role == "learner"
    assert creator_item.user_roles == ["creator", "learner"]
    assert learner_item.user_roles == ["learner"]

    assert creator_item.created_course_count == 3
    assert creator_item.learning_course_count == 1
    assert learner_item.learning_course_count == 1
    assert learner_item.created_course_count == 0
    assert creator_item.created_courses == []
    assert creator_item.learning_courses == []
    assert learner_item.learning_courses == []
    assert learner_item.created_courses == []

    assert [course.course_name for course in creator_detail.created_courses] == [
        "Published Course",
        "Draft Course",
        "Learned Course",
    ]
    assert [course.course_status for course in creator_detail.created_courses] == [
        "published",
        "unpublished",
        "published",
    ]
    assert [course.course_name for course in creator_detail.learning_courses] == [
        "Published Course"
    ]
    assert [course.course_name for course in learner_detail.learning_courses] == [
        "Learned Course"
    ]


def test_user_course_count_maps_use_lightweight_course_rows(
    app: object, monkeypatch: object
) -> None:
    load_calls = []

    def fake_load_latest_shifus(model: object, **kwargs: object) -> object:
        load_calls.append(("latest", model.__name__, kwargs.get("lightweight")))
        return []

    def fake_load_latest_courses_by_shifu_bids(
        model: object,
        shifu_bids: object,
        *,
        lightweight: object = False,
    ) -> object:
        load_calls.append(("by_bids", model.__name__, tuple(shifu_bids), lightweight))
        return []

    monkeypatch.setattr(
        user_courses_module,
        "_load_latest_shifus",
        fake_load_latest_shifus,
    )
    monkeypatch.setattr(
        user_courses_module,
        "_load_latest_courses_by_shifu_bids",
        fake_load_latest_courses_by_shifu_bids,
    )

    with app.app_context():
        created_count_map, learning_count_map = (
            user_courses_module._load_operator_user_course_count_maps(
                ["user-no-activity"]
            )
        )

    assert created_count_map == {"user-no-activity": 0}
    assert learning_count_map == {"user-no-activity": 0}
    assert load_calls == [
        ("latest", "DraftShifu", True),
        ("latest", "PublishedShifu", True),
        ("by_bids", "DraftShifu", (), True),
        ("by_bids", "PublishedShifu", (), True),
    ]


def test_list_operator_users_includes_creator_credit_summaries(app: object) -> None:
    with app.app_context():
        active_start_at, active_end_at = _build_active_window()
        future_start_at = active_end_at + timedelta(days=1)
        _seed_paid_creator(
            app,
            "creator-credits-user",
            "creator-credits@example.com",
            "Creator Credits",
            created_at=datetime(2026, 4, 12, 9, 0, 0),
        )
        _seed_user(
            app,
            "regular-no-credits",
            "13810009999",
            "Regular No Credits",
            state=USER_STATE_REGISTERED,
            created_at=datetime(2026, 4, 11, 9, 0, 0),
            login="phone",
        )
        _seed_credit_wallet(
            creator_bid="creator-credits-user", available_credits="999.0000000000"
        )
        _seed_billing_subscription(
            creator_bid="creator-credits-user",
            subscription_bid="subscription-creator-credits-user",
            current_period_start_at=active_start_at,
            current_period_end_at=active_end_at,
        )
        _seed_credit_wallet_bucket(
            creator_bid="creator-credits-user",
            bucket_bid="bucket-subscription-active",
            available_credits="12.5000000000",
            bucket_category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
            source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
            effective_from=active_start_at,
            effective_to=None,
        )
        _seed_credit_wallet_bucket(
            creator_bid="creator-credits-user",
            bucket_bid="bucket-topup-active",
            available_credits="8.0000000000",
            bucket_category=CREDIT_BUCKET_CATEGORY_TOPUP,
            source_type=CREDIT_SOURCE_TYPE_TOPUP,
            effective_from=active_start_at,
            effective_to=active_end_at + timedelta(days=15),
        )
        _seed_credit_wallet_bucket(
            creator_bid="creator-credits-user",
            bucket_bid="bucket-topup-expired",
            available_credits="5.0000000000",
            bucket_category=CREDIT_BUCKET_CATEGORY_TOPUP,
            source_type=CREDIT_SOURCE_TYPE_TOPUP,
            effective_from=active_start_at,
            effective_to=active_start_at - timedelta(hours=12),
        )
        _seed_credit_wallet_bucket(
            creator_bid="creator-credits-user",
            bucket_bid="bucket-subscription-future",
            available_credits="9.0000000000",
            bucket_category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
            source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
            effective_from=future_start_at,
            effective_to=None,
        )

        result = list_operator_users(app, 1, 20, {})

    assert [item.user_bid for item in result.data] == [
        "creator-credits-user",
        "regular-no-credits",
    ]
    creator_item = result.data[0]
    regular_item = result.data[1]

    assert creator_item.available_credits == "20.50"
    assert creator_item.subscription_credits == "12.50"
    assert creator_item.topup_credits == "8"
    assert creator_item.credits_expire_at == active_end_at
    assert creator_item.has_active_subscription is True
    assert regular_item.available_credits == ""
    assert regular_item.subscription_credits == ""
    assert regular_item.topup_credits == ""
    assert regular_item.credits_expire_at is None
    assert regular_item.has_active_subscription is False


def test_list_operator_users_filters_by_learner_role(app: object) -> None:
    with app.app_context():
        _seed_user(
            app,
            "learner-filter-user",
            "13700001111",
            "Learner Filter",
            state=USER_STATE_REGISTERED,
            created_at=datetime(2026, 4, 11, 9, 0, 0),
            login="phone",
        )
        _seed_user(
            app,
            "regular-filter-user",
            "13700002222",
            "Regular Filter",
            state=USER_STATE_REGISTERED,
            created_at=datetime(2026, 4, 11, 9, 0, 0),
            login="phone",
        )
        _seed_success_order(
            order_bid="order-learner-filter",
            shifu_bid="course-learner-filter",
            user_bid="learner-filter-user",
            created_at=datetime(2026, 4, 11, 11, 0, 0),
        )

        result = list_operator_users(app, 1, 20, {"user_role": "learner"})

    assert [item.user_bid for item in result.data] == ["learner-filter-user"]
    assert result.data[0].user_role == "learner"
    assert result.data[0].user_roles == ["learner"]


def test_get_operator_user_detail_returns_full_summary(app: object) -> None:
    with app.app_context():
        _seed_paid_creator(app, "detail-user", "detail@example.com", "Detail User")
        _seed_course(
            model=PublishedShifu,
            shifu_bid="detail-course",
            title="Detail Course",
            creator_user_bid="detail-user",
            created_at=datetime(2026, 4, 9, 11, 0, 0),
            updated_at=datetime(2026, 4, 9, 11, 30, 0),
        )

        item = get_operator_user_detail(app, "detail-user")

    assert item.user_bid == "detail-user"
    assert item.email == "detail@example.com"
    assert item.user_role == "creator"
    assert item.user_roles == ["creator"]
    assert [course.course_name for course in item.created_courses] == ["Detail Course"]
    assert item.learning_courses == []
    assert item.available_credits == "0"
    assert item.subscription_credits == "0"
    assert item.topup_credits == "0"
    assert item.credits_expire_at is None
    assert item.has_active_subscription is False


def test_get_operator_user_detail_returns_registration_login_payment_and_learning_data(
    app: object,
) -> None:
    with app.app_context():
        _seed_user(
            app,
            "user-profile-rich",
            "rich@example.com",
            "Rich User",
            state=USER_STATE_PAID,
            created_at=datetime(2026, 4, 9, 9, 0, 0),
            login="email",
        )
        _seed_user_token(
            user_bid="user-profile-rich",
            token="token-1",
            created_at=datetime(2026, 4, 10, 8, 0, 0),
        )
        _seed_success_order(
            order_bid="order-rich-1",
            shifu_bid="course-rich-1",
            user_bid="user-profile-rich",
            created_at=datetime(2026, 4, 10, 9, 0, 0),
            paid_price="88.50",
            payable_price="88.50",
        )
        _seed_learn_progress(
            shifu_bid="course-rich-1",
            outline_item_bid="lesson-rich-1",
            user_bid="user-profile-rich",
            status=LEARN_STATUS_IN_PROGRESS,
            created_at=datetime(2026, 4, 11, 10, 0, 0),
        )

        item = get_operator_user_detail(app, "user-profile-rich")

    assert item.registration_source == "email"
    assert item.last_login_at == datetime(2026, 4, 10, 8, 0, 0)
    assert item.total_paid_amount == "88.50"
    assert item.last_learning_at == datetime(2026, 4, 11, 10, 0, 0)


def test_get_operator_user_credits_returns_summary_and_paginated_ledger(
    app: object,
) -> None:
    with app.app_context():
        active_start_at, active_end_at = _build_active_window()
        _seed_paid_creator(
            app, "credits-detail-user", "credits-detail@example.com", "Credits Detail"
        )
        _seed_credit_wallet(
            creator_bid="credits-detail-user", available_credits="18.0000000000"
        )
        _seed_billing_subscription(
            creator_bid="credits-detail-user",
            subscription_bid="subscription-credits-detail-user",
            current_period_start_at=active_start_at,
            current_period_end_at=active_end_at,
        )
        _seed_credit_wallet_bucket(
            creator_bid="credits-detail-user",
            bucket_bid="bucket-credits-subscription",
            available_credits="10.0000000000",
            bucket_category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
            source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
            effective_from=active_start_at,
            effective_to=active_end_at,
        )
        _seed_credit_wallet_bucket(
            creator_bid="credits-detail-user",
            bucket_bid="bucket-credits-topup",
            available_credits="8.0000000000",
            bucket_category=CREDIT_BUCKET_CATEGORY_TOPUP,
            source_type=CREDIT_SOURCE_TYPE_TOPUP,
            effective_from=active_start_at,
            effective_to=active_end_at + timedelta(days=15),
        )
        _seed_credit_ledger_entry(
            creator_bid="credits-detail-user",
            wallet_bucket_bid="bucket-credits-subscription",
            ledger_bid="ledger-consume",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
            source_type=CREDIT_SOURCE_TYPE_USAGE,
            source_bid="usage-1",
            amount="-2.5000000000",
            balance_after="18.0000000000",
            created_at=datetime(2026, 4, 16, 8, 0, 0),
            expires_at=active_end_at,
            consumable_from=active_start_at,
        )
        _seed_credit_ledger_entry(
            creator_bid="credits-detail-user",
            wallet_bucket_bid="bucket-credits-topup",
            ledger_bid="ledger-adjustment",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_ADJUSTMENT,
            source_type=CREDIT_SOURCE_TYPE_MANUAL,
            source_bid="adjustment-1",
            amount="5.0000000000",
            balance_after="20.5000000000",
            created_at=datetime(2026, 4, 18, 8, 0, 0),
            expires_at=None,
            consumable_from=datetime(2026, 4, 18, 8, 0, 0),
            metadata_json={"note": "manual top up"},
        )

        result = get_operator_user_credits(
            app,
            user_bid="credits-detail-user",
            page_index=1,
            page_size=1,
        )

    assert result.summary.available_credits == "18"
    assert result.summary.subscription_credits == "10"
    assert result.summary.topup_credits == "8"
    assert result.summary.credits_expire_at == active_end_at
    assert result.summary.has_active_subscription is True
    assert result.total == 2
    assert result.page == 1
    assert result.page_size == 1
    assert result.page_count == 2
    assert [item.ledger_bid for item in result.items] == ["ledger-adjustment"]
    assert result.items[0].entry_type == "adjustment"
    assert result.items[0].source_type == "manual"
    assert result.items[0].display_entry_type == "manual_credit"
    assert result.items[0].display_source_type == "manual"
    assert result.items[0].amount == "5"
    assert result.items[0].balance_after == "20.50"
    assert result.items[0].note == "manual top up"
    assert result.items[0].note_code == ""


def test_get_operator_user_credits_hides_reserved_grants_until_available(
    app: object,
) -> None:
    with app.app_context():
        _seed_paid_creator(
            app,
            "credits-reserved-grant-user",
            "credits-reserved-grant@example.com",
            "Reserved Grant",
        )
        _seed_credit_wallet(
            creator_bid="credits-reserved-grant-user", available_credits="5.0000000000"
        )
        _seed_credit_ledger_entry(
            creator_bid="credits-reserved-grant-user",
            wallet_bucket_bid="bucket-reserved-grant-user",
            ledger_bid="ledger-available-grant",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_GRANT,
            source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
            source_bid="order-available-grant",
            amount="5.0000000000",
            balance_after="5.0000000000",
            created_at=datetime(2026, 4, 18, 8, 0, 0),
            metadata_json={"bucket_credit_state": "available"},
        )
        _seed_credit_ledger_entry(
            creator_bid="credits-reserved-grant-user",
            wallet_bucket_bid="bucket-reserved-grant-user",
            ledger_bid="ledger-reserved-grant",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_GRANT,
            source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
            source_bid="order-reserved-grant",
            amount="1000.0000000000",
            balance_after="5.0000000000",
            created_at=datetime(2026, 4, 18, 9, 0, 0),
            metadata_json={"bucket_credit_state": " ReSeRvEd "},
        )
        _seed_credit_ledger_entry(
            creator_bid="credits-reserved-grant-user",
            wallet_bucket_bid="bucket-reserved-grant-user",
            ledger_bid="ledger-absorbed-grant",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_GRANT,
            source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
            source_bid="order-absorbed-grant",
            amount="2000.0000000000",
            balance_after="5.0000000000",
            created_at=datetime(2026, 4, 18, 10, 0, 0),
            metadata_json={"bucket_credit_state": " AbSoRbEd "},
        )

        all_result = _user_credits(app, "credits-reserved-grant-user")
        grant_result = _user_credits(
            app, "credits-reserved-grant-user", {"credit_type": "grant"}
        )

        reserved_entry = CreditLedgerEntry.query.filter_by(
            ledger_bid="ledger-reserved-grant"
        ).one()
        reserved_entry.metadata_json = {"bucket_credit_state": "available"}
        db.session.add(reserved_entry)
        db.session.commit()
        activated_result = _user_credits(
            app, "credits-reserved-grant-user", {"credit_type": "grant"}
        )

    assert [item.ledger_bid for item in all_result.items] == ["ledger-available-grant"]
    assert all_result.total == 1
    assert [item.ledger_bid for item in grant_result.items] == [
        "ledger-available-grant"
    ]
    assert grant_result.total == 1
    assert [item.ledger_bid for item in activated_result.items] == [
        "ledger-reserved-grant",
        "ledger-available-grant",
    ]
    assert activated_result.total == 2


def test_get_operator_user_credits_handles_invalid_source_type(app: object) -> None:
    with app.app_context():
        _seed_paid_creator(
            app,
            "credits-invalid-source-user",
            "credits-invalid-source@example.com",
            "Invalid Source",
        )
        _seed_credit_wallet(
            creator_bid="credits-invalid-source-user", available_credits="1.0000000000"
        )
        entry = _seed_credit_ledger_entry(
            creator_bid="credits-invalid-source-user",
            wallet_bucket_bid="bucket-invalid-source",
            ledger_bid="ledger-invalid-source",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_ADJUSTMENT,
            source_type=CREDIT_SOURCE_TYPE_MANUAL,
            source_bid="adjustment-invalid-source",
            amount="1.0000000000",
            balance_after="1.0000000000",
            created_at=datetime(2026, 4, 18, 8, 0, 0),
        )
        entry.source_type = ""
        db.session.add(entry)
        db.session.commit()

        result = _user_credits(app, "credits-invalid-source-user")

    assert result.total == 1
    assert result.items[0].display_source_type == "manual"


def test_get_operator_user_credits_uses_empty_expiry_for_long_term_balances(
    app: object,
) -> None:
    with app.app_context():
        _seed_paid_creator(
            app,
            "credits-long-term-user",
            "credits-long-term@example.com",
            "Credits Long Term",
        )
        _seed_credit_wallet(
            creator_bid="credits-long-term-user", available_credits="12.0000000000"
        )
        _seed_credit_wallet_bucket(
            creator_bid="credits-long-term-user",
            bucket_bid="bucket-credits-long-term",
            available_credits="12.0000000000",
            bucket_category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
            source_type=CREDIT_SOURCE_TYPE_MANUAL,
            effective_from=datetime(2026, 4, 1, 0, 0, 0),
            effective_to=None,
        )

        result = _user_credits(app, "credits-long-term-user")

    assert result.summary.available_credits == "12"
    assert result.summary.credits_expire_at is None
    assert result.summary.has_active_subscription is False
    assert result.items == []


def test_get_operator_user_credits_maps_usage_rows_to_operator_display_codes(
    app: object,
) -> None:
    with app.app_context():
        _seed_paid_creator(
            app, "credits-usage-user", "credits-usage@example.com", "Credits Usage"
        )
        _seed_credit_wallet(
            creator_bid="credits-usage-user", available_credits="9.0000000000"
        )
        _seed_credit_ledger_entry(
            creator_bid="credits-usage-user",
            wallet_bucket_bid="bucket-credits-usage",
            ledger_bid="ledger-preview-consume",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
            source_type=CREDIT_SOURCE_TYPE_USAGE,
            source_bid="usage-preview-1",
            amount="-1.5000000000",
            balance_after="9.0000000000",
            created_at=datetime(2026, 4, 18, 9, 0, 0),
            metadata_json={"usage_scene": BILL_USAGE_SCENE_PREVIEW},
        )

        result = _user_credits(app, "credits-usage-user")

    assert len(result.items) == 1
    assert result.items[0].display_entry_type == "preview_consume"
    assert result.items[0].display_source_type == "preview"
    assert result.items[0].note == ""
    assert result.items[0].note_code == "preview_consume"


def test_operator_credit_ledger_matches_usage_scene_in_filters_notes_and_details(
    app: object,
) -> None:
    owner = "scene-owner"
    when = datetime(2026, 4, 18, 9)
    with app.app_context():
        _seed_paid_creator(app, owner, "scene-owner@example.com", "Scene Owner")
        _seed_credit_wallet(creator_bid=owner, available_credits="9")
        for bid, scene, kind, extra in (
            (
                "gateway-call",
                BILL_USAGE_SCENE_PROD,
                BILL_USAGE_TYPE_LLM,
                {"billing_source": "model_gateway"},
            ),
            ("voice-test", BILL_USAGE_SCENE_TRYOUT, BILL_USAGE_TYPE_TTS, {}),
            ("legacy-voice", BILL_USAGE_SCENE_PREVIEW, BILL_USAGE_TYPE_TTS, {}),
            ("editor-voice", BILL_USAGE_SCENE_DEBUG, BILL_USAGE_TYPE_TTS, {}),
            (
                "editor-ask",
                BILL_USAGE_SCENE_DEBUG,
                BILL_USAGE_TYPE_LLM,
                {"generation_name": "lesson_preview_ask/user_follow_ask/Lesson"},
            ),
            (
                "old-summary",
                BILL_USAGE_SCENE_LEGACY_DEBUG,
                BILL_USAGE_TYPE_LLM,
                {"generation_name": "shifu_summary"},
            ),
            ("snapshot", BILL_USAGE_SCENE_LEGACY_DEBUG, BILL_USAGE_TYPE_LLM, None),
            ("old-string", "debug", BILL_USAGE_TYPE_LLM, None),
            ("editor-snapshot", BILL_USAGE_SCENE_DEBUG, BILL_USAGE_TYPE_LLM, None),
        ):
            if extra is not None:
                _seed_bill_usage_record(
                    usage_bid=bid,
                    user_bid="actor",
                    shifu_bid="",
                    progress_record_bid="",
                    outline_item_bid="lesson" if bid == "editor-ask" else "",
                    usage_type=kind,
                    usage_scene=scene,
                    extra=extra,
                    created_at=when,
                )
            _seed_credit_ledger_entry(
                creator_bid=owner,
                wallet_bucket_bid="scene-bucket",
                ledger_bid=f"ledger-{bid}",
                entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
                source_type=CREDIT_SOURCE_TYPE_USAGE,
                source_bid=bid,
                amount="-1",
                balance_after="9",
                created_at=when,
                metadata_json={"usage_scene": scene},
            )

        for bid, scene, mode in (
            ("gateway-call", "gateway", "other"),
            ("voice-test", "tryout", "audition"),
            ("legacy-voice", "preview", "audition"),
            ("editor-voice", "debug", "audition"),
            ("editor-ask", "debug", "ask"),
            ("old-summary", "publish", "other"),
        ):
            result = _user_credits(
                app,
                owner,
                {"credit_type": "consume", "usage_scene": scene, "usage_mode": mode},
            )
            (item,) = result.items
            assert item.usage_bid == bid
            assert item.usage_scene == item.display_source_type == scene
            assert item.usage_mode == mode
            assert item.display_entry_type == item.note_code == f"{scene}_consume"
            detail = get_operator_user_credit_usage_detail(
                app, user_bid=owner, usage_bid=bid
            )
            assert (detail.usage_scene, detail.usage_mode) == (scene, mode)

        legacy = _user_credits(
            app, owner, {"credit_type": "consume", "usage_scene": "tryout"}
        )
        assert {item.ledger_bid for item in legacy.items} == {
            "ledger-voice-test",
            "ledger-snapshot",
            "ledger-old-string",
        }
        assert all(item.usage_scene == "tryout" for item in legacy.items)
        editor = _user_credits(
            app, owner, {"credit_type": "consume", "usage_scene": "debug"}
        )
        assert {item.ledger_bid for item in editor.items} == {
            "ledger-editor-voice",
            "ledger-editor-ask",
            "ledger-editor-snapshot",
        }
        assert all(item.usage_scene == "debug" for item in editor.items)
        assert not _user_credits(
            app, owner, {"credit_type": "consume", "usage_scene": "learning"}
        ).items


def test_get_operator_user_credits_enriches_usage_rows_with_course_context(
    app: object,
) -> None:
    with app.app_context():
        _seed_paid_creator(
            app,
            "credits-context-user",
            "credits-context@example.com",
            "Credits Context",
        )
        _seed_credit_wallet(
            creator_bid="credits-context-user", available_credits="9.0000000000"
        )
        _seed_course(
            model=PublishedShifu,
            shifu_bid="course-context",
            title="Context Course",
            creator_user_bid="credits-context-user",
            created_at=datetime(2026, 4, 10, 8, 0, 0),
            updated_at=datetime(2026, 4, 10, 8, 0, 0),
        )
        _seed_published_outline_item(
            shifu_bid="course-context",
            outline_item_bid="chapter-context",
            title="Context Chapter",
            parent_bid="",
            position="1",
        )
        _seed_published_outline_item(
            shifu_bid="course-context",
            outline_item_bid="lesson-context",
            title="Context Lesson",
            parent_bid="chapter-context",
            position="1.1",
        )
        _seed_bill_usage_record(
            usage_bid="usage-context",
            user_bid="learner-context-user",
            shifu_bid="course-context",
            progress_record_bid="progress-context",
            outline_item_bid="lesson-context",
            usage_type=BILL_USAGE_TYPE_TTS,
            usage_scene=BILL_USAGE_SCENE_PREVIEW,
            created_at=datetime(2026, 4, 18, 9, 0, 0),
        )
        _seed_credit_ledger_entry(
            creator_bid="credits-context-user",
            wallet_bucket_bid="bucket-credits-context",
            ledger_bid="ledger-context-consume",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
            source_type=CREDIT_SOURCE_TYPE_USAGE,
            source_bid="usage-context",
            amount="-1.5000000000",
            balance_after="9.0000000000",
            created_at=datetime(2026, 4, 18, 9, 0, 0),
        )
        _seed_credit_ledger_entry(
            creator_bid="credits-context-user",
            wallet_bucket_bid="bucket-credits-context",
            ledger_bid="ledger-context-refund",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_REFUND,
            source_type=CREDIT_SOURCE_TYPE_USAGE,
            source_bid="usage-context",
            amount="1.5000000000",
            balance_after="10.5000000000",
            created_at=datetime(2026, 4, 18, 9, 30, 0),
        )
        _seed_credit_ledger_entry(
            creator_bid="credits-context-user",
            wallet_bucket_bid="bucket-credits-context",
            ledger_bid="ledger-context-grant",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_GRANT,
            source_type=CREDIT_SOURCE_TYPE_MANUAL,
            # A matching ID from another source must not expose usage details.
            source_bid="usage-context",
            amount="3.0000000000",
            balance_after="13.5000000000",
            created_at=datetime(2026, 4, 18, 10, 0, 0),
        )

        result = _user_credits(app, "credits-context-user")
        other = _user_credits(app, "credits-context-user", {"credit_type": "other"})

    rows_by_bid = {item.ledger_bid: item for item in result.items}
    refund_item = rows_by_bid["ledger-context-refund"]
    assert refund_item.display_entry_type == "refund_return"
    (filtered_refund,) = other.items
    assert filtered_refund.ledger_bid == refund_item.ledger_bid
    for item in (rows_by_bid["ledger-context-consume"], refund_item, filtered_refund):
        assert item.usage_bid == "usage-context"
        assert item.course_bid == "course-context"
        assert item.course_name == "Context Course"
        assert item.chapter_title == "Context Chapter"
        assert item.lesson_title == "Context Lesson"
        assert item.usage_scene == "preview"
        assert item.usage_mode == "listen"

    grant_item = rows_by_bid["ledger-context-grant"]
    assert grant_item.usage_bid == ""
    assert grant_item.course_bid == ""
    assert grant_item.course_name == ""
    assert grant_item.chapter_title == ""
    assert grant_item.lesson_title == ""
    assert grant_item.usage_scene == ""
    assert grant_item.usage_mode == ""


def test_get_operator_user_credits_loads_order_metadata_only_for_order_sources(
    app: object, monkeypatch: object
) -> None:
    captured_source_bids: list[str] = []
    original_load_billing_order_map = user_credits_module._load_billing_order_map

    def capture_order_source_bids(source_bids: object) -> object:
        captured_source_bids.extend(list(source_bids))
        return original_load_billing_order_map(source_bids)

    monkeypatch.setattr(
        user_credits_module,
        "_load_billing_order_map",
        capture_order_source_bids,
    )

    with app.app_context():
        _seed_paid_creator(
            app,
            "credits-order-source-user",
            "credits-order-source@example.com",
            "Credits Order Source",
        )
        _seed_credit_wallet(
            creator_bid="credits-order-source-user", available_credits="9.0000000000"
        )
        _seed_billing_order(
            creator_bid="credits-order-source-user",
            bill_order_bid="order-source-1",
            metadata_json={"checkout_type": "subscription"},
        )
        _seed_credit_ledger_entry(
            creator_bid="credits-order-source-user",
            wallet_bucket_bid="bucket-order-source",
            ledger_bid="ledger-order-source-grant",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_GRANT,
            source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
            source_bid="order-source-1",
            amount="3.0000000000",
            balance_after="12.0000000000",
            created_at=datetime(2026, 4, 18, 10, 0, 0),
        )
        _seed_credit_ledger_entry(
            creator_bid="credits-order-source-user",
            wallet_bucket_bid="bucket-order-source",
            ledger_bid="ledger-order-source-consume",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
            source_type=CREDIT_SOURCE_TYPE_USAGE,
            source_bid="usage-source-1",
            amount="-1.0000000000",
            balance_after="11.0000000000",
            created_at=datetime(2026, 4, 18, 11, 0, 0),
        )

        result = _user_credits(app, "credits-order-source-user")

    assert result.total == 2
    assert captured_source_bids == ["order-source-1"]


def test_get_operator_user_credits_filters_consume_grant_and_other_rows(
    app: object,
) -> None:
    with app.app_context():
        _seed_paid_creator(
            app, "credits-filter-user", "credits-filter@example.com", "Credits Filter"
        )
        _seed_credit_wallet(
            creator_bid="credits-filter-user", available_credits="20.0000000000"
        )
        _seed_course(
            model=DraftShifu,
            shifu_bid="course-ask",
            title="Ask Mastery",
            creator_user_bid="credits-filter-user",
            created_at=datetime(2026, 4, 10, 8, 0, 0),
            updated_at=datetime(2026, 4, 10, 8, 0, 0),
        )
        _seed_course(
            model=DraftShifu,
            shifu_bid="course-listen",
            title="Listen Basics",
            creator_user_bid="credits-filter-user",
            created_at=datetime(2026, 4, 10, 9, 0, 0),
            updated_at=datetime(2026, 4, 10, 9, 0, 0),
        )
        _seed_billing_order(
            creator_bid="credits-filter-user",
            bill_order_bid="order-subscription-filter",
            metadata_json={"checkout_type": "subscription"},
        )
        _seed_billing_order(
            creator_bid="credits-filter-user",
            bill_order_bid="order-trial-filter",
            metadata_json={"checkout_type": "trial_bootstrap"},
        )
        _seed_bill_usage_record(
            usage_bid="usage-ask-filter",
            user_bid="credits-filter-user",
            shifu_bid="course-ask",
            progress_record_bid="progress-ask-filter",
            outline_item_bid="lesson-ask-filter",
            usage_type=BILL_USAGE_TYPE_LLM,
            usage_scene=BILL_USAGE_SCENE_PROD,
            created_at=datetime(2026, 4, 18, 9, 0, 0),
            extra={"generation_name": "lesson_ask/filter"},
        )
        _seed_bill_usage_record(
            usage_bid="usage-listen-filter",
            user_bid="credits-filter-user",
            shifu_bid="course-listen",
            progress_record_bid="progress-listen-filter",
            outline_item_bid="lesson-listen-filter",
            usage_type=BILL_USAGE_TYPE_TTS,
            usage_scene=BILL_USAGE_SCENE_PROD,
            created_at=datetime(2026, 4, 18, 10, 0, 0),
        )
        _seed_credit_ledger_entry(
            creator_bid="credits-filter-user",
            wallet_bucket_bid="bucket-consume-filter",
            ledger_bid="ledger-consume-ask-filter",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
            source_type=CREDIT_SOURCE_TYPE_USAGE,
            source_bid="usage-ask-filter",
            amount="-1.0000000000",
            balance_after="19.0000000000",
            created_at=datetime(2026, 4, 18, 9, 0, 0),
        )
        _seed_credit_ledger_entry(
            creator_bid="credits-filter-user",
            wallet_bucket_bid="bucket-consume-filter",
            ledger_bid="ledger-consume-listen-filter",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
            source_type=CREDIT_SOURCE_TYPE_USAGE,
            source_bid="usage-listen-filter",
            amount="-2.0000000000",
            balance_after="17.0000000000",
            created_at=datetime(2026, 4, 18, 10, 0, 0),
        )
        _seed_credit_ledger_entry(
            creator_bid="credits-filter-user",
            wallet_bucket_bid="bucket-grant-filter",
            ledger_bid="ledger-grant-subscription-filter",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_GRANT,
            source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
            source_bid="order-subscription-filter",
            amount="5.0000000000",
            balance_after="22.0000000000",
            created_at=datetime(2026, 4, 18, 11, 0, 0),
        )
        _seed_credit_ledger_entry(
            creator_bid="credits-filter-user",
            wallet_bucket_bid="bucket-grant-filter",
            ledger_bid="ledger-grant-trial-filter",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_GRANT,
            source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
            source_bid="order-trial-filter",
            amount="3.0000000000",
            balance_after="25.0000000000",
            created_at=datetime(2026, 4, 18, 12, 0, 0),
        )
        _seed_credit_ledger_entry(
            creator_bid="credits-filter-user",
            wallet_bucket_bid="bucket-other-filter",
            ledger_bid="ledger-expire-filter",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_EXPIRE,
            source_type=CREDIT_SOURCE_TYPE_TOPUP,
            source_bid="expire-filter",
            amount="-4.0000000000",
            balance_after="21.0000000000",
            created_at=datetime(2026, 4, 18, 13, 0, 0),
        )
        _seed_credit_ledger_entry(
            creator_bid="credits-filter-user",
            wallet_bucket_bid="bucket-other-filter",
            ledger_bid="ledger-refund-filter",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_REFUND,
            source_type=CREDIT_SOURCE_TYPE_USAGE,
            source_bid="refund-filter",
            amount="1.0000000000",
            balance_after="22.0000000000",
            created_at=datetime(2026, 4, 18, 14, 0, 0),
        )
        _seed_credit_ledger_entry(
            creator_bid="credits-filter-user",
            wallet_bucket_bid="bucket-other-filter",
            ledger_bid="ledger-manual-debit-filter",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_ADJUSTMENT,
            source_type=CREDIT_SOURCE_TYPE_MANUAL,
            source_bid="manual-debit-filter",
            amount="-1.0000000000",
            balance_after="21.0000000000",
            created_at=datetime(2026, 4, 18, 15, 0, 0),
        )

        consume_id_result = _user_credits(
            app,
            "credits-filter-user",
            {
                "credit_type": "consume",
                "course_query": "course-ask",
                "usage_mode": "ask",
            },
        )
        consume_name_result = _user_credits(
            app,
            "credits-filter-user",
            {
                "credit_type": "consume",
                "course_query": "Ask",
                "usage_mode": "ask",
            },
        )
        grant_result = _user_credits(
            app,
            "credits-filter-user",
            {
                "credit_type": "grant",
                "grant_source": "trial_subscription",
            },
        )
        subscription_grant_result = _user_credits(
            app,
            "credits-filter-user",
            {
                "credit_type": "grant",
                "grant_source": "subscription",
            },
        )
        other_result = _user_credits(
            app, "credits-filter-user", {"credit_type": "other"}
        )

    assert [item.ledger_bid for item in consume_id_result.items] == [
        "ledger-consume-ask-filter"
    ]
    assert consume_id_result.total == 1

    assert [item.ledger_bid for item in consume_name_result.items] == [
        "ledger-consume-ask-filter"
    ]
    assert consume_name_result.total == 1

    assert [item.ledger_bid for item in grant_result.items] == [
        "ledger-grant-trial-filter"
    ]
    assert grant_result.total == 1

    assert [item.ledger_bid for item in subscription_grant_result.items] == [
        "ledger-grant-subscription-filter"
    ]
    assert subscription_grant_result.total == 1

    assert [item.ledger_bid for item in other_result.items] == [
        "ledger-manual-debit-filter",
        "ledger-refund-filter",
        "ledger-expire-filter",
    ]
    assert other_result.total == 3


def test_get_operator_user_credits_keeps_consume_rows_without_usage_when_unfiltered(
    app: object,
) -> None:
    with app.app_context():
        _seed_paid_creator(
            app,
            "credits-missing-usage-user",
            "credits-missing-usage@example.com",
            "Credits Missing Usage",
        )
        _seed_credit_wallet(
            creator_bid="credits-missing-usage-user", available_credits="8.0000000000"
        )
        _seed_credit_ledger_entry(
            creator_bid="credits-missing-usage-user",
            wallet_bucket_bid="bucket-consume-missing-usage",
            ledger_bid="ledger-consume-missing-usage",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
            source_type=CREDIT_SOURCE_TYPE_USAGE,
            source_bid="usage-missing",
            amount="-1.0000000000",
            balance_after="7.0000000000",
            created_at=datetime(2026, 4, 18, 9, 0, 0),
        )

        unfiltered_result = _user_credits(
            app, "credits-missing-usage-user", {"credit_type": "consume"}
        )
        filtered_result = _user_credits(
            app,
            "credits-missing-usage-user",
            {
                "credit_type": "consume",
                "usage_mode": "ask",
            },
        )

    assert [item.ledger_bid for item in unfiltered_result.items] == [
        "ledger-consume-missing-usage"
    ]
    assert unfiltered_result.total == 1
    assert filtered_result.total == 0


def test_get_operator_user_credits_empty_consume_filter_does_not_scan_usage_rows(
    app: object,
) -> None:
    with app.app_context():
        _seed_paid_creator(
            app,
            "credits-empty-consume-user",
            "credits-empty-consume@example.com",
            "Credits Empty Consume",
        )
        _seed_credit_wallet(
            creator_bid="credits-empty-consume-user", available_credits="8.0000000000"
        )
        _seed_bill_usage_record(
            usage_bid="usage-other-user",
            user_bid="other-user",
            shifu_bid="course-other-user",
            progress_record_bid="progress-other-user",
            outline_item_bid="lesson-other-user",
            usage_type=BILL_USAGE_TYPE_LLM,
            usage_scene=BILL_USAGE_SCENE_PROD,
            created_at=datetime(2026, 4, 18, 9, 0, 0),
            extra={"generation_name": "lesson_ask/filter"},
        )

        result = _user_credits(
            app,
            "credits-empty-consume-user",
            {
                "credit_type": "consume",
                "usage_mode": "ask",
            },
        )

    assert result.total == 0
    assert result.items == []


def test_get_operator_user_credit_usage_detail_returns_generated_content(
    app: object,
) -> None:
    with app.app_context():
        _seed_paid_creator(
            app,
            "usage-detail-owner",
            "usage-detail-owner@example.com",
            "Usage Detail Owner",
        )
        _seed_credit_wallet(
            creator_bid="usage-detail-owner", available_credits="9.0000000000"
        )
        _seed_course(
            model=PublishedShifu,
            shifu_bid="course-usage-detail",
            title="Usage Detail Course",
            creator_user_bid="usage-detail-owner",
            created_at=datetime(2026, 4, 10, 8, 0, 0),
            updated_at=datetime(2026, 4, 10, 8, 0, 0),
        )
        _seed_published_outline_item(
            shifu_bid="course-usage-detail",
            outline_item_bid="chapter-usage-detail",
            title="Usage Detail Chapter",
            parent_bid="",
            position="1",
        )
        _seed_published_outline_item(
            shifu_bid="course-usage-detail",
            outline_item_bid="lesson-usage-detail",
            title="Usage Detail Lesson",
            parent_bid="chapter-usage-detail",
            position="1.1",
        )
        _seed_generated_block(
            generated_block_bid="block-usage-detail",
            progress_record_bid="progress-usage-detail",
            user_bid="learner-usage-detail",
            shifu_bid="course-usage-detail",
            outline_item_bid="lesson-usage-detail",
            generated_content="This is the generated answer.",
            created_at=datetime(2026, 4, 18, 9, 0, 0),
        )
        _seed_bill_usage_record(
            usage_bid="usage-detail-llm",
            user_bid="learner-usage-detail",
            shifu_bid="course-usage-detail",
            progress_record_bid="progress-usage-detail",
            outline_item_bid="lesson-usage-detail",
            generated_block_bid="block-usage-detail",
            usage_type=BILL_USAGE_TYPE_LLM,
            usage_scene=BILL_USAGE_SCENE_PROD,
            input_tokens=100,
            output_tokens=20,
            total=120,
            created_at=datetime(2026, 4, 18, 9, 0, 0),
        )
        _seed_credit_ledger_entry(
            creator_bid="usage-detail-owner",
            wallet_bucket_bid="bucket-usage-detail",
            ledger_bid="ledger-usage-detail",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
            source_type=CREDIT_SOURCE_TYPE_USAGE,
            source_bid="usage-detail-llm",
            amount="-2.5000000000",
            balance_after="7.5000000000",
            created_at=datetime(2026, 4, 18, 9, 1, 0),
        )

        result = get_operator_user_credit_usage_detail(
            app,
            user_bid="usage-detail-owner",
            usage_bid="usage-detail-llm",
        )

    assert result.usage_bid == "usage-detail-llm"
    assert result.course_name == "Usage Detail Course"
    assert result.lesson_title == "Usage Detail Lesson"
    assert result.chapter_title == "Usage Detail Chapter"
    assert result.total_consumed_credits == "2.50"
    assert len(result.items) == 1
    assert result.items[0].content == "This is the generated answer."
    assert result.items[0].consumed_credits == "2.50"
    assert result.items[0].input_tokens == 100
    assert result.items[0].output_tokens == 20


def test_get_operator_user_credit_usage_detail_uses_ledger_owner_not_usage_user(
    app: object,
) -> None:
    with app.app_context():
        _seed_paid_creator(
            app,
            "usage-detail-wallet-owner",
            "usage-detail-wallet-owner@example.com",
            "Usage Detail Wallet Owner",
        )
        _seed_paid_creator(
            app,
            "usage-detail-other-owner",
            "usage-detail-other-owner@example.com",
            "Usage Detail Other Owner",
        )
        _seed_credit_wallet(
            creator_bid="usage-detail-wallet-owner", available_credits="9.0000000000"
        )
        _seed_generated_block(
            generated_block_bid="block-usage-detail-owner",
            progress_record_bid="progress-usage-detail-owner",
            user_bid="actual-learner-user",
            shifu_bid="course-usage-detail-owner",
            outline_item_bid="lesson-usage-detail-owner",
            generated_content="Owner detail content",
            created_at=datetime(2026, 4, 18, 9, 0, 0),
        )
        _seed_bill_usage_record(
            usage_bid="usage-detail-owner-check",
            user_bid="actual-learner-user",
            shifu_bid="course-usage-detail-owner",
            progress_record_bid="progress-usage-detail-owner",
            outline_item_bid="lesson-usage-detail-owner",
            generated_block_bid="block-usage-detail-owner",
            usage_type=BILL_USAGE_TYPE_LLM,
            usage_scene=BILL_USAGE_SCENE_PROD,
            total=100,
            segment_count=2,
            created_at=datetime(2026, 4, 18, 9, 0, 0),
        )
        _seed_credit_ledger_entry(
            creator_bid="usage-detail-wallet-owner",
            wallet_bucket_bid="bucket-usage-detail-owner",
            ledger_bid="ledger-usage-detail-owner",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
            source_type=CREDIT_SOURCE_TYPE_USAGE,
            source_bid="usage-detail-owner-check",
            amount="-1.0000000000",
            balance_after="8.0000000000",
            created_at=datetime(2026, 4, 18, 9, 1, 0),
        )

        result = get_operator_user_credit_usage_detail(
            app,
            user_bid="usage-detail-wallet-owner",
            usage_bid="usage-detail-owner-check",
        )
        with pytest.raises(AppError):
            get_operator_user_credit_usage_detail(
                app,
                user_bid="usage-detail-other-owner",
                usage_bid="usage-detail-owner-check",
            )

    assert result.items[0].content == "Owner detail content"


def test_get_operator_user_credit_usage_detail_returns_tts_segment_rows(
    app: object,
) -> None:
    with app.app_context():
        _seed_paid_creator(
            app,
            "usage-detail-tts-owner",
            "usage-detail-tts-owner@example.com",
            "Usage Detail TTS Owner",
        )
        _seed_credit_wallet(
            creator_bid="usage-detail-tts-owner", available_credits="9.0000000000"
        )
        _seed_generated_element(
            element_bid="element-tts-1",
            generated_block_bid="block-usage-detail-tts",
            progress_record_bid="progress-usage-detail-tts",
            user_bid="learner-usage-detail-tts",
            shifu_bid="course-usage-detail-tts",
            outline_item_bid="lesson-usage-detail-tts",
            content_text="First narration.",
            audio_segments='[{"segment_index": 0}]',
            sequence_number=1,
            created_at=datetime(2026, 4, 18, 9, 0, 0),
        )
        _seed_generated_element(
            element_bid="element-tts-2",
            generated_block_bid="block-usage-detail-tts",
            progress_record_bid="progress-usage-detail-tts",
            user_bid="learner-usage-detail-tts",
            shifu_bid="course-usage-detail-tts",
            outline_item_bid="lesson-usage-detail-tts",
            content_text="Second narration.",
            audio_segments='[{"segment_index": 1}]',
            sequence_number=2,
            created_at=datetime(2026, 4, 18, 9, 0, 1),
        )
        _seed_bill_usage_record(
            usage_bid="usage-detail-tts",
            user_bid="learner-usage-detail-tts",
            shifu_bid="course-usage-detail-tts",
            progress_record_bid="progress-usage-detail-tts",
            outline_item_bid="lesson-usage-detail-tts",
            generated_block_bid="block-usage-detail-tts",
            usage_type=BILL_USAGE_TYPE_TTS,
            usage_scene=BILL_USAGE_SCENE_PROD,
            total=100,
            created_at=datetime(2026, 4, 18, 9, 0, 0),
        )
        _seed_bill_usage_record(
            usage_bid="usage-detail-tts-segment-1",
            parent_usage_bid="usage-detail-tts",
            record_level=1,
            user_bid="learner-usage-detail-tts",
            shifu_bid="course-usage-detail-tts",
            progress_record_bid="progress-usage-detail-tts",
            outline_item_bid="lesson-usage-detail-tts",
            generated_block_bid="block-usage-detail-tts",
            usage_type=BILL_USAGE_TYPE_TTS,
            usage_scene=BILL_USAGE_SCENE_PROD,
            total=25,
            word_count=3,
            duration_ms=1000,
            segment_index=0,
            segment_count=0,
            created_at=datetime(2026, 4, 18, 9, 0, 1),
        )
        _seed_bill_usage_record(
            usage_bid="usage-detail-tts-segment-2",
            parent_usage_bid="usage-detail-tts",
            record_level=1,
            user_bid="learner-usage-detail-tts",
            shifu_bid="course-usage-detail-tts",
            progress_record_bid="progress-usage-detail-tts",
            outline_item_bid="lesson-usage-detail-tts",
            generated_block_bid="block-usage-detail-tts",
            usage_type=BILL_USAGE_TYPE_TTS,
            usage_scene=BILL_USAGE_SCENE_PROD,
            total=75,
            word_count=4,
            duration_ms=2000,
            segment_index=1,
            segment_count=0,
            created_at=datetime(2026, 4, 18, 9, 0, 2),
        )
        _seed_credit_ledger_entry(
            creator_bid="usage-detail-tts-owner",
            wallet_bucket_bid="bucket-usage-detail-tts",
            ledger_bid="ledger-usage-detail-tts",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
            source_type=CREDIT_SOURCE_TYPE_USAGE,
            source_bid="usage-detail-tts",
            amount="-4.0000000000",
            balance_after="5.0000000000",
            created_at=datetime(2026, 4, 18, 9, 1, 0),
        )

        result = get_operator_user_credit_usage_detail(
            app,
            user_bid="usage-detail-tts-owner",
            usage_bid="usage-detail-tts",
        )

    assert [item.content for item in result.items] == [
        "First narration.",
        "Second narration.",
    ]
    assert [item.consumed_credits for item in result.items] == ["1", "3"]
    assert [item.word_count for item in result.items] == [3, 4]
    assert [item.duration_ms for item in result.items] == [1000, 2000]
    assert [item.segment_count for item in result.items] == [2, 2]


def test_get_operator_user_credits_excludes_topup_from_available_without_subscription(
    app: object,
) -> None:
    with app.app_context():
        manual_grant_expires_at = now_utc().replace(microsecond=0) + timedelta(days=3)
        active_start_at = manual_grant_expires_at - timedelta(days=10)
        _seed_paid_creator(
            app,
            "credits-manual-only-user",
            "credits-manual-only@example.com",
            "Credits Manual Only",
        )
        _seed_credit_wallet(
            creator_bid="credits-manual-only-user", available_credits="11.0000000000"
        )
        _seed_credit_wallet_bucket(
            creator_bid="credits-manual-only-user",
            bucket_bid="bucket-manual-only-grant",
            available_credits="3.0000000000",
            bucket_category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
            source_type=CREDIT_SOURCE_TYPE_MANUAL,
            effective_from=active_start_at,
            effective_to=manual_grant_expires_at,
        )
        _seed_credit_wallet_bucket(
            creator_bid="credits-manual-only-user",
            bucket_bid="bucket-manual-only-topup",
            available_credits="8.0000000000",
            bucket_category=CREDIT_BUCKET_CATEGORY_TOPUP,
            source_type=CREDIT_SOURCE_TYPE_TOPUP,
            effective_from=active_start_at,
            effective_to=manual_grant_expires_at + timedelta(days=30),
        )

        result = _user_credits(app, "credits-manual-only-user")

    assert result.summary.available_credits == "3"
    assert result.summary.subscription_credits == "3"
    assert result.summary.topup_credits == "8"
    assert result.summary.credits_expire_at == manual_grant_expires_at
    assert result.summary.has_active_subscription is False


def test_get_operator_user_credits_maps_manual_grant_display_codes(app: object) -> None:
    with app.app_context():
        _seed_paid_creator(
            app,
            "credits-manual-grant-user",
            "credits-manual-grant@example.com",
            "Credits Manual Grant",
        )
        _seed_credit_wallet(
            creator_bid="credits-manual-grant-user", available_credits="5.0000000000"
        )
        _seed_credit_ledger_entry(
            creator_bid="credits-manual-grant-user",
            wallet_bucket_bid="bucket-credits-manual-grant-user",
            ledger_bid="ledger-manual-grant",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_GRANT,
            source_type=CREDIT_SOURCE_TYPE_MANUAL,
            source_bid="manual-grant-source",
            amount="5.0000000000",
            balance_after="5.0000000000",
            created_at=datetime(2026, 4, 18, 9, 30, 0),
            expires_at=datetime(2026, 4, 25, 0, 0, 0),
            consumable_from=datetime(2026, 4, 18, 9, 30, 0),
            metadata_json={
                "grant_type": "manual_grant",
                "grant_source": "reward",
            },
        )

        result = _user_credits(app, "credits-manual-grant-user")

    assert len(result.items) == 1
    assert result.items[0].display_entry_type == "manual_grant"
    assert result.items[0].display_source_type == "reward"
    assert result.items[0].note_code == "manual_grant"


def test_get_operator_user_detail_serializes_last_learning_at_using_app_timezone(
    app: object,
) -> None:
    with app.app_context(), _app_timezone(app, "Asia/Shanghai"):
        _seed_user(
            app,
            "tz-detail-user",
            "tz-detail-user@example.com",
            "TZ Detail User",
            state=USER_STATE_PAID,
            created_at=datetime(2026, 4, 20, 9, 0, 0),
            login="email",
        )
        _seed_learn_progress(
            shifu_bid="course-tz-detail",
            outline_item_bid="lesson-tz-detail",
            user_bid="tz-detail-user",
            status=LEARN_STATUS_IN_PROGRESS,
            created_at=datetime(2026, 4, 22, 11, 56, 11),
        )

        result = get_operator_user_detail(app, "tz-detail-user")

    assert result.last_learning_at == datetime(2026, 4, 22, 11, 56, 11)


def test_get_operator_user_credits_serializes_ledger_time_using_app_timezone(
    app: object,
) -> None:
    with app.app_context(), _app_timezone(app, "Asia/Shanghai"):
        _seed_user(
            app,
            "tz-credits-user",
            "tz-credits-user@example.com",
            "TZ Credits User",
            state=USER_STATE_PAID,
            created_at=datetime(2026, 4, 20, 9, 0, 0),
            login="email",
        )
        _seed_credit_wallet(creator_bid="tz-credits-user", available_credits="5")
        _seed_credit_ledger_entry(
            creator_bid="tz-credits-user",
            wallet_bucket_bid="bucket-tz-credits-user",
            ledger_bid="ledger-tz-credits-user",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_GRANT,
            source_type=CREDIT_SOURCE_TYPE_MANUAL,
            source_bid="order-tz-credits-user",
            amount="5",
            balance_after="5",
            created_at=datetime(2026, 4, 22, 16, 29, 9),
            expires_at=datetime(2026, 4, 29, 16, 29, 9),
            metadata_json={
                "grant_type": "manual_grant",
                "grant_source": "reward",
            },
        )

        result = _user_credits(app, "tz-credits-user")

    assert len(result.items) == 1
    assert result.items[0].created_at == datetime(2026, 4, 22, 16, 29, 9)
    assert result.items[0].expires_at == datetime(2026, 4, 29, 16, 29, 9)


def test_deduct_operator_user_credits_accepts_two_decimal_places_and_refreshes_summary(
    app: object,
) -> None:
    with app.app_context():
        _seed_paid_creator(
            app,
            "credits-deduction-target",
            "credits-deduction-target@example.com",
            "Credits Deduction Target",
            created_at=datetime(2026, 4, 20, 9, 0, 0),
        )
        _grant_credits(
            app,
            "credits-deduction-target",
            AdminOperationUserCreditGrantRequestDTO(
                request_id="deduction-seed-grant",
                amount="2.50",
                grant_source="compensation",
                validity_value=7,
                validity_unit="day",
            ),
        )

        result = _deduct_credits(
            app,
            "credits-deduction-target",
            AdminOperationUserCreditDeductionRequestDTO(
                request_id="deduction-request-1",
                amount="1.25",
                reason="account_correction",
                note="verified correction",
            ),
        )

    assert result.status == "deducted"
    assert result.amount == "1.25"
    assert result.reason == "account_correction"
    assert result.note == "verified correction"
    assert result.summary.available_credits == "1.25"
    assert len(result.wallet_bucket_bids) == 1
    assert len(result.ledger_bids) == 1


@pytest.mark.parametrize(
    ("amount", "precision"),
    [
        ("1.255", 2),
        ("0.001", 3),
        ("NaN", 2),
        ("Infinity", 2),
        ("10000000000", 2),
        ("0", 2),
        ("-1.25", 2),
        ("1.25", 1),
    ],
)
def test_deduct_operator_user_credits_rejects_invalid_amount(
    app: object, amount: str, precision: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.primitives.get_billing_credit_precision",
        lambda: precision,
    )
    with app.app_context():
        _seed_paid_creator(
            app,
            "credits-deduction-precision-target",
            "credits-deduction-precision-target@example.com",
            "Credits Deduction Precision Target",
            created_at=datetime(2026, 4, 20, 9, 0, 0),
        )
        _grant_credits(
            app,
            "credits-deduction-precision-target",
            AdminOperationUserCreditGrantRequestDTO(
                request_id="deduction-precision-seed-grant",
                amount="2.50",
                grant_source="compensation",
                validity_value=7,
                validity_unit="day",
            ),
        )

        with pytest.raises(AppError) as exc_info:
            _deduct_credits(
                app,
                "credits-deduction-precision-target",
                AdminOperationUserCreditDeductionRequestDTO(
                    request_id="deduction-precision-request",
                    amount=amount,
                    reason="account_correction",
                ),
            )

        assert exc_info.value.code == ERROR_CODE["server.common.paramsError"]
        wallet = CreditWallet.query.filter_by(
            creator_bid="credits-deduction-precision-target"
        ).one()
        assert wallet.available_credits == Decimal("2.50")
        assert (
            CreditLedgerEntry.query.filter_by(
                creator_bid="credits-deduction-precision-target"
            ).count()
            == 1
        )


@pytest.mark.parametrize("amount", ["1.005", "0.001", "Infinity", "10000000000"])
def test_grant_operator_user_credits_rejects_invalid_amount(
    app: object, amount: str
) -> None:
    with app.app_context():
        _seed_paid_creator(
            app,
            "credits-grant-precision-target",
            "credits-grant-precision-target@example.com",
            "Credits Grant Precision Target",
            created_at=datetime(2026, 4, 20, 9, 0, 0),
        )

        with pytest.raises(AppError) as exc_info:
            _grant_credits(
                app,
                "credits-grant-precision-target",
                AdminOperationUserCreditGrantRequestDTO(
                    request_id="grant-precision-request",
                    amount=amount,
                    grant_source="compensation",
                    validity_value=7,
                    validity_unit="day",
                ),
            )

        assert exc_info.value.code == ERROR_CODE["server.common.paramsError"]
        assert (
            CreditWalletBucket.query.filter_by(
                creator_bid="credits-grant-precision-target"
            ).count()
            == 0
        )
        assert (
            CreditLedgerEntry.query.filter_by(
                creator_bid="credits-grant-precision-target"
            ).count()
            == 0
        )


def test_grant_operator_user_credits_creates_manual_grant_bucket_and_summary(
    app: object,
) -> None:
    with app.app_context():
        _seed_paid_creator(
            app,
            "credits-grant-target",
            "credits-grant-target@example.com",
            "Credits Grant Target",
            created_at=datetime(2026, 4, 20, 9, 0, 0),
        )

        result = _grant_credits(
            app,
            "credits-grant-target",
            AdminOperationUserCreditGrantRequestDTO(
                request_id="grant-request-1",
                amount="5",
                grant_source="compensation",
                validity_value=7,
                validity_unit="day",
                display_name="模型扣费补偿",
                note="ops support",
            ),
        )

        bucket = (
            CreditWalletBucket.query.filter_by(
                creator_bid="credits-grant-target",
            )
            .order_by(CreditWalletBucket.id.desc())
            .first()
        )
        ledger = (
            CreditLedgerEntry.query.filter_by(
                creator_bid="credits-grant-target",
            )
            .order_by(CreditLedgerEntry.id.desc())
            .first()
        )

    assert result.user_bid == "credits-grant-target"
    assert result.amount == "5"
    assert result.grant_type == "manual_credit"
    assert result.grant_source == "compensation"
    assert result.validity_value == 7
    assert result.validity_unit == "day"
    assert result.expires_at is not None
    assert result.display_name == "模型扣费补偿"
    assert result.note == "ops support"
    assert result.summary.available_credits == "5"
    assert result.summary.subscription_credits == "5"
    assert result.summary.topup_credits == "0"
    assert result.summary.credits_expire_at is not None
    assert bucket is not None
    assert bucket.source_type == CREDIT_SOURCE_TYPE_MANUAL
    assert bucket.metadata_json["grant_source"] == "compensation"
    assert bucket.metadata_json["validity_value"] == 7
    assert bucket.metadata_json["validity_unit"] == "day"
    assert "validity_preset" not in bucket.metadata_json
    assert "display_name" not in bucket.metadata_json
    assert "note" not in bucket.metadata_json
    assert ledger is not None
    assert ledger.entry_type == CREDIT_LEDGER_ENTRY_TYPE_GRANT
    assert ledger.source_type == CREDIT_SOURCE_TYPE_MANUAL
    assert ledger.metadata_json["grant_type"] == "manual_grant"
    assert ledger.metadata_json["operator_user_bid"] == "operator-1"
    assert ledger.metadata_json["grant_channel"] == "operator_user_management"
    assert ledger.metadata_json["display_name"] == "模型扣费补偿"
    assert ledger.metadata_json["note"] == "ops support"


def test_grant_operator_user_referral_reward_stacks_bucket_and_expiry(
    app: object, monkeypatch: object
) -> None:
    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz: object = None) -> datetime:
            return cls(2026, 4, 21, 0, 0, 0, tzinfo=tz)

    monkeypatch.setattr(
        referral_reward_grants_module,
        "now_utc",
        lambda: datetime(2026, 4, 21, 0, 0, 0),
    )
    monkeypatch.setattr(user_profiles_module, "datetime", FixedDateTime)
    monkeypatch.setattr(
        user_profiles_module, "now_utc", lambda: datetime(2026, 4, 21, 0, 0, 0)
    )
    monkeypatch.setattr(
        user_credit_queries_module,
        "now_utc",
        lambda: datetime(2026, 4, 21, 0, 0, 0),
    )
    monkeypatch.setattr(
        user_credits_module, "now_utc", lambda: datetime(2026, 4, 21, 0, 0, 0)
    )

    with app.app_context():
        _seed_paid_creator(
            app,
            "referral-reward-target",
            "referral-reward-target@example.com",
            "Referral Reward Target",
            created_at=datetime(2026, 4, 20, 9, 0, 0),
        )

        first_result = _grant_credits(
            app,
            "referral-reward-target",
            AdminOperationUserCreditGrantRequestDTO(
                request_id="referral-reward-request-1",
                amount="1000",
                grant_type="referral_reward",
                grant_source="reward",
                note="first referral",
            ),
        )
        second_result = _grant_credits(
            app,
            "referral-reward-target",
            AdminOperationUserCreditGrantRequestDTO(
                request_id="referral-reward-request-2",
                amount="800",
                grant_type="referral_reward",
                grant_source="reward",
                note="second referral",
            ),
        )

        buckets = CreditWalletBucket.query.filter_by(
            creator_bid="referral-reward-target",
            deleted=0,
        ).all()
        ledgers = (
            CreditLedgerEntry.query.filter_by(
                creator_bid="referral-reward-target",
                deleted=0,
            )
            .order_by(CreditLedgerEntry.id.asc())
            .all()
        )
        bootstrap = get_operator_user_grant_bootstrap(
            app,
            user_bid="referral-reward-target",
        )

    assert first_result.grant_type == "referral_reward"
    assert first_result.expires_at == datetime(2026, 5, 21, 0, 0, 0)
    assert second_result.grant_type == "referral_reward"
    assert second_result.expires_at == datetime(2026, 6, 21, 0, 0, 0)
    assert second_result.wallet_bucket_bid == first_result.wallet_bucket_bid
    assert second_result.amount == "800"
    assert second_result.summary.available_credits == "1800"
    assert len(buckets) == 1
    assert buckets[0].metadata_json["grant_type"] == "referral_reward"
    assert buckets[0].metadata_json["validity_strategy"] == "stack_by_reward_scene"
    assert Decimal(str(buckets[0].available_credits)) == Decimal(1800)
    assert len(ledgers) == 2
    assert ledgers[0].expires_at == ledgers[1].expires_at == buckets[0].effective_to
    assert Decimal(ledgers[1].metadata_json["reward_credits"]) == Decimal(800)
    assert ledgers[1].metadata_json["previous_effective_to"]
    assert ledgers[1].metadata_json["new_effective_to"]
    assert bootstrap.referral_reward_summary.available_credits == "1800"
    assert bootstrap.referral_reward_summary.expires_at == second_result.expires_at
    assert bootstrap.referral_reward_summary.grant_count == 2


def test_grant_operator_user_referral_reward_extends_empty_active_bucket(
    app: object, monkeypatch: object
) -> None:
    monkeypatch.setattr(
        referral_reward_grants_module,
        "now_utc",
        lambda: datetime(2026, 4, 21, 0, 0, 0),
    )

    with app.app_context():
        _seed_paid_creator(
            app,
            "referral-reward-empty-active",
            "referral-reward-empty-active@example.com",
            "Referral Reward Empty Active",
            created_at=datetime(2026, 4, 20, 9, 0, 0),
        )
        _seed_credit_wallet(
            creator_bid="referral-reward-empty-active", available_credits="0"
        )
        db.session.add(
            CreditWalletBucket(
                wallet_bucket_bid="bucket-referral-reward-empty-active",
                wallet_bid="wallet-referral-reward-empty-active",
                creator_bid="referral-reward-empty-active",
                bucket_category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
                source_type=CREDIT_SOURCE_TYPE_MANUAL,
                source_bid="referral_reward",
                priority=resolve_credit_bucket_priority(
                    CREDIT_BUCKET_CATEGORY_SUBSCRIPTION
                ),
                original_credits=Decimal(1000),
                available_credits=Decimal(0),
                reserved_credits=Decimal(0),
                consumed_credits=Decimal(1000),
                expired_credits=Decimal(0),
                effective_from=datetime(2026, 4, 1, 0, 0, 0),
                effective_to=datetime(2026, 5, 21, 0, 0, 0),
                status=CREDIT_BUCKET_STATUS_ACTIVE,
                metadata_json={
                    "grant_type": "referral_reward",
                    "validity_strategy": "stack_by_reward_scene",
                },
            )
        )
        db.session.commit()

        result = _grant_credits(
            app,
            "referral-reward-empty-active",
            AdminOperationUserCreditGrantRequestDTO(
                request_id="referral-reward-empty-active-request",
                amount="1000",
                grant_type="referral_reward",
                grant_source="reward",
                note="extend empty active bucket",
            ),
        )

        buckets = CreditWalletBucket.query.filter_by(
            creator_bid="referral-reward-empty-active",
            deleted=0,
        ).all()

    assert result.wallet_bucket_bid == "bucket-referral-reward-empty-active"
    assert result.expires_at == datetime(2026, 6, 21, 0, 0, 0)
    assert result.note == "extend empty active bucket"
    assert len(buckets) == 1
    assert buckets[0].effective_to == datetime(2026, 6, 21, 0, 0, 0)
    assert Decimal(str(buckets[0].available_credits)) == Decimal(1000)


def test_grant_operator_user_referral_reward_is_idempotent_for_repeated_request_id(
    app: object,
) -> None:
    with app.app_context():
        _seed_paid_creator(
            app,
            "referral-reward-idempotent",
            "referral-reward-idempotent@example.com",
            "Referral Reward Idempotent",
            created_at=datetime(2026, 4, 20, 9, 0, 0),
        )

        payload = AdminOperationUserCreditGrantRequestDTO(
            request_id="referral-reward-idempotent-request",
            amount="1000",
            grant_type="referral_reward",
            grant_source="reward",
            note="retry-safe referral",
        )
        first_result = _grant_credits(app, "referral-reward-idempotent", payload)
        second_result = _grant_credits(app, "referral-reward-idempotent", payload)

        buckets = CreditWalletBucket.query.filter_by(
            creator_bid="referral-reward-idempotent",
            deleted=0,
        ).all()
        ledger_entries = CreditLedgerEntry.query.filter_by(
            creator_bid="referral-reward-idempotent",
            deleted=0,
        ).all()

    assert first_result.ledger_bid
    assert second_result.ledger_bid == first_result.ledger_bid
    assert second_result.wallet_bucket_bid == first_result.wallet_bucket_bid
    assert second_result.summary.available_credits == "1000"
    assert second_result.note == "retry-safe referral"
    assert len(buckets) == 1
    assert len(ledger_entries) == 1


@pytest.mark.parametrize("amount", ["1000.5", "10000000000"])
def test_grant_operator_user_referral_reward_rejects_invalid_amount(
    app: object, amount: str
) -> None:
    with app.app_context():
        _seed_paid_creator(
            app,
            "referral-reward-invalid-amount",
            "referral-reward-invalid-amount@example.com",
            "Referral Reward Invalid Amount",
            created_at=datetime(2026, 4, 20, 9, 0, 0),
        )

        with pytest.raises(AppError) as exc_info:
            _grant_credits(
                app,
                "referral-reward-invalid-amount",
                AdminOperationUserCreditGrantRequestDTO(
                    request_id="referral-reward-invalid-amount-request",
                    amount=amount,
                    grant_type="referral_reward",
                    grant_source="reward",
                ),
            )

        assert exc_info.value.code == ERROR_CODE["server.common.paramsError"]
        assert (
            CreditLedgerEntry.query.filter_by(
                creator_bid="referral-reward-invalid-amount"
            ).count()
            == 0
        )


def test_grant_operator_user_credits_accepts_legacy_manual_grant_type(
    app: object,
) -> None:
    with app.app_context():
        _seed_paid_creator(
            app,
            "credits-grant-legacy-manual-type",
            "credits-grant-legacy-manual-type@example.com",
            "Credits Grant Legacy Manual Type",
            created_at=datetime(2026, 4, 20, 9, 0, 0),
        )

        result = _grant_credits(
            app,
            "credits-grant-legacy-manual-type",
            AdminOperationUserCreditGrantRequestDTO(
                request_id="grant-request-legacy-manual-type",
                amount="5",
                grant_type="manual_grant",
                grant_source="reward",
                validity_value=1,
                validity_unit="day",
                note="legacy type",
            ),
        )

    assert result.grant_type == "manual_credit"
    assert result.note == "legacy type"


def test_grant_operator_user_credits_rejects_unknown_grant_type(app: object) -> None:
    with app.app_context():
        _seed_paid_creator(
            app,
            "credits-grant-unknown-type",
            "credits-grant-unknown-type@example.com",
            "Credits Grant Unknown Type",
            created_at=datetime(2026, 4, 20, 9, 0, 0),
        )

        with pytest.raises(AppError) as exc_info:
            _grant_credits(
                app,
                "credits-grant-unknown-type",
                AdminOperationUserCreditGrantRequestDTO(
                    request_id="grant-request-unknown-type",
                    amount="5",
                    grant_type="unknown_type",
                    grant_source="reward",
                    validity_value=1,
                    validity_unit="day",
                    note="invalid type",
                ),
            )
        ledger_count = CreditLedgerEntry.query.filter_by(
            creator_bid="credits-grant-unknown-type",
            deleted=0,
        ).count()

    assert exc_info.value.code == ERROR_CODE["server.common.paramsError"]
    assert "grant_type" in exc_info.value.message
    assert ledger_count == 0


def test_grant_operator_user_credits_returns_persisted_payload_for_reused_request_id(
    app: object,
) -> None:
    """A reused request id replays the first grant, even with a changed payload."""
    with app.app_context():
        _seed_paid_creator(
            app,
            "credits-grant-idempotent-persisted",
            "credits-grant-idempotent-persisted@example.com",
            "Credits Grant Idempotent Persisted",
            created_at=datetime(2026, 4, 20, 9, 0, 0),
        )

        first_payload = AdminOperationUserCreditGrantRequestDTO(
            request_id="grant-request-idempotent-persisted",
            amount="5",
            grant_source="reward",
            validity_value=1,
            validity_unit="day",
            display_name="first display",
            note="first grant",
        )
        second_payload = AdminOperationUserCreditGrantRequestDTO(
            request_id="grant-request-idempotent-persisted",
            amount="9",
            grant_source="compensation",
            validity_value=7,
            validity_unit="day",
            display_name="second display",
            note="second grant",
        )
        first_result = _grant_credits(
            app, "credits-grant-idempotent-persisted", first_payload
        )
        second_result = _grant_credits(
            app, "credits-grant-idempotent-persisted", second_payload
        )
        ledger_entries = CreditLedgerEntry.query.filter_by(
            creator_bid="credits-grant-idempotent-persisted",
            deleted=0,
        ).all()

    assert first_result.ledger_bid
    assert len(ledger_entries) == 1
    assert second_result.ledger_bid == first_result.ledger_bid
    assert second_result.wallet_bucket_bid == first_result.wallet_bucket_bid
    assert second_result.amount == "5"
    assert second_result.grant_source == "reward"
    assert second_result.validity_value == 1
    assert second_result.validity_unit == "day"
    assert second_result.expires_at == first_result.expires_at
    assert second_result.display_name == "first display"
    assert second_result.note == "first grant"


def test_grant_operator_user_credits_rejects_regular_user_targets(app: object) -> None:
    with app.app_context():
        _seed_user(
            app,
            "credits-grant-regular",
            "credits-grant-regular@example.com",
            "Credits Grant Regular",
            state=USER_STATE_PAID,
            created_at=datetime(2026, 4, 20, 9, 0, 0),
            login="email",
        )

        with pytest.raises(AppError) as exc_info:
            _grant_credits(
                app,
                "credits-grant-regular",
                AdminOperationUserCreditGrantRequestDTO(
                    request_id="grant-request-regular",
                    amount="5",
                    grant_source="reward",
                    validity_value=1,
                    validity_unit="day",
                    note="unsupported target",
                ),
            )

    assert (
        exc_info.value.code
        == ERROR_CODE["server.billing.adminPlanGrantRoleUnsupported"]
    )


def test_get_operator_user_grant_bootstrap_returns_active_plans(app: object) -> None:
    with app.app_context():
        db.session.add_all(
            build_bill_products(product_bids=["bill-product-plan-monthly"])
        )
        _seed_paid_creator(
            app,
            "package-bootstrap-target",
            "package-bootstrap-target@example.com",
            "Package Bootstrap Target",
            created_at=datetime(2026, 4, 20, 9, 0, 0),
        )
        _seed_billing_subscription(
            creator_bid="package-bootstrap-target",
            subscription_bid="subscription-package-bootstrap-target",
            product_bid="bill-product-plan-monthly",
            current_period_start_at=datetime(2026, 4, 20, 9, 0, 0),
            current_period_end_at=datetime(2099, 5, 20, 23, 59, 59),
        )

        result = get_operator_user_grant_bootstrap(
            app,
            user_bid="package-bootstrap-target",
        )

    assert len(result.plans) == 1
    assert result.plans[0].product_bid == "bill-product-plan-monthly"
    assert result.package_deferred_start_at == datetime(2099, 5, 20, 23, 59, 59)
    assert result.package_running_period_end_at == datetime(2099, 5, 20, 23, 59, 59)
    assert (
        result.current_subscription_product_display_name_i18n_key
        == "module.billing.catalog.plans.creatorMonthly.title"
    )
    assert result.notification_status == "template_pending"


def test_grant_operator_user_package_creates_manual_paid_order_and_summary(
    app: object,
) -> None:
    with app.app_context():
        # Every catalog fixture is priced in CNY; a different currency shows
        # that the order takes it from the plan and not from a default.
        products = build_bill_products(
            product_bids=["bill-product-plan-monthly"],
            overrides_by_bid={"bill-product-plan-monthly": {"currency": "USD"}},
        )
        db.session.add_all(products)
        _seed_user(
            app,
            "package-grant-target",
            "package-grant-target@example.com",
            "Package Grant Target",
            state=USER_STATE_PAID,
            is_operator=True,
            created_at=datetime(2026, 4, 20, 9, 0, 0),
            login="email",
        )

        granted_from = now_utc() - timedelta(seconds=1)
        result = _grant_package(
            app,
            "package-grant-target",
            AdminOperationUserPackageGrantRequestDTO(
                request_id="package-grant-request-1",
                product_bid="bill-product-plan-monthly",
                note="ops package",
            ),
        )
        granted_until = now_utc() + timedelta(seconds=1)

        order = (
            BillingOrder.query.filter_by(
                creator_bid="package-grant-target",
                bill_order_bid=result.bill_order_bid,
            )
            .order_by(BillingOrder.id.desc())
            .first()
        )
        subscription = (
            BillingSubscription.query.filter_by(
                creator_bid="package-grant-target",
                subscription_bid=result.subscription_bid,
            )
            .order_by(BillingSubscription.id.desc())
            .first()
        )
        ledger = (
            CreditLedgerEntry.query.filter_by(
                creator_bid="package-grant-target",
                source_bid=result.bill_order_bid,
            )
            .order_by(CreditLedgerEntry.id.desc())
            .first()
        )

    assert result.user_bid == "package-grant-target"
    assert result.product_bid == "bill-product-plan-monthly"
    assert result.effective_mode == "immediate"
    assert result.notification_status == "template_pending"
    assert result.summary.available_credits == "5"
    assert result.summary.subscription_credits == "5"
    assert result.current_period_start_at is not None
    assert result.current_period_end_at is not None
    assert order is not None
    assert order.status == BILLING_ORDER_STATUS_PAID
    assert order.payment_provider == "manual"
    assert order.currency == "USD"
    assert granted_from <= order.paid_at <= granted_until
    assert order.metadata_json["checkout_type"] == "admin_manual_plan_grant"
    assert order.metadata_json["operator_user_bid"] == "operator-1"
    assert order.metadata_json["request_id"] == "package-grant-request-1"
    assert (
        order.metadata_json["notification_extensions"]["admin_manual_plan_grant"][
            "operator_user_bid"
        ]
        == "operator-1"
    )
    assert (
        order.metadata_json["notification_extensions"]["admin_manual_plan_grant"][
            "status"
        ]
        == "template_pending"
    )
    assert subscription is not None
    assert subscription.status == BILLING_SUBSCRIPTION_STATUS_ACTIVE
    assert subscription.product_bid == "bill-product-plan-monthly"
    assert subscription.billing_anchor_at == order.paid_at
    assert subscription.metadata_json["operator_user_bid"] == "operator-1"
    assert subscription.metadata_json["request_id"] == "package-grant-request-1"
    assert ledger is not None
    assert ledger.entry_type == CREDIT_LEDGER_ENTRY_TYPE_GRANT
    assert ledger.source_type == CREDIT_SOURCE_TYPE_SUBSCRIPTION
    assert ledger.metadata_json["bill_order_bid"] == result.bill_order_bid


def test_grant_operator_user_package_rejects_a_plan_that_is_not_active(
    app: object,
) -> None:
    with app.app_context():
        products = build_bill_products(product_bids=["bill-product-plan-monthly"])
        products[0].status = BILLING_PRODUCT_STATUS_INACTIVE
        db.session.add_all(products)
        _seed_paid_creator(
            app,
            "package-grant-inactive-plan",
            "package-grant-inactive-plan@example.com",
            "Package Grant Inactive Plan",
            created_at=datetime(2026, 4, 20, 9, 0, 0),
        )

        with pytest.raises(AppError) as exc_info:
            _grant_package(
                app,
                "package-grant-inactive-plan",
                AdminOperationUserPackageGrantRequestDTO(
                    request_id="package-grant-inactive-plan-request",
                    product_bid="bill-product-plan-monthly",
                    note="retired plan",
                ),
            )
        order_count = BillingOrder.query.filter_by(
            creator_bid="package-grant-inactive-plan"
        ).count()
        subscription_count = BillingSubscription.query.filter_by(
            creator_bid="package-grant-inactive-plan"
        ).count()

    assert exc_info.value.code == ERROR_CODE["server.common.paramsError"]
    assert "product_bid" in exc_info.value.message
    assert order_count == 0
    assert subscription_count == 0


def test_grant_operator_user_package_is_idempotent_for_repeated_request_id(
    app: object,
) -> None:
    with app.app_context():
        db.session.add_all(
            build_bill_products(product_bids=["bill-product-plan-monthly"])
        )
        _seed_paid_creator(
            app,
            "package-grant-idempotent",
            "package-grant-idempotent@example.com",
            "Package Grant Idempotent",
            created_at=datetime(2026, 4, 20, 9, 0, 0),
        )

        payload = AdminOperationUserPackageGrantRequestDTO(
            request_id="package-grant-idempotent-request",
            product_bid="bill-product-plan-monthly",
            note="retry-safe package",
        )
        assert payload.effective_mode == "after_current"
        first_result = _grant_package(app, "package-grant-idempotent", payload)
        second_result = _grant_package(app, "package-grant-idempotent", payload)
        orders = BillingOrder.query.filter_by(
            creator_bid="package-grant-idempotent",
            deleted=0,
        ).all()

    assert second_result.bill_order_bid == first_result.bill_order_bid
    assert second_result.subscription_bid == first_result.subscription_bid
    assert second_result.effective_mode == first_result.effective_mode == "immediate"
    assert second_result.current_period_start_at == first_result.current_period_start_at
    assert second_result.current_period_end_at == first_result.current_period_end_at
    assert len(orders) == 1


def test_manual_plan_grant_repeat_reports_the_same_plan_and_order(
    app: object,
) -> None:
    with app.app_context():
        products = build_bill_products(product_bids=["bill-product-plan-monthly"])
        plan_code = products[0].product_code
        db.session.add_all(products)
        _seed_paid_creator(
            app,
            "package-grant-repeat",
            "package-grant-repeat@example.com",
            "Package Grant Repeat",
            created_at=datetime(2026, 4, 20, 9, 0, 0),
        )

        def grant() -> object:
            return grant_manual_plan_to_user(
                app,
                user_bid="package-grant-repeat",
                product_bid="bill-product-plan-monthly",
                operator_user_bid="operator-1",
                request_id="package-grant-repeat-request",
                effective_mode="immediate",
            )

        first_result = grant()
        second_result = grant()

    assert plan_code
    assert first_result.reused_existing_request is False
    assert first_result.product_code == plan_code
    assert second_result.reused_existing_request is True
    assert second_result.product_code == plan_code
    assert second_result.product_bid == "bill-product-plan-monthly"
    assert second_result.bill_order_bid == first_result.bill_order_bid


def test_grant_operator_user_package_upgrades_active_pingxx_subscription(
    app: object,
) -> None:
    with app.app_context():
        db.session.add_all(
            build_bill_products(
                product_bids=[
                    "bill-product-plan-monthly",
                    "bill-product-plan-yearly",
                ]
            )
        )
        _seed_paid_creator(
            app,
            "package-grant-pingxx-upgrade",
            "package-grant-pingxx-upgrade@example.com",
            "Package Grant Pingxx Upgrade",
            created_at=datetime(2026, 4, 20, 9, 0, 0),
        )
        _seed_billing_subscription(
            creator_bid="package-grant-pingxx-upgrade",
            subscription_bid="sub-package-grant-pingxx-upgrade",
            product_bid="bill-product-plan-monthly",
            billing_provider="pingxx",
            current_period_start_at=now_utc() - timedelta(days=1),
            current_period_end_at=now_utc() + timedelta(days=29),
        )

        result = _grant_package(
            app,
            "package-grant-pingxx-upgrade",
            AdminOperationUserPackageGrantRequestDTO(
                request_id="package-grant-pingxx-upgrade-request",
                product_bid="bill-product-plan-yearly",
                effective_mode="immediate",
                note="ops package upgrade",
            ),
        )

        order = (
            BillingOrder.query.filter_by(
                creator_bid="package-grant-pingxx-upgrade",
                bill_order_bid=result.bill_order_bid,
            )
            .order_by(BillingOrder.id.desc())
            .first()
        )
        subscription = (
            BillingSubscription.query.filter_by(
                creator_bid="package-grant-pingxx-upgrade",
                subscription_bid=result.subscription_bid,
            )
            .order_by(BillingSubscription.id.desc())
            .first()
        )

    assert result.product_bid == "bill-product-plan-yearly"
    assert result.effective_mode == "immediate"
    assert result.summary.available_credits == "10000"
    assert order is not None
    assert order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE
    assert order.payment_provider == "manual"
    assert subscription is not None
    assert subscription.product_bid == "bill-product-plan-yearly"
    assert subscription.billing_provider == "pingxx"


@pytest.mark.parametrize("effective_mode", ["after_current", "immediate"])
def test_grant_operator_user_package_rejects_active_stripe_subscription(
    app: object,
    effective_mode: str,
) -> None:
    with app.app_context():
        db.session.add_all(
            build_bill_products(
                product_bids=[
                    "bill-product-plan-monthly",
                    "bill-product-plan-yearly",
                ]
            )
        )
        _seed_paid_creator(
            app,
            "package-grant-stripe-conflict",
            "package-grant-stripe-conflict@example.com",
            "Package Grant Stripe Conflict",
            created_at=datetime(2026, 4, 20, 9, 0, 0),
        )
        _seed_billing_subscription(
            creator_bid="package-grant-stripe-conflict",
            subscription_bid="sub-package-grant-stripe-conflict",
            product_bid="bill-product-plan-monthly",
            billing_provider="stripe",
            provider_subscription_id="sub_provider_package_grant_stripe_conflict",
            provider_customer_id="cus_package_grant_stripe_conflict",
            current_period_start_at=now_utc() - timedelta(days=1),
            current_period_end_at=now_utc() + timedelta(days=29),
        )

        with pytest.raises(AppError) as exc_info:
            _grant_package(
                app,
                "package-grant-stripe-conflict",
                AdminOperationUserPackageGrantRequestDTO(
                    request_id="package-grant-stripe-conflict-request",
                    product_bid="bill-product-plan-yearly",
                    effective_mode=effective_mode,
                    note="ops package conflict",
                ),
            )
        assert (
            BillingOrder.query.filter_by(
                creator_bid="package-grant-stripe-conflict"
            ).count()
            == 0
        )

    assert (
        exc_info.value.code
        == ERROR_CODE["server.billing.adminPlanGrantProviderManagedConflict"]
    )


def test_list_operator_users_counts_redeem_orders_in_total_paid_amount(
    app: object,
) -> None:
    with app.app_context():
        _seed_user(
            app,
            "user-redeem",
            "redeem@example.com",
            "Redeem User",
            state=USER_STATE_PAID,
            created_at=datetime(2026, 4, 9, 9, 0, 0),
            login="email",
        )
        _seed_success_order(
            order_bid="order-redeem-1",
            shifu_bid="course-redeem-1",
            user_bid="user-redeem",
            created_at=datetime(2026, 4, 10, 9, 0, 0),
            paid_price="0.00",
            payable_price="66.00",
        )

        result = list_operator_users(app, 1, 20, {"identifier": "redeem@"})

    assert result.total == 1
    assert result.data[0].user_bid == "user-redeem"
    assert result.data[0].total_paid_amount == "66"


def test_get_operator_user_detail_counts_redeem_orders_in_total_paid_amount(
    app: object,
) -> None:
    with app.app_context():
        _seed_user(
            app,
            "user-profile-redeem",
            "profile-redeem@example.com",
            "Profile Redeem User",
            state=USER_STATE_PAID,
            created_at=datetime(2026, 4, 9, 9, 0, 0),
            login="email",
        )
        _seed_success_order(
            order_bid="order-profile-redeem-1",
            shifu_bid="course-redeem-1",
            user_bid="user-profile-redeem",
            created_at=datetime(2026, 4, 10, 9, 0, 0),
            paid_price="0.00",
            payable_price="66.00",
        )

        item = get_operator_user_detail(app, "user-profile-redeem")

    assert item.total_paid_amount == "66"


def test_get_operator_user_detail_returns_learning_progress_for_learning_courses(
    app: object,
) -> None:
    with app.app_context():
        _seed_user(
            app,
            "learner-progress-user",
            "13800003333",
            "Learner Progress",
            state=USER_STATE_PAID,
            created_at=datetime(2026, 4, 9, 9, 0, 0),
            login="phone",
        )
        _seed_course(
            model=PublishedShifu,
            shifu_bid="learning-progress-course",
            title="Learning Progress Course",
            creator_user_bid="creator-user",
            created_at=datetime(2026, 4, 9, 11, 0, 0),
            updated_at=datetime(2026, 4, 9, 11, 30, 0),
        )
        _seed_published_outline_item(
            shifu_bid="learning-progress-course",
            outline_item_bid="chapter-1",
            title="Chapter 1",
            parent_bid="",
            position="1",
        )
        _seed_published_outline_item(
            shifu_bid="learning-progress-course",
            outline_item_bid="lesson-1",
            title="Lesson 1",
            parent_bid="chapter-1",
            position="1.1",
        )
        _seed_published_outline_item(
            shifu_bid="learning-progress-course",
            outline_item_bid="lesson-2",
            title="Lesson 2",
            parent_bid="chapter-1",
            position="1.2",
        )
        _seed_success_order(
            order_bid="order-learning-progress",
            shifu_bid="learning-progress-course",
            user_bid="learner-progress-user",
            created_at=datetime(2026, 4, 10, 9, 0, 0),
        )
        _seed_learn_progress(
            shifu_bid="learning-progress-course",
            outline_item_bid="lesson-1",
            user_bid="learner-progress-user",
            status=LEARN_STATUS_COMPLETED,
            created_at=datetime(2026, 4, 10, 9, 30, 0),
        )
        _seed_learn_progress(
            shifu_bid="learning-progress-course",
            outline_item_bid="lesson-2",
            user_bid="learner-progress-user",
            status=LEARN_STATUS_IN_PROGRESS,
            created_at=datetime(2026, 4, 10, 10, 0, 0),
        )

        item = get_operator_user_detail(app, "learner-progress-user")

    assert len(item.learning_courses) == 1
    assert item.learning_courses[0].course_name == "Learning Progress Course"
    assert item.learning_courses[0].completed_lesson_count == 1
    assert item.learning_courses[0].total_lesson_count == 2


def test_get_operator_user_detail_uses_latest_progress_state_for_completion(
    app: object,
) -> None:
    with app.app_context():
        _seed_user(
            app,
            "learner-latest-status-user",
            "13800004444",
            "Learner Latest Status",
            state=USER_STATE_PAID,
            created_at=datetime(2026, 4, 9, 9, 0, 0),
            login="phone",
        )
        _seed_course(
            model=PublishedShifu,
            shifu_bid="latest-status-course",
            title="Latest Status Course",
            creator_user_bid="creator-user",
            created_at=datetime(2026, 4, 9, 11, 0, 0),
            updated_at=datetime(2026, 4, 9, 11, 30, 0),
        )
        _seed_published_outline_item(
            shifu_bid="latest-status-course",
            outline_item_bid="latest-status-chapter",
            title="Chapter",
            parent_bid="",
            position="1",
        )
        _seed_published_outline_item(
            shifu_bid="latest-status-course",
            outline_item_bid="latest-status-lesson",
            title="Lesson",
            parent_bid="latest-status-chapter",
            position="1.1",
        )
        _seed_success_order(
            order_bid="order-latest-status",
            shifu_bid="latest-status-course",
            user_bid="learner-latest-status-user",
            created_at=datetime(2026, 4, 10, 9, 0, 0),
        )
        _seed_learn_progress(
            shifu_bid="latest-status-course",
            outline_item_bid="latest-status-lesson",
            user_bid="learner-latest-status-user",
            status=LEARN_STATUS_COMPLETED,
            created_at=datetime(2026, 4, 10, 9, 30, 0),
        )
        _seed_learn_progress(
            shifu_bid="latest-status-course",
            outline_item_bid="latest-status-lesson",
            user_bid="learner-latest-status-user",
            status=0,
            created_at=datetime(2026, 4, 10, 10, 0, 0),
        )

        item = get_operator_user_detail(app, "learner-latest-status-user")

    assert item.learning_courses[0].completed_lesson_count == 0
    assert item.learning_courses[0].total_lesson_count == 1


def test_get_operator_user_detail_uses_latest_outline_snapshot_for_total_lessons(
    app: object,
) -> None:
    with app.app_context():
        _seed_user(
            app,
            "learner-latest-outline-user",
            "13800005555",
            "Learner Latest Outline",
            state=USER_STATE_PAID,
            created_at=datetime(2026, 4, 9, 9, 0, 0),
            login="phone",
        )
        _seed_course(
            model=PublishedShifu,
            shifu_bid="latest-outline-course",
            title="Latest Outline Course",
            creator_user_bid="creator-user",
            created_at=datetime(2026, 4, 9, 11, 0, 0),
            updated_at=datetime(2026, 4, 9, 11, 30, 0),
        )
        _seed_published_outline_item(
            shifu_bid="latest-outline-course",
            outline_item_bid="latest-outline-chapter",
            title="Chapter",
            parent_bid="",
            position="1",
        )
        _seed_published_outline_item(
            shifu_bid="latest-outline-course",
            outline_item_bid="latest-outline-lesson",
            title="Lesson",
            parent_bid="latest-outline-chapter",
            position="1.1",
            hidden=0,
        )
        _seed_published_outline_item(
            shifu_bid="latest-outline-course",
            outline_item_bid="latest-outline-lesson",
            title="Lesson",
            parent_bid="latest-outline-chapter",
            position="1.1",
            hidden=1,
        )
        _seed_published_outline_item(
            shifu_bid="latest-outline-course",
            outline_item_bid="latest-outline-lesson-2",
            title="Lesson 2",
            parent_bid="latest-outline-chapter",
            position="1.2",
            hidden=0,
        )
        _seed_success_order(
            order_bid="order-latest-outline",
            shifu_bid="latest-outline-course",
            user_bid="learner-latest-outline-user",
            created_at=datetime(2026, 4, 10, 9, 0, 0),
        )

        item = get_operator_user_detail(app, "learner-latest-outline-user")

    assert item.learning_courses[0].total_lesson_count == 1


def test_list_operator_users_includes_shared_course_learners_in_learning_courses(
    app: object,
) -> None:
    with app.app_context():
        _seed_user(
            app,
            "shared-learner-user",
            "shared@example.com",
            "Shared Learner",
            state=USER_STATE_REGISTERED,
            created_at=datetime(2026, 4, 12, 9, 0, 0),
            login="email",
        )
        _seed_user(
            app,
            "shared-creator-user",
            "creator@example.com",
            "Shared Creator",
            state=USER_STATE_REGISTERED,
            is_creator=True,
            created_at=datetime(2026, 4, 11, 9, 0, 0),
            login="email",
        )
        _seed_course(
            model=PublishedShifu,
            shifu_bid="shared-course",
            title="Shared Course",
            creator_user_bid="shared-creator-user",
            created_at=datetime(2026, 4, 11, 11, 0, 0),
            updated_at=datetime(2026, 4, 11, 11, 30, 0),
        )
        _seed_course_auth(
            course_id="shared-course",
            user_id="shared-learner-user",
            created_at=datetime(2026, 4, 12, 11, 0, 0),
        )

        result = list_operator_users(app, 1, 20, {"user_role": "learner"})
        detail = get_operator_user_detail(app, "shared-learner-user")

    assert [item.user_bid for item in result.data] == ["shared-learner-user"]
    assert result.data[0].user_role == "learner"
    assert result.data[0].learning_course_count == 1
    assert result.data[0].learning_courses == []
    assert [course.course_name for course in detail.learning_courses] == [
        "Shared Course"
    ]


def test_admin_operation_users_overview_route_returns_payload(
    app: object, test_client: object
) -> None:
    with app.app_context():
        _seed_user(
            app,
            "user-overview-route-1",
            "overview-route-1@example.com",
            "Overview Route User 1",
            state=USER_STATE_REGISTERED,
            created_at=datetime(2026, 5, 1, 8, 0, 0),
            updated_at=datetime(2026, 5, 1, 8, 0, 0),
            login="email",
            credential_created_at=datetime(2026, 5, 1, 8, 0, 0),
        )
        _seed_user(
            app,
            "user-overview-route-2",
            "13812340001",
            "Overview Route User 2",
            state=USER_STATE_UNREGISTERED,
            created_at=datetime(2026, 5, 2, 8, 0, 0),
            updated_at=datetime(2026, 5, 2, 8, 0, 0),
        )

    payload = get_ok(test_client, "/api/shifu/admin/operations/users/overview")
    assert payload["data"]["total_user_count"] == 2
    assert payload["data"]["registered_user_count"] == 1
    assert payload["data"]["guest_user_count"] == 1


def test_admin_operation_users_route_returns_filtered_payload(
    app: object, test_client: object
) -> None:
    with app.app_context():
        _seed_user(
            app,
            "user-route-1",
            "13812345678",
            "Route Target",
            state=USER_STATE_UNREGISTERED,
            created_at=datetime(2026, 4, 6, 8, 0, 0),
            updated_at=datetime(2026, 4, 6, 12, 0, 0),
            login="phone",
        )
        _seed_user(
            app,
            "user-route-2",
            "paid@example.com",
            "Other User",
            state=USER_STATE_PAID,
            is_operator=True,
            created_at=datetime(2026, 4, 7, 8, 0, 0),
            updated_at=datetime(2026, 4, 7, 12, 0, 0),
            login="email",
        )

    payload = get_ok(
        test_client,
        "/api/shifu/admin/operations/users",
        query_string={
            "page_index": 1,
            "page_size": 20,
            "user_query": "Route",
            "user_status": "unregistered",
        },
    )
    assert payload["data"]["total"] == 1
    assert "summary" not in payload["data"]
    assert payload["data"]["items"] == [
        {
            "user_bid": "user-route-1",
            "mobile": "13812345678",
            "email": "",
            "nickname": "Route Target",
            "user_status": "unregistered",
            "user_role": "regular",
            "user_roles": ["regular"],
            "login_methods": ["phone"],
            "registration_source": "phone",
            "language": "en-US",
            "learning_courses": [],
            "learning_course_count": 0,
            "created_courses": [],
            "created_course_count": 0,
            "total_paid_amount": "0",
            "available_credits": "",
            "subscription_credits": "",
            "topup_credits": "",
            "credits_expire_at": None,
            "has_active_subscription": False,
            "last_login_at": None,
            "last_learning_at": None,
            "created_at": _z(datetime(2026, 4, 6, 8, 0, 0)),
            "updated_at": _z(datetime(2026, 4, 6, 12, 0, 0)),
            "cancelled_at": None,
            "cancellation_operator_user_bid": "",
            "cancellation_operator_mobile": "",
            "cancellation_operator_nickname": "",
        }
    ]


_USERS_URL = "/api/shifu/admin/operations/users"
_PAGE = "page_index=1&page_size=20"


@pytest.mark.parametrize(
    ("path", "expected_param"),
    [
        pytest.param(
            f"{_USERS_URL}?{_PAGE}&user_status=invalid", "user_status", id="user-status"
        ),
        pytest.param(
            f"{_USERS_URL}?{_PAGE}&user_role=invalid", "user_role", id="user-role"
        ),
        pytest.param(
            f"{_USERS_URL}?{_PAGE}&start_time=not-a-date",
            "start_time",
            id="start-time-not-a-date",
        ),
        pytest.param(
            f"{_USERS_URL}?{_PAGE}&start_time=2026-05-02&end_time=2026-05-01",
            "start_time",
            id="users-inverted-time-range",
        ),
        pytest.param(
            f"{_USERS_URL}/user-credits-route/credits"
            f"?{_PAGE}&start_time=2026-05-02&end_time=2026-05-01",
            "start_time",
            id="credits-inverted-time-range",
        ),
    ],
)
def test_admin_operation_user_routes_reject_invalid_filter_params(
    test_client: object, path: str, expected_param: str
) -> None:
    payload = get_json(test_client, path)
    assert payload["code"] == ERROR_CODE["server.common.paramsError"]
    assert payload["message"] == f"Params Error {expected_param}"


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        pytest.param("get", _USERS_URL, None, id="list"),
        pytest.param("get", f"{_USERS_URL}/overview", None, id="overview"),
        pytest.param("get", f"{_USERS_URL}/user-1/detail", None, id="detail"),
        pytest.param("get", f"{_USERS_URL}/user-1/credits", None, id="credits"),
        pytest.param(
            "get",
            f"{_USERS_URL}/user-1/credit-grant/bootstrap",
            None,
            id="grant-bootstrap",
        ),
        pytest.param(
            "post",
            f"{_USERS_URL}/user-1/credits/grant",
            {
                "request_id": "route-grant-request-denied",
                "amount": "3",
                "grant_source": "reward",
                "validity_value": 1,
                "validity_unit": "day",
                "note": "route check",
            },
            id="credit-grant",
        ),
        pytest.param(
            "post",
            f"{_USERS_URL}/user-1/packages/grant",
            {
                "request_id": "route-package-grant-request-denied",
                "product_bid": "bill-product-plan-monthly",
                "note": "route denied",
            },
            id="package-grant",
        ),
    ],
)
def test_admin_operation_user_routes_require_operator(
    test_client: object,
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    path: str,
    body: dict | None,
) -> None:
    """The operator guard rejects non-operators before any handler runs."""
    mock_operator(monkeypatch, is_operator=False)

    if method == "get":
        payload = get_json(test_client, path)
    else:
        payload = post_json(test_client, path, json=body)
    assert payload["code"] == 401


def test_admin_operation_user_detail_route_returns_payload(
    app: object, test_client: object
) -> None:
    with app.app_context():
        _seed_user(
            app,
            "user-detail-route",
            "13812340000",
            "Detail Route User",
            state=USER_STATE_REGISTERED,
            created_at=datetime(2026, 4, 10, 8, 0, 0),
            updated_at=datetime(2026, 4, 10, 12, 0, 0),
            login="phone",
        )

    payload = get_ok(
        test_client, "/api/shifu/admin/operations/users/user-detail-route/detail"
    )
    assert payload["data"] == {
        "user_bid": "user-detail-route",
        "mobile": "13812340000",
        "email": "",
        "nickname": "Detail Route User",
        "user_status": "registered",
        "user_role": "regular",
        "user_roles": ["regular"],
        "login_methods": ["phone"],
        "registration_source": "phone",
        "language": "en-US",
        "learning_courses": [],
        "learning_course_count": 0,
        "created_courses": [],
        "created_course_count": 0,
        "total_paid_amount": "0",
        "available_credits": "",
        "subscription_credits": "",
        "topup_credits": "",
        "credits_expire_at": None,
        "has_active_subscription": False,
        "last_login_at": None,
        "last_learning_at": None,
        "created_at": _z(datetime(2026, 4, 10, 8, 0, 0)),
        "updated_at": _z(datetime(2026, 4, 10, 12, 0, 0)),
        "cancelled_at": None,
        "cancellation_reason": "",
        "cancellation_operator_user_bid": "",
        "cancellation_operator_mobile": "",
        "cancellation_operator_nickname": "",
    }


def test_admin_operation_user_credits_route_returns_payload(
    app: object, test_client: object
) -> None:
    with app.app_context():
        active_start_at, active_end_at = _build_active_window()
        _seed_user(
            app,
            "user-credits-route",
            "credits-route@example.com",
            "Credits Route User",
            state=USER_STATE_PAID,
            is_creator=True,
            created_at=datetime(2026, 4, 10, 8, 0, 0),
            updated_at=datetime(2026, 4, 10, 12, 0, 0),
            login="email",
        )
        _seed_credit_wallet(
            creator_bid="user-credits-route",
            wallet_bid="wallet-credits-route",
            available_credits="7.0000000000",
        )
        _seed_billing_subscription(
            creator_bid="user-credits-route",
            subscription_bid="subscription-credits-route",
            current_period_start_at=active_start_at,
            current_period_end_at=active_end_at,
        )
        _seed_credit_wallet_bucket(
            creator_bid="user-credits-route",
            wallet_bid="wallet-credits-route",
            bucket_bid="bucket-credits-route",
            available_credits="7.0000000000",
            bucket_category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
            source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
            effective_from=active_start_at,
            effective_to=active_end_at,
        )
        _seed_billing_order(
            creator_bid="user-credits-route",
            bill_order_bid="order-route",
            metadata_json={"checkout_type": "subscription"},
        )
        _seed_credit_ledger_entry(
            creator_bid="user-credits-route",
            wallet_bid="wallet-credits-route",
            wallet_bucket_bid="bucket-credits-route",
            ledger_bid="ledger-grant-route",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_GRANT,
            source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
            source_bid="order-route",
            amount="7.0000000000",
            balance_after="7.0000000000",
            created_at=datetime(2026, 4, 10, 12, 0, 0),
            expires_at=active_end_at,
            consumable_from=datetime(2026, 4, 10, 12, 0, 0),
        )
        _seed_course(
            model=PublishedShifu,
            shifu_bid="course-preview-route",
            title="Preview Route Course",
            creator_user_bid="user-credits-route",
            created_at=datetime(2026, 4, 9, 8, 0, 0),
            updated_at=datetime(2026, 4, 9, 9, 0, 0),
        )
        _seed_bill_usage_record(
            usage_bid="usage-preview-route",
            user_bid="user-credits-route",
            shifu_bid="course-preview-route",
            progress_record_bid="progress-preview-route",
            outline_item_bid="lesson-preview-route",
            usage_type=BILL_USAGE_TYPE_LLM,
            usage_scene=BILL_USAGE_SCENE_PREVIEW,
            created_at=datetime(2026, 4, 10, 12, 30, 0),
            extra={"generation_name": "learn_preview"},
            input_tokens=100,
            output_tokens=50,
            total=150,
        )
        _seed_credit_ledger_entry(
            creator_bid="user-credits-route",
            wallet_bid="wallet-credits-route",
            wallet_bucket_bid="bucket-credits-route",
            ledger_bid="ledger-preview-route",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
            source_type=CREDIT_SOURCE_TYPE_USAGE,
            source_bid="usage-preview-route",
            amount="-1.0000000000",
            balance_after="6.0000000000",
            created_at=datetime(2026, 4, 10, 12, 30, 0),
            metadata_json={"usage_bid": "usage-preview-route"},
        )

    payload = get_ok(
        test_client,
        "/api/shifu/admin/operations/users/user-credits-route/credits",
        query_string={"page_index": 1, "page_size": 20},
    )
    assert payload["data"] == {
        "summary": {
            "available_credits": "7",
            "subscription_credits": "7",
            "topup_credits": "0",
            "credits_expire_at": _z(active_end_at),
            "has_active_subscription": True,
        },
        "items": [
            {
                "ledger_bid": "ledger-preview-route",
                "created_at": _z(datetime(2026, 4, 10, 12, 30, 0)),
                "entry_type": "consume",
                "source_type": "usage",
                "display_entry_type": "preview_consume",
                "display_source_type": "preview",
                "amount": "-1",
                "balance_after": "6",
                "expires_at": None,
                "consumable_from": None,
                "note": "",
                "note_code": "preview_consume",
                "usage_bid": "usage-preview-route",
                "course_bid": "course-preview-route",
                "course_name": "Preview Route Course",
                "chapter_title": "",
                "lesson_title": "",
                "usage_scene": "preview",
                "usage_mode": "learn",
            },
            {
                "ledger_bid": "ledger-grant-route",
                "created_at": _z(datetime(2026, 4, 10, 12, 0, 0)),
                "entry_type": "grant",
                "source_type": "subscription",
                "display_entry_type": "subscription_grant",
                "display_source_type": "subscription",
                "amount": "7",
                "balance_after": "7",
                "expires_at": _z(active_end_at),
                "consumable_from": _z(datetime(2026, 4, 10, 12, 0, 0)),
                "note": "",
                "note_code": "subscription_purchase",
                "usage_bid": "",
                "course_bid": "",
                "course_name": "",
                "chapter_title": "",
                "lesson_title": "",
                "usage_scene": "",
                "usage_mode": "",
            },
        ],
        "page": 1,
        "page_size": 20,
        "total": 2,
        "page_count": 1,
    }

    scene_payload = get_ok(
        test_client,
        "/api/shifu/admin/operations/users/user-credits-route/credits",
        query_string={
            "page_index": 1,
            "page_size": 20,
            "credit_type": "consume",
            "usage_scene": "preview",
        },
    )
    assert scene_payload["data"]["total"] == 1
    assert scene_payload["data"]["items"][0]["usage_scene"] == "preview"


@pytest.mark.parametrize(
    "validity",
    [
        {"validity_value": 1, "validity_unit": "day"},
        {"validity_value": 15, "validity_unit": "day"},
        {"validity_value": 6, "validity_unit": "month"},
    ],
)
def test_admin_operation_user_credit_grant_route_returns_payload(
    app: object, test_client: object, validity: dict[str, object]
) -> None:
    with app.app_context():
        _seed_user(
            app,
            "user-credit-grant-route",
            "credit-grant-route@example.com",
            "Credit Grant Route User",
            state=USER_STATE_PAID,
            is_creator=True,
            created_at=datetime(2026, 4, 20, 8, 0, 0),
            updated_at=datetime(2026, 4, 20, 12, 0, 0),
            login="email",
        )

    payload = post_ok(
        test_client,
        "/api/shifu/admin/operations/users/user-credit-grant-route/credits/grant",
        json={
            "request_id": "route-grant-request-1",
            "amount": "3",
            "grant_source": "reward",
            **validity,
            "note": "route check",
        },
    )
    assert payload["data"]["user_bid"] == "user-credit-grant-route"
    assert payload["data"]["amount"] == "3"
    assert payload["data"]["grant_source"] == "reward"
    assert "validity_preset" not in payload["data"]
    assert payload["data"]["validity_value"] == validity.get("validity_value")
    assert payload["data"]["validity_unit"] == validity.get("validity_unit")
    assert payload["data"]["expires_at"].endswith("Z")
    assert payload["data"]["ledger_bid"]
    assert payload["data"]["wallet_bucket_bid"]
    assert payload["data"]["summary"]["available_credits"] == "3"
    assert payload["data"]["summary"]["credits_expire_at"].endswith("Z")
    assert payload["data"]["summary"]["has_active_subscription"] is False


def test_admin_operation_user_grant_bootstrap_route_returns_active_plans(
    app: object, test_client: object
) -> None:
    with app.app_context():
        db.session.add_all(
            build_bill_products(product_bids=["bill-product-plan-monthly"])
        )
        _seed_user(
            app,
            "user-grant-bootstrap-route",
            "user-grant-bootstrap-route@example.com",
            "Grant Bootstrap Route User",
            state=USER_STATE_PAID,
            is_creator=True,
            created_at=datetime(2026, 4, 20, 8, 0, 0),
            updated_at=datetime(2026, 4, 20, 12, 0, 0),
            login="email",
        )
        _seed_billing_subscription(
            creator_bid="user-grant-bootstrap-route",
            subscription_bid="subscription-user-grant-bootstrap-route",
            product_bid="bill-product-plan-monthly",
            current_period_start_at=datetime(2026, 4, 20, 8, 0, 0),
            current_period_end_at=datetime(2099, 5, 20, 23, 59, 59),
        )

    payload = get_ok(
        test_client,
        "/api/shifu/admin/operations/users/user-grant-bootstrap-route/credit-grant/bootstrap",
    )
    assert payload["data"]["notification_status"] == "template_pending"
    assert payload["data"]["package_deferred_start_at"] == "2099-05-20T23:59:59Z"
    assert payload["data"]["package_running_period_end_at"] == "2099-05-20T23:59:59Z"
    assert (
        payload["data"]["current_subscription_product_display_name_i18n_key"]
        == "module.billing.catalog.plans.creatorMonthly.title"
    )
    assert payload["data"]["plans"][0]["product_bid"] == "bill-product-plan-monthly"


@pytest.mark.parametrize("expired", [False, True], ids=["new", "expired"])
def test_admin_operation_user_package_grant_route_returns_payload(
    app: object, test_client: object, expired: bool
) -> None:
    with app.app_context():
        db.session.add_all(
            build_bill_products(product_bids=["bill-product-plan-monthly"])
        )
        _seed_user(
            app,
            "user-package-grant-route",
            "user-package-grant-route@example.com",
            "Package Grant Route User",
            state=USER_STATE_PAID,
            is_operator=True,
            created_at=datetime(2026, 4, 20, 8, 0, 0),
            updated_at=datetime(2026, 4, 20, 12, 0, 0),
            login="email",
        )
        if expired:
            _seed_billing_subscription(
                creator_bid="user-package-grant-route",
                subscription_bid="expired-package",
                product_bid="bill-product-plan-monthly",
                current_period_start_at=now_utc() - timedelta(days=31),
                current_period_end_at=now_utc() - timedelta(days=1),
            )

    bootstrap = get_ok(
        test_client,
        f"{_USERS_URL}/user-package-grant-route/credit-grant/bootstrap",
    )
    assert bootstrap["data"]["package_deferred_start_at"] is None
    assert bootstrap["data"]["package_running_period_end_at"] is None
    assert bootstrap["data"]["package_grant_restriction"] is None
    before_grant = now_utc().replace(microsecond=0)
    payload = post_ok(
        test_client,
        "/api/shifu/admin/operations/users/user-package-grant-route/packages/grant",
        json={
            "request_id": "route-package-grant-request-1",
            "product_bid": "bill-product-plan-monthly",
            "note": "route package check",
        },
    )
    assert payload["data"]["user_bid"] == "user-package-grant-route"
    assert payload["data"]["product_bid"] == "bill-product-plan-monthly"
    assert payload["data"]["bill_order_bid"]
    assert payload["data"]["subscription_bid"]
    assert payload["data"]["effective_mode"] == "immediate"
    assert payload["data"]["notification_status"] == "template_pending"
    assert payload["data"]["summary"]["available_credits"] == "5"
    assert payload["data"]["current_period_start_at"].endswith("Z")
    start = to_naive_utc(
        datetime.fromisoformat(payload["data"]["current_period_start_at"])
    )
    assert before_grant <= start <= now_utc()
    assert payload["data"]["current_period_end_at"].endswith("Z")


def test_package_grant_route_immediate_same_plan_adds_credits_now(
    test_client: object, package_grant_user: str
) -> None:
    grant_url = f"{_USERS_URL}/{package_grant_user}/packages/grant"
    first = post_ok(
        test_client,
        grant_url,
        json={"request_id": "start-now", "product_bid": "bill-product-plan-monthly"},
    )["data"]
    before_grant = now_utc().replace(microsecond=0)
    result = post_ok(
        test_client,
        grant_url,
        json={
            "request_id": "replace-now",
            "product_bid": first["product_bid"],
            "effective_mode": "immediate",
        },
    )["data"]
    assert result["effective_mode"] == "immediate"
    start = to_naive_utc(datetime.fromisoformat(result["current_period_start_at"]))
    assert before_grant <= start <= now_utc()
    assert result["summary"]["available_credits"] == "10"


def _plan_day_end(days_ahead: int) -> datetime:
    """Return a self-managed period end: 23:59:59 in Asia/Shanghai, as naive UTC."""
    return (now_utc() + timedelta(days=days_ahead)).replace(
        hour=15, minute=59, second=59, microsecond=0
    )


def _seed_running_plan(
    creator_bid: str,
    *,
    period_end_at: datetime,
    provider: str = "alipay",
    product_bid: str = "bill-product-plan-monthly",
    state: str = "active",
    period_days: int = 30,
) -> None:
    """Seed the plan a creator is on, as active, trial, canceling or past_due."""
    _seed_billing_subscription(
        creator_bid=creator_bid,
        subscription_bid="running-plan",
        product_bid=product_bid,
        billing_provider=provider,
        current_period_start_at=period_end_at - timedelta(days=period_days),
        current_period_end_at=period_end_at,
    )
    running = BillingSubscription.query.filter_by(subscription_bid="running-plan").one()
    if state == "canceling":
        running.cancel_at_period_end = 1
    elif state == "past_due":
        running.status = BILLING_SUBSCRIPTION_STATUS_PAST_DUE
    elif state == "trial":
        product = BillingProduct.query.filter_by(product_bid=product_bid).one()
        product.metadata_json = {"public_trial_offer": True}
    db.session.commit()


def _seed_customer_preorder(
    *,
    creator_bid: str,
    bill_order_bid: str,
    product_bid: str,
    cycle_start_at: datetime,
    cycle_end_at: datetime,
) -> None:
    """Seed a plan the customer paid for that waits behind the running one.

    A plan waits while it is a paid renewal order of the subscription whose
    grant ledger entry is still reserved.
    """
    db.session.add(
        make_billing_order(
            bill_order_bid=bill_order_bid,
            creator_bid=creator_bid,
            order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
            product_bid=product_bid,
            subscription_bid="running-plan",
            payment_provider="alipay",
            channel="alipay_qr",
            status=BILLING_ORDER_STATUS_PAID,
            paid_at=now_utc(),
            metadata_json={
                BILLING_METADATA_CHECKOUT_TYPE_KEY: (
                    BILLING_CHECKOUT_TYPE_SUBSCRIPTION_PREORDER
                ),
                "preorder_state": "pending_effective",
                BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY: to_utc_iso(cycle_start_at),
                BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY: to_utc_iso(cycle_end_at),
            },
        )
    )
    _seed_credit_ledger_entry(
        creator_bid=creator_bid,
        wallet_bucket_bid=f"bucket-{bill_order_bid}",
        ledger_bid=f"ledger-{bill_order_bid}",
        idempotency_key=f"grant:{bill_order_bid}",
        entry_type=CREDIT_LEDGER_ENTRY_TYPE_GRANT,
        source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
        source_bid=bill_order_bid,
        amount="5",
        balance_after="0",
        created_at=now_utc(),
        consumable_from=cycle_start_at,
        expires_at=cycle_end_at,
        metadata_json={"bucket_credit_state": "reserved"},
    )


def _plan_credit_state(bill_order_bid: str) -> str:
    """Return the state of an order's plan credits; ``reserved`` while it waits."""
    entry = CreditLedgerEntry.query.filter_by(
        idempotency_key=f"grant:{bill_order_bid}"
    ).one()
    return str((entry.metadata_json or {}).get("bucket_credit_state") or "")


@pytest.mark.parametrize(
    ("provider", "state", "restriction"),
    [
        pytest.param("alipay", "active", None, id="paid-plan-unrestricted"),
        pytest.param("manual", "active", None, id="platform-granted-plan-unrestricted"),
        pytest.param("wechatpay", "trial", None, id="trial-plan-unrestricted"),
        pytest.param(
            "alipay", "canceling", "immediate_only", id="cancel-scheduled-plan"
        ),
        pytest.param("alipay", "past_due", "immediate_only", id="not-active-plan"),
        pytest.param("stripe", "active", "provider_managed", id="stripe-managed-plan"),
    ],
)
def test_package_grant_bootstrap_reports_the_period_end_and_account_restriction(
    app: object,
    test_client: object,
    package_grant_user: str,
    provider: str,
    state: str,
    restriction: str | None,
) -> None:
    boundary = _plan_day_end(9)
    with app.app_context():
        _seed_running_plan(
            package_grant_user, period_end_at=boundary, provider=provider, state=state
        )

    preview = get_ok(
        test_client, f"{_USERS_URL}/{package_grant_user}/credit-grant/bootstrap"
    )["data"]
    # Nothing waits, so a stacked plan would start when the running one ends.
    assert preview["package_deferred_start_at"] == to_utc_iso(boundary)
    assert preview["package_grant_restriction"] == restriction


def test_package_grant_bootstrap_warns_when_only_reserved_plan_credits_remain(
    app: object, test_client: object, package_grant_user: str
) -> None:
    with app.app_context():
        _seed_credit_wallet_bucket(
            creator_bid=package_grant_user,
            bucket_bid="bucket-ended-plan",
            available_credits="0",
            bucket_category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
            source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
            effective_from=now_utc() - timedelta(days=32),
            effective_to=now_utc() - timedelta(days=2),
        )
        bucket = CreditWalletBucket.query.filter_by(
            creator_bid=package_grant_user
        ).one()
        bucket.reserved_credits = Decimal(5)
        db.session.commit()

    preview = get_ok(
        test_client, f"{_USERS_URL}/{package_grant_user}/credit-grant/bootstrap"
    )["data"]
    assert preview["package_grant_restriction"] == "renewal_pending"
    assert preview["package_running_period_end_at"] is None
    assert preview["package_deferred_start_at"] is None


def test_package_grant_bootstrap_previews_the_end_of_the_last_waiting_plan(
    app: object, test_client: object, package_grant_user: str
) -> None:
    user_bid = package_grant_user
    boundary = _plan_day_end(9)
    preorder_end = boundary + timedelta(days=30)
    with app.app_context():
        _seed_running_plan(user_bid, period_end_at=boundary)
        _seed_customer_preorder(
            creator_bid=user_bid,
            bill_order_bid="customer-preorder",
            product_bid="bill-product-plan-monthly",
            cycle_start_at=boundary,
            cycle_end_at=preorder_end,
        )

    # A waiting plan no longer restricts the grant: the next one goes behind it.
    preview = get_ok(test_client, f"{_USERS_URL}/{user_bid}/credit-grant/bootstrap")[
        "data"
    ]
    assert preview["package_grant_restriction"] is None
    assert preview["package_deferred_start_at"] == to_utc_iso(preorder_end)
    # The running period still ends at its own boundary, before the queue.
    assert preview["package_running_period_end_at"] == to_utc_iso(boundary)

    stacked = post_ok(
        test_client,
        f"{_USERS_URL}/{user_bid}/packages/grant",
        json={
            "request_id": "behind-customer-preorder",
            "product_bid": "bill-product-plan-monthly-pro",
            "expected_deferred_start_at": preview["package_deferred_start_at"],
        },
    )["data"]
    assert stacked["effective_mode"] == "after_current"
    assert stacked["current_period_start_at"] == to_utc_iso(preorder_end)
    assert stacked["current_period_end_at"] == to_utc_iso(
        preorder_end + timedelta(days=30)
    )
    with app.app_context():
        # The customer's own plan keeps its place and its credits.
        preorder = BillingOrder.query.filter_by(
            bill_order_bid="customer-preorder"
        ).one()
        assert preorder.status == BILLING_ORDER_STATUS_PAID
        assert preorder.metadata_json[
            BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY
        ] == to_utc_iso(boundary)
        assert preorder.metadata_json[
            BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY
        ] == to_utc_iso(preorder_end)
        assert _plan_credit_state("customer-preorder") == "reserved"
        assert _plan_credit_state(stacked["bill_order_bid"]) == "reserved"
        current = BillingSubscription.query.filter_by(creator_bid=user_bid).one()
        assert current.current_period_end_at == boundary
        assert current.next_product_bid == "bill-product-plan-monthly"


@pytest.mark.parametrize(
    ("provider", "state"),
    [
        pytest.param("wechatpay", "active", id="paid-plan"),
        pytest.param("manual", "active", id="platform-granted-plan"),
        pytest.param("wechatpay", "trial", id="trial-plan"),
    ],
)
def test_default_package_grant_stacks_a_higher_tier_after_the_current_plan(
    app: object,
    test_client: object,
    package_grant_user: str,
    provider: str,
    state: str,
) -> None:
    user_bid = package_grant_user
    boundary = _plan_day_end(7)
    with app.app_context():
        _seed_running_plan(
            user_bid, period_end_at=boundary, provider=provider, state=state
        )

    stacked = post_ok(
        test_client,
        f"{_USERS_URL}/{user_bid}/packages/grant",
        json={
            "request_id": "higher-tier-next",
            "product_bid": "bill-product-plan-monthly-pro",
            "note": "Higher tier next",
        },
    )["data"]
    # A request that names no timing waits: it never starts the plan early.
    assert stacked["effective_mode"] == "after_current"
    assert stacked["current_period_start_at"] == to_utc_iso(boundary)
    assert stacked["current_period_end_at"] == to_utc_iso(boundary + timedelta(days=30))
    assert stacked["summary"]["available_credits"] == "0"
    with app.app_context():
        order = BillingOrder.query.filter_by(creator_bid=user_bid).one()
        assert order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
        assert _plan_credit_state(order.bill_order_bid) == "reserved"
        current = BillingSubscription.query.filter_by(creator_bid=user_bid).one()
        assert current.product_bid == "bill-product-plan-monthly"
        assert current.current_period_end_at == boundary
        assert current.next_product_bid == "bill-product-plan-monthly-pro"


@pytest.mark.parametrize("state", ["canceling", "past_due"])
def test_deferred_package_grant_is_refused_when_the_plan_ends_with_its_period(
    app: object, test_client: object, package_grant_user: str, state: str
) -> None:
    user_bid = package_grant_user
    boundary = _plan_day_end(7)
    with app.app_context():
        _seed_running_plan(user_bid, period_end_at=boundary, state=state)

    url = f"{_USERS_URL}/{user_bid}/packages/grant"
    payload = {
        "request_id": "would-never-start",
        "product_bid": "bill-product-plan-monthly",
    }
    # A plan behind this subscription would never start, and the request is
    # not turned into an immediate grant behind the operator's back.
    refused = post_json(test_client, url, json=payload)
    assert (
        refused["code"] == ERROR_CODE["server.billing.subscriptionPreorderUnavailable"]
    )
    with app.app_context():
        assert not BillingOrder.query.filter_by(creator_bid=user_bid).count()
        current = BillingSubscription.query.filter_by(creator_bid=user_bid).one()
        assert current.current_period_end_at == boundary
        assert not current.next_product_bid

    started = post_ok(test_client, url, json={**payload, "effective_mode": "immediate"})
    assert started["data"]["effective_mode"] == "immediate"


@pytest.mark.parametrize(
    "with_preview", [True, False], ids=["previewed-start", "no-preview"]
)
@pytest.mark.parametrize(
    "running_plan", ["monthly", "monthly-pro"], ids=["on-monthly", "on-monthly-pro"]
)
def test_operator_package_grants_stack_end_to_end_and_replay_their_original_period(
    app: object,
    test_client: object,
    package_grant_user: str,
    running_plan: str,
    with_preview: bool,
) -> None:
    user_bid = package_grant_user
    url = f"{_USERS_URL}/{user_bid}"
    grant_url = f"{url}/packages/grant"
    boundary = _plan_day_end(7)
    with app.app_context():
        _seed_running_plan(
            user_bid,
            period_end_at=boundary,
            product_bid=f"bill-product-plan-{running_plan}",
        )

    # Lower, equal and higher tiers all wait in one queue, with no limit.
    requests = []
    results = []
    expected_start = boundary
    for request_id, plan in (
        ("first", "monthly"),
        ("second", "monthly-pro"),
        ("third", "monthly"),
    ):
        preview = get_ok(test_client, f"{url}/credit-grant/bootstrap")["data"]
        assert preview["package_grant_restriction"] is None
        assert preview["package_deferred_start_at"] == to_utc_iso(expected_start)
        request = {
            "request_id": request_id,
            "product_bid": f"bill-product-plan-{plan}",
            "note": "Next in line",
        }
        if with_preview:
            request["expected_deferred_start_at"] = preview["package_deferred_start_at"]
        result = post_ok(test_client, grant_url, json=request)["data"]
        assert result["effective_mode"] == "after_current"
        assert result["current_period_start_at"] == to_utc_iso(expected_start)
        expected_start += timedelta(days=30)
        assert result["current_period_end_at"] == to_utc_iso(expected_start)
        # Waiting credits are not spendable yet.
        assert result["summary"]["available_credits"] == "0"
        requests.append(request)
        results.append(result)

    assert len({result["bill_order_bid"] for result in results}) == 3
    # A replay answers with the order and period it was given, even when it
    # now asks for another timing, and it grants nothing twice.
    for request, result in zip(requests, results, strict=True):
        replay = post_ok(
            test_client, grant_url, json={**request, "effective_mode": "immediate"}
        )["data"]
        assert replay == result
    with app.app_context():
        assert BillingOrder.query.filter_by(creator_bid=user_bid).count() == 3
        for result in results:
            assert _plan_credit_state(result["bill_order_bid"]) == "reserved"
        current = BillingSubscription.query.filter_by(creator_bid=user_bid).one()
        assert current.current_period_end_at == boundary
        assert current.product_bid == f"bill-product-plan-{running_plan}"
        assert current.next_product_bid == "bill-product-plan-monthly"


def test_immediate_package_grant_keeps_waiting_plans_behind_the_new_period(
    app: object, test_client: object, package_grant_user: str
) -> None:
    user_bid = package_grant_user
    url = f"{_USERS_URL}/{user_bid}"
    grant_url = f"{url}/packages/grant"
    boundary = _plan_day_end(7)
    with app.app_context():
        _seed_running_plan(user_bid, period_end_at=boundary)
    waiting_request = {
        "request_id": "waiting",
        "product_bid": "bill-product-plan-monthly",
    }
    waiting = post_ok(test_client, grant_url, json=waiting_request)["data"]
    assert waiting["current_period_start_at"] == to_utc_iso(boundary)

    before_grant = now_utc().replace(microsecond=0)
    started = post_ok(
        test_client,
        grant_url,
        json={
            "request_id": "start-now",
            "product_bid": "bill-product-plan-monthly-pro",
            "effective_mode": "immediate",
        },
    )["data"]
    assert started["effective_mode"] == "immediate"
    start = to_naive_utc(datetime.fromisoformat(started["current_period_start_at"]))
    assert before_grant <= start <= now_utc()
    # A month from now outlasts the week that was left of the running plan.
    new_end = to_naive_utc(datetime.fromisoformat(started["current_period_end_at"]))
    assert timedelta(days=28) < new_end - start <= timedelta(days=30)
    # Only the plan that started is spendable; the waiting one stays reserved.
    assert started["summary"]["available_credits"] == "100"

    preview = get_ok(test_client, f"{url}/credit-grant/bootstrap")["data"]
    assert preview["package_grant_restriction"] is None
    assert preview["package_deferred_start_at"] == to_utc_iso(
        new_end + timedelta(days=30)
    )
    with app.app_context():
        current = BillingSubscription.query.filter_by(creator_bid=user_bid).one()
        assert current.product_bid == "bill-product-plan-monthly-pro"
        assert current.current_period_end_at == new_end
        assert current.next_product_bid == "bill-product-plan-monthly"
        moved = BillingOrder.query.filter_by(
            bill_order_bid=waiting["bill_order_bid"]
        ).one()
        assert moved.status == BILLING_ORDER_STATUS_PAID
        assert moved.metadata_json[
            BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY
        ] == to_utc_iso(new_end)
        assert _plan_credit_state(moved.bill_order_bid) == "reserved"

    # Replaying the request of the plan that moved grants nothing new.
    replay = post_ok(test_client, grant_url, json=waiting_request)["data"]
    assert replay["bill_order_bid"] == waiting["bill_order_bid"]
    assert replay["effective_mode"] == "after_current"
    assert replay["summary"]["available_credits"] == "100"
    with app.app_context():
        assert BillingOrder.query.filter_by(creator_bid=user_bid).count() == 2


def test_immediate_package_grant_never_shortens_the_running_period(
    app: object, test_client: object, package_grant_user: str
) -> None:
    user_bid = package_grant_user
    # The running plan outlasts the month a newly started plan would bring.
    boundary = _plan_day_end(60)
    with app.app_context():
        _seed_running_plan(user_bid, period_end_at=boundary, period_days=90)

    before_grant = now_utc().replace(microsecond=0)
    started = post_ok(
        test_client,
        f"{_USERS_URL}/{user_bid}/packages/grant",
        json={
            "request_id": "start-now",
            "product_bid": "bill-product-plan-monthly-pro",
            "effective_mode": "immediate",
        },
    )["data"]
    assert started["effective_mode"] == "immediate"
    start = to_naive_utc(datetime.fromisoformat(started["current_period_start_at"]))
    assert before_grant <= start <= now_utc()
    assert started["current_period_end_at"] == to_utc_iso(boundary)
    assert started["summary"]["available_credits"] == "100"
    assert started["summary"]["credits_expire_at"] == to_utc_iso(boundary)
    with app.app_context():
        current = BillingSubscription.query.filter_by(creator_bid=user_bid).one()
        assert current.product_bid == "bill-product-plan-monthly-pro"
        assert current.current_period_end_at == boundary


def test_grant_rejects_a_zero_credit_plan_before_settlement(
    app: object, package_grant_user: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from flaskr.service.billing import manual_plan_grants

    def unexpected_settlement(*_args: object) -> bool:
        message = "A plan without credits cannot be settled"
        raise AssertionError(message)

    monkeypatch.setattr(
        manual_plan_grants, "grant_paid_order_credits", unexpected_settlement
    )
    with app.app_context():
        product_bid = "bill-product-plan-monthly"
        BillingProduct.query.filter_by(product_bid=product_bid).one().credit_amount = 0
        db.session.commit()
        with pytest.raises(AppError) as exc:
            _grant_package(
                app,
                package_grant_user,
                AdminOperationUserPackageGrantRequestDTO(
                    request_id="zero-credit-plan", product_bid=product_bid
                ),
            )
        assert exc.value.code == ERROR_CODE["server.billing.manualPlanGrantFailed"]
        assert not BillingOrder.query.filter_by(creator_bid=package_grant_user).count()
        assert not BillingSubscription.query.filter_by(
            creator_bid=package_grant_user
        ).count()


def test_immediate_package_grant_checks_the_previewed_running_end(
    app: object, test_client: object, package_grant_user: str
) -> None:
    user_bid = package_grant_user
    url = f"{_USERS_URL}/{user_bid}"
    boundary = _plan_day_end(9)
    with app.app_context():
        _seed_running_plan(user_bid, period_end_at=boundary)
    preview = get_ok(test_client, f"{url}/credit-grant/bootstrap")["data"]
    payload = {
        "request_id": "check-immediate-end",
        "product_bid": "bill-product-plan-monthly-pro",
        "effective_mode": "immediate",
        "expected_deferred_start_at": preview["package_deferred_start_at"],
        "expected_running_period_end_at": preview["package_running_period_end_at"],
    }
    with app.app_context():
        _seed_customer_preorder(
            creator_bid=user_bid,
            bill_order_bid="after-preview",
            product_bid="bill-product-plan-monthly",
            cycle_start_at=boundary,
            cycle_end_at=boundary + timedelta(days=30),
        )
    tail = get_ok(test_client, f"{url}/credit-grant/bootstrap")["data"][
        "package_deferred_start_at"
    ]
    assert tail != payload["expected_deferred_start_at"]
    grant_url = f"{url}/packages/grant"
    for stale_end in (None, to_utc_iso(boundary + timedelta(days=1))):
        stale = post_json(
            test_client,
            grant_url,
            json={
                **payload,
                "expected_running_period_end_at": stale_end,
                "expected_deferred_start_at": tail,
            },
        )
        assert (
            stale["code"] == ERROR_CODE["server.billing.manualPlanGrantTimingChanged"]
        )
    with app.app_context():
        assert BillingOrder.query.filter_by(creator_bid=user_bid).count() == 1
    granted = post_ok(test_client, grant_url, json=payload)["data"]
    assert granted["effective_mode"] == "immediate"
    assert post_ok(test_client, grant_url, json=payload)["data"] == granted
    with app.app_context():
        assert BillingOrder.query.filter_by(creator_bid=user_bid).count() == 2


def test_package_grant_checks_the_preview_before_writing_but_after_replay(
    app: object, test_client: object, package_grant_user: str
) -> None:
    url = f"{_USERS_URL}/{package_grant_user}/packages/grant"
    payload = {
        "request_id": "with-preview",
        "product_bid": "bill-product-plan-monthly",
        "expected_deferred_start_at": None,
    }
    first = post_ok(test_client, url, json=payload)["data"]
    replay = post_ok(test_client, url, json=payload)["data"]
    assert first["bill_order_bid"] == replay["bill_order_bid"]

    payload["request_id"] = "second-preview"
    stale = post_json(test_client, url, json=payload)
    assert stale["code"] == ERROR_CODE["server.billing.manualPlanGrantTimingChanged"]
    payload["expected_deferred_start_at"] = to_utc_iso(now_utc() + timedelta(days=3))
    stale_date = post_json(test_client, url, json=payload)
    assert stale_date["code"] == stale["code"]
    payload["expected_deferred_start_at"] = first["current_period_end_at"]
    payload["effective_mode"] = "immediate"
    assert (
        post_ok(test_client, url, json=payload)["data"]["effective_mode"] == "immediate"
    )
    with app.app_context():
        assert BillingOrder.query.filter_by(creator_bid=package_grant_user).count() == 2


@pytest.mark.parametrize("mode", ["later", "", None])
def test_package_grant_route_rejects_invalid_mode_without_writes(
    app: object, test_client: object, package_grant_user: str, mode: str | None
) -> None:
    user_bid = package_grant_user
    payload = post_json(
        test_client,
        f"{_USERS_URL}/{user_bid}/packages/grant",
        json={
            "request_id": "invalid-package-mode",
            "product_bid": "bill-product-plan-monthly",
            "effective_mode": mode,
        },
    )
    assert payload["code"] == ERROR_CODE["server.common.paramsError"]
    with app.app_context():
        assert BillingOrder.query.filter_by(creator_bid=user_bid).count() == 0
        assert BillingSubscription.query.filter_by(creator_bid=user_bid).count() == 0
        assert CreditWallet.query.filter_by(creator_bid=user_bid).count() == 0


def _auth_credential(
    credential_bid: str,
    provider_name: str,
    identifier: str,
    state: int,
    created_at: datetime,
) -> AuthCredential:
    """Build a ``user-latest-contact`` credential for ``identifier``."""
    return AuthCredential(
        credential_bid=credential_bid,
        user_bid="user-latest-contact",
        provider_name=provider_name,
        subject_id=identifier,
        subject_format=provider_name,
        identifier=identifier,
        raw_profile="{}",
        state=state,
        deleted=0,
        created_at=created_at,
        updated_at=created_at,
    )


def test_get_operator_user_detail_ignores_newer_unverified_auth_credential(
    app: object,
) -> None:
    with app.app_context():
        _seed_user(
            app,
            "user-latest-contact",
            "13800000000",
            "Latest Contact",
            state=USER_STATE_REGISTERED,
            created_at=datetime(2026, 4, 10, 8, 0, 0),
            updated_at=datetime(2026, 4, 10, 12, 0, 0),
            providers=[("phone", "13800000000"), ("email", "old@example.com")],
        )

        newer_verified_phone = _auth_credential(
            "credential-new-phone",
            "phone",
            "13900000000",
            CREDENTIAL_STATE_VERIFIED,
            datetime(2026, 4, 10, 13, 0, 0),
        )
        newer_verified_email = _auth_credential(
            "credential-new-email",
            "email",
            "new@example.com",
            CREDENTIAL_STATE_VERIFIED,
            datetime(2026, 4, 10, 14, 0, 0),
        )
        newest_unverified_phone = _auth_credential(
            "credential-unverified-phone",
            "phone",
            "13700000000",
            CREDENTIAL_STATE_UNVERIFIED,
            datetime(2026, 4, 10, 15, 0, 0),
        )
        newest_unverified_email = _auth_credential(
            "credential-unverified-email",
            "email",
            "pending@example.com",
            CREDENTIAL_STATE_UNVERIFIED,
            datetime(2026, 4, 10, 16, 0, 0),
        )
        db.session.add_all(
            [
                newer_verified_phone,
                newer_verified_email,
                newest_unverified_phone,
                newest_unverified_email,
            ]
        )
        db.session.commit()
        db.session.remove()

        result = get_operator_user_detail(app, "user-latest-contact")

    assert isinstance(result, AdminOperationUserSummaryDTO)
    assert result.mobile == "13900000000"
    assert result.email == "new@example.com"


def test_get_operator_user_detail_normalizes_unknown_login_methods(app: object) -> None:
    with app.app_context():
        _seed_user(
            app,
            "user-unknown-login-method",
            "unknown@example.com",
            "Unknown Login Method",
            state=USER_STATE_REGISTERED,
            created_at=datetime(2026, 4, 10, 8, 0, 0),
            updated_at=datetime(2026, 4, 10, 12, 0, 0),
            login="password",
        )

        result = get_operator_user_detail(app, "user-unknown-login-method")

    assert isinstance(result, AdminOperationUserSummaryDTO)
    assert result.login_methods == ["unknown", "email"]


def test_registration_source_map_skips_user_query_when_users_argument_is_empty(
    app: object, monkeypatch: object
) -> None:
    with app.app_context():
        _forbid_user_queries(monkeypatch)
        result = user_profiles_module._load_operator_user_registration_source_map(
            ["user-1", "user-2"],
            users=[],
            credential_rows=[
                SimpleNamespace(
                    user_bid="user-1",
                    provider_name="email",
                    created_at=datetime(2026, 5, 1, 10, 0, 0),
                    id=1,
                )
            ],
        )

    assert result == {"user-1": "email"}


def test_registration_source_map_skips_unknown_provider_when_supported_one_exists(
    app: object,
) -> None:
    with app.app_context():
        result = user_profiles_module._load_operator_user_registration_source_map(
            ["user-1"],
            users=[],
            credential_rows=[
                SimpleNamespace(
                    user_bid="user-1",
                    provider_name="password",
                    created_at=datetime(2026, 5, 1, 10, 0, 0),
                    id=1,
                ),
                SimpleNamespace(
                    user_bid="user-1",
                    provider_name="email",
                    created_at=datetime(2026, 5, 1, 10, 5, 0),
                    id=2,
                ),
            ],
        )

    assert result == {"user-1": "email"}


def test_contact_map_skips_user_query_when_users_argument_is_empty(
    app: object, monkeypatch: object
) -> None:
    with app.app_context():
        _forbid_user_queries(monkeypatch)
        result = user_profiles_module._load_operator_user_contact_map(
            ["user-1", "user-2"],
            users=[],
            credential_rows=[
                SimpleNamespace(
                    user_bid="user-1",
                    provider_name="phone",
                    state=CREDENTIAL_STATE_VERIFIED,
                    identifier="13800000000",
                    id=1,
                )
            ],
        )

    assert result["user-1"]["mobile"] == "13800000000"
    assert result["user-1"]["login_methods"] == ["phone"]
    assert result["user-2"] == {"mobile": "", "email": "", "login_methods": []}


@pytest.mark.parametrize(
    "validity",
    [
        {},
        {"validity_value": 1.5, "validity_unit": "day"},
        {"validity_value": True, "validity_unit": "day"},
        {"validity_value": 0, "validity_unit": "day"},
        {"validity_value": 15},
        {"validity_unit": "day"},
        {"validity_value": None, "validity_unit": "day"},
        {"validity_value": 15, "validity_unit": None},
        {"validity_value": 15, "validity_unit": "week"},
        {"validity_preset": "1m"},
        *[
            {
                "validity_preset": preset,
                "validity_value": 15,
                "validity_unit": "day",
            }
            for preset in ("align_subscription", "1d", "7d", "1m", "3m", "1y", "custom")
        ],
        {
            "validity_value": 15,
            "validity_unit": "day",
            "grant_type": "referral_reward",
        },
        {"validity_value": None, "grant_type": "referral_reward"},
        {"validity_unit": None, "grant_type": "referral_reward"},
    ],
)
def test_credit_grant_route_rejects_invalid_or_obsolete_payload_without_writes(
    app: object, test_client: object, validity: dict[str, object]
) -> None:
    with app.app_context():
        _seed_user(
            app,
            "custom-invalid",
            "custom-invalid@example.com",
            "Test",
            state=USER_STATE_PAID,
            is_creator=True,
            created_at=datetime(2026, 1, 1),
            updated_at=datetime(2026, 1, 1),
            login="email",
        )
    response = test_client.post(
        "/api/shifu/admin/operations/users/custom-invalid/credits/grant",
        json={
            "request_id": "invalid-custom",
            "amount": "10",
            "grant_source": "reward",
            **validity,
        },
        headers={"Token": "test-token"},
    )
    assert response.get_json()["code"] == ERROR_CODE["server.common.paramsError"]
    with app.app_context():
        assert CreditWallet.query.filter_by(creator_bid="custom-invalid").count() == 0
        assert (
            CreditLedgerEntry.query.filter_by(creator_bid="custom-invalid").count() == 0
        )
        assert (
            CreditWalletBucket.query.filter_by(creator_bid="custom-invalid").count()
            == 0
        )
