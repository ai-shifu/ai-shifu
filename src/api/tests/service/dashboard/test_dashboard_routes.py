"""Verify dashboard HTTP route behavior."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from flaskr.dao import db
from flaskr.service.billing.consts import (
    CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
    CREDIT_SOURCE_TYPE_USAGE,
)
from flaskr.service.billing.models import CreditLedgerEntry
from flaskr.service.learn.const import ROLE_STUDENT, ROLE_TEACHER
from flaskr.service.learn.models import (
    LearnGeneratedBlock,
    LearnLessonFeedback,
    LearnProgressRecord,
)
from flaskr.service.metering.consts import (
    BILL_USAGE_SCENE_DEBUG,
    BILL_USAGE_SCENE_PROD,
    BILL_USAGE_TYPE_LLM,
    BILL_USAGE_TYPE_TTS,
)
from flaskr.service.metering.models import BillUsageRecord
from flaskr.service.order.consts import (
    LEARN_STATUS_COMPLETED,
    LEARN_STATUS_IN_PROGRESS,
    LEARN_STATUS_NOT_STARTED,
    LEARN_STATUS_RESET,
    ORDER_STATUS_SUCCESS,
    ORDER_STATUS_TO_BE_PAID,
)
from flaskr.service.order.models import Order
from flaskr.service.shifu.consts import (
    BLOCK_TYPE_CONTENT_VALUE,
    BLOCK_TYPE_MDASK_VALUE,
    BLOCK_TYPE_MDCONTENT_VALUE,
)
from flaskr.service.shifu.models import (
    AiCourseAuth,
    DraftShifu,
    PublishedOutlineItem,
    PublishedShifu,
    ShifuUserArchive,
)
from flaskr.service.user.models import AuthCredential, UserInfo, UserToken
from flaskr.util.datetime import now_utc

from tests.common.fixtures.model_factories import (
    make_generated_block,
    make_progress_record,
)


def _clear_dashboard_tables() -> None:
    db.session.query(CreditLedgerEntry).delete()
    db.session.query(BillUsageRecord).delete()
    db.session.query(UserToken).delete()
    db.session.query(AuthCredential).delete()
    db.session.query(UserInfo).delete()
    db.session.query(LearnLessonFeedback).delete()
    db.session.query(LearnGeneratedBlock).delete()
    db.session.query(Order).delete()
    db.session.query(LearnProgressRecord).delete()
    db.session.query(ShifuUserArchive).delete()
    db.session.query(AiCourseAuth).delete()
    db.session.query(PublishedOutlineItem).delete()
    db.session.query(DraftShifu).delete()
    db.session.query(PublishedShifu).delete()
    db.session.commit()
    db.session.remove()


@pytest.fixture(autouse=True)
def _isolate_dashboard_tables(app: object) -> object:
    if app is None:
        yield
        return

    with app.app_context():
        _clear_dashboard_tables()

    yield

    with app.app_context():
        _clear_dashboard_tables()


@pytest.mark.usefixtures("app")
class TestDashboardRoutes:
    """Verify dashboard routes behavior."""

    def _mock_request_user(
        self, monkeypatch: object, *, user_id: str = "teacher-1"
    ) -> None:
        dummy_user = SimpleNamespace(
            user_id=user_id,
            language="en-US",
            is_creator=True,
        )
        monkeypatch.setattr(
            "flaskr.route.user.validate_user",
            lambda _app, _token: dummy_user,
            raising=False,
        )

    def _seed_dashboard_course(
        self,
        *,
        shifu_bid: str,
        title: str,
        user_id: str = "teacher-1",
        created_at: datetime | None = None,
        published_created_at: datetime | None = None,
    ) -> None:
        draft_created_at = created_at or now_utc()
        publish_time = published_created_at or draft_created_at
        db.session.add(
            DraftShifu(
                shifu_bid=shifu_bid,
                title=title,
                keywords="",
                description="",
                avatar_res_bid="",
                llm="",
                llm_temperature=0,
                llm_system_prompt="",
                ask_enabled_status=0,
                ask_llm="",
                ask_llm_temperature=0,
                ask_llm_system_prompt="",
                ask_provider_config="{}",
                price=0,
                deleted=0,
                created_at=draft_created_at,
                created_user_bid=user_id,
                updated_at=publish_time,
                updated_user_bid=user_id,
            )
        )
        db.session.add(
            PublishedShifu(
                shifu_bid=shifu_bid,
                title=title,
                description="",
                avatar_res_bid="",
                llm="",
                llm_temperature=0,
                llm_system_prompt="",
                ask_enabled_status=0,
                ask_llm="",
                ask_llm_temperature=0,
                ask_llm_system_prompt="",
                price=0,
                deleted=0,
                created_at=publish_time,
                created_user_bid=user_id,
                updated_at=publish_time,
                updated_user_bid=user_id,
            )
        )

    def _seed_outline_item(
        self,
        *,
        shifu_bid: str,
        outline_item_bid: str,
        title: str,
        parent_bid: str = "",
        position: str,
        hidden: int = 0,
        created_at: datetime | None = None,
    ) -> None:
        now = created_at or now_utc()
        db.session.add(
            PublishedOutlineItem(
                outline_item_bid=outline_item_bid,
                shifu_bid=shifu_bid,
                title=title,
                parent_bid=parent_bid,
                position=position,
                hidden=hidden,
                type=0,
                ask_enabled_status=0,
                ask_llm_system_prompt="",
                content="",
                deleted=0,
                created_at=now,
                created_user_bid="teacher-1",
                updated_at=now,
                updated_user_bid="teacher-1",
            )
        )

    def _seed_shared_course_auth(
        self,
        *,
        shifu_bid: str,
        user_id: str = "teacher-1",
        auth_type: str = '["view"]',
        status: int = 1,
    ) -> None:
        now = datetime(2026, 4, 10, 12, 0, 0)
        db.session.add(
            AiCourseAuth(
                course_auth_id=f"auth-{user_id}-{shifu_bid}",
                course_id=shifu_bid,
                user_id=user_id,
                auth_type=auth_type,
                status=status,
                created_at=now,
                updated_at=now,
            )
        )

    def _seed_dashboard_user(
        self,
        *,
        user_bid: str,
        nickname: str = "",
        identify: str = "",
        mobile: str = "",
        email: str = "",
    ) -> None:
        db.session.add(
            UserInfo(
                user_bid=user_bid,
                nickname=nickname,
                user_identify=identify or email or mobile or user_bid,
                language="en-US",
            )
        )
        if mobile:
            db.session.add(
                AuthCredential(
                    credential_bid=f"cred-phone-{user_bid}",
                    user_bid=user_bid,
                    provider_name="phone",
                    subject_id=mobile,
                    subject_format="phone",
                    identifier=mobile,
                )
            )
        if email:
            db.session.add(
                AuthCredential(
                    credential_bid=f"cred-email-{user_bid}",
                    user_bid=user_bid,
                    provider_name="email",
                    subject_id=email,
                    subject_format="email",
                    identifier=email,
                )
            )

    def test_entry_summary_uses_owned_courses_only(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        now = datetime(2025, 1, 15, 10, 0, 0)
        with app.app_context():
            self._seed_dashboard_course(shifu_bid="course-a", title="Course A")
            self._seed_dashboard_course(
                shifu_bid="course-b",
                title="Course B",
                user_id="another-teacher",
            )
            self._seed_shared_course_auth(shifu_bid="course-b")
            db.session.add(
                ShifuUserArchive(
                    shifu_bid="course-b",
                    user_bid="teacher-1",
                    archived=1,
                    archived_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )

            db.session.add_all(
                [
                    make_progress_record(
                        progress_record_bid="entry-progress-a-1",
                        shifu_bid="course-a",
                        outline_item_bid="outline-1",
                        user_bid="learner-1",
                        status=LEARN_STATUS_IN_PROGRESS,
                        created_at=now,
                        updated_at=now,
                    ),
                    make_progress_record(
                        progress_record_bid="entry-progress-a-2",
                        shifu_bid="course-a",
                        outline_item_bid="outline-1",
                        user_bid="learner-2",
                        status=LEARN_STATUS_NOT_STARTED,
                        created_at=now,
                        updated_at=now,
                    ),
                    make_progress_record(
                        progress_record_bid="entry-progress-b-1",
                        shifu_bid="course-b",
                        outline_item_bid="outline-2",
                        user_bid="learner-3",
                        status=LEARN_STATUS_IN_PROGRESS,
                        created_at=now,
                        updated_at=now,
                    ),
                ]
            )

            db.session.add_all(
                [
                    Order(
                        order_bid="order-a-1",
                        shifu_bid="course-a",
                        user_bid="learner-1",
                        paid_price="10.00",
                        status=ORDER_STATUS_SUCCESS,
                        deleted=0,
                        created_at=now,
                        updated_at=now,
                    ),
                    Order(
                        order_bid="order-a-2",
                        shifu_bid="course-a",
                        user_bid="learner-2",
                        paid_price="20.50",
                        status=ORDER_STATUS_SUCCESS,
                        deleted=0,
                        created_at=now,
                        updated_at=now,
                    ),
                    Order(
                        order_bid="order-b-1",
                        shifu_bid="course-b",
                        user_bid="learner-3",
                        paid_price="30.00",
                        status=ORDER_STATUS_SUCCESS,
                        deleted=0,
                        created_at=now,
                        updated_at=now,
                    ),
                ]
            )

            db.session.commit()

        resp = test_client.get("/api/dashboard/entry?page_index=1&page_size=20")
        payload = resp.get_json(force=True)

        assert resp.status_code == 200
        assert payload["code"] == 0
        assert payload["data"]["summary"]["course_count"] == 1
        assert payload["data"]["summary"]["learner_count"] == 2
        assert payload["data"]["summary"]["order_count"] == 2
        assert payload["data"]["summary"]["order_amount"] == "30.50"
        assert payload["data"]["total"] == 1
        assert len(payload["data"]["items"]) == 1
        assert {item["shifu_bid"] for item in payload["data"]["items"]} == {
            "course-a",
        }
        amount_map = {
            item["shifu_bid"]: item["order_amount"] for item in payload["data"]["items"]
        }
        assert amount_map["course-a"] == "30.50"

    def test_entry_keyword_and_date_range_filters(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        in_range = datetime(2025, 1, 10, 9, 0, 0)
        out_of_range = datetime(2024, 12, 20, 9, 0, 0)
        with app.app_context():
            self._seed_dashboard_course(shifu_bid="course-alg", title="Algebra 101")
            self._seed_dashboard_course(shifu_bid="course-bio", title="Biology 101")

            db.session.add_all(
                [
                    make_progress_record(
                        progress_record_bid="entry-filter-progress-alg",
                        shifu_bid="course-alg",
                        outline_item_bid="outline-1",
                        user_bid="learner-a",
                        status=LEARN_STATUS_IN_PROGRESS,
                        created_at=in_range,
                        updated_at=in_range,
                    ),
                    make_progress_record(
                        progress_record_bid="entry-filter-progress-bio",
                        shifu_bid="course-bio",
                        outline_item_bid="outline-2",
                        user_bid="learner-b",
                        status=LEARN_STATUS_IN_PROGRESS,
                        created_at=in_range,
                        updated_at=in_range,
                    ),
                    make_progress_record(
                        progress_record_bid="entry-filter-progress-created-out",
                        shifu_bid="course-alg",
                        outline_item_bid="outline-3",
                        user_bid="learner-c",
                        status=LEARN_STATUS_IN_PROGRESS,
                        created_at=out_of_range,
                        updated_at=in_range,
                    ),
                ]
            )

            db.session.add_all(
                [
                    Order(
                        order_bid="entry-filter-order-in",
                        shifu_bid="course-alg",
                        user_bid="learner-a",
                        paid_price="9.99",
                        status=ORDER_STATUS_SUCCESS,
                        deleted=0,
                        created_at=in_range,
                        updated_at=in_range,
                    ),
                    Order(
                        order_bid="entry-filter-order-out",
                        shifu_bid="course-alg",
                        user_bid="learner-a",
                        paid_price="100.00",
                        status=ORDER_STATUS_SUCCESS,
                        deleted=0,
                        created_at=out_of_range,
                        updated_at=out_of_range,
                    ),
                ]
            )

            db.session.commit()

        resp = test_client.get(
            "/api/dashboard/entry"
            "?keyword=alG"
            "&start_date=2025-01-01"
            "&end_date=2025-01-31"
            "&page_index=1&page_size=20"
        )
        payload = resp.get_json(force=True)

        assert resp.status_code == 200
        assert payload["code"] == 0
        assert payload["data"]["summary"]["course_count"] == 1
        assert payload["data"]["summary"]["learner_count"] == 1
        assert payload["data"]["summary"]["order_count"] == 1
        assert payload["data"]["summary"]["order_amount"] == "9.99"
        assert payload["data"]["items"][0]["shifu_bid"] == "course-alg"
        assert payload["data"]["items"][0]["learner_count"] == 1
        assert payload["data"]["items"][0]["order_count"] == 1
        assert payload["data"]["items"][0]["order_amount"] == "9.99"

    def test_entry_emits_utc_last_active_ignoring_request_timezone(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)
        with app.app_context():
            self._seed_dashboard_course(shifu_bid="course-timezone", title="Course TZ")
            last_active = datetime(2026, 3, 6, 8, 0, 0)
            db.session.add(
                make_progress_record(
                    progress_record_bid="entry-timezone-progress-1",
                    shifu_bid="course-timezone",
                    outline_item_bid="outline-1",
                    user_bid="learner-1",
                    status=LEARN_STATUS_IN_PROGRESS,
                    created_at=last_active - timedelta(hours=1),
                    updated_at=last_active,
                )
            )
            db.session.commit()

        resp = test_client.get(
            "/api/dashboard/entry?page_index=1&page_size=20&timezone=Asia/Shanghai"
        )
        payload = resp.get_json(force=True)

        item = payload["data"]["items"][0]

        assert resp.status_code == 200
        assert payload["code"] == 0
        assert item["last_active_at"] == "2026-03-06T08:00:00Z"
        assert "last_active_at_display" not in item

    def test_entry_course_count_respects_date_filter(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        in_range = datetime(2025, 2, 10, 9, 0, 0)
        out_of_range = datetime(2024, 11, 20, 9, 0, 0)
        with app.app_context():
            self._seed_dashboard_course(shifu_bid="course-a", title="Course A")
            self._seed_dashboard_course(shifu_bid="course-b", title="Course B")

            db.session.add(
                Order(
                    order_bid="entry-date-order-a",
                    shifu_bid="course-a",
                    user_bid="learner-a",
                    paid_price="5.00",
                    status=ORDER_STATUS_SUCCESS,
                    deleted=0,
                    created_at=in_range,
                    updated_at=in_range,
                )
            )
            db.session.add(
                Order(
                    order_bid="entry-date-order-b",
                    shifu_bid="course-b",
                    user_bid="learner-b",
                    paid_price="7.00",
                    status=ORDER_STATUS_SUCCESS,
                    deleted=0,
                    created_at=out_of_range,
                    updated_at=out_of_range,
                )
            )
            db.session.commit()

        resp = test_client.get(
            "/api/dashboard/entry"
            "?start_date=2025-02-01"
            "&end_date=2025-02-28"
            "&page_index=1&page_size=20"
        )
        payload = resp.get_json(force=True)

        assert resp.status_code == 200
        assert payload["code"] == 0
        assert payload["data"]["summary"]["course_count"] == 1
        assert payload["data"]["summary"]["order_count"] == 1
        assert payload["data"]["summary"]["order_amount"] == "5.00"
        assert payload["data"]["total"] == 1
        assert payload["data"]["items"][0]["shifu_bid"] == "course-a"
        assert payload["data"]["items"][0]["order_amount"] == "5.00"

    def test_entry_order_only_user_not_counted_as_learner(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        now = datetime(2025, 2, 10, 9, 0, 0)
        with app.app_context():
            self._seed_dashboard_course(shifu_bid="course-order", title="Order Course")
            db.session.add(
                Order(
                    order_bid="order-only-1",
                    shifu_bid="course-order",
                    user_bid="imported-user",
                    payment_channel="pingxx",
                    paid_price="88.80",
                    status=ORDER_STATUS_SUCCESS,
                    deleted=0,
                    created_at=now,
                    updated_at=now,
                )
            )
            db.session.commit()

        resp = test_client.get(
            "/api/dashboard/entry"
            "?start_date=2025-02-01"
            "&end_date=2025-02-28"
            "&page_index=1&page_size=20"
        )
        payload = resp.get_json(force=True)

        assert resp.status_code == 200
        assert payload["code"] == 0
        assert payload["data"]["summary"]["learner_count"] == 0
        assert payload["data"]["summary"]["order_count"] == 1
        assert payload["data"]["summary"]["order_amount"] == "88.80"
        assert payload["data"]["items"][0]["shifu_bid"] == "course-order"
        assert payload["data"]["items"][0]["learner_count"] == 0
        assert payload["data"]["items"][0]["order_count"] == 1
        assert payload["data"]["items"][0]["order_amount"] == "88.80"

    def test_entry_manual_import_user_counted_as_learner(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        now = datetime(2025, 2, 10, 9, 0, 0)
        with app.app_context():
            self._seed_dashboard_course(
                shifu_bid="course-import", title="Import Course"
            )
            db.session.add(
                Order(
                    order_bid="order-import-1",
                    shifu_bid="course-import",
                    user_bid="imported-user",
                    payment_channel="manual",
                    status=ORDER_STATUS_SUCCESS,
                    deleted=0,
                    created_at=now,
                    updated_at=now,
                )
            )
            db.session.commit()

        resp = test_client.get(
            "/api/dashboard/entry"
            "?start_date=2025-02-01"
            "&end_date=2025-02-28"
            "&page_index=1&page_size=20"
        )
        payload = resp.get_json(force=True)

        assert resp.status_code == 200
        assert payload["code"] == 0
        assert payload["data"]["summary"]["learner_count"] == 1
        assert payload["data"]["summary"]["order_count"] == 1
        assert payload["data"]["summary"]["order_amount"] == "0.00"
        assert payload["data"]["items"][0]["shifu_bid"] == "course-import"
        assert payload["data"]["items"][0]["learner_count"] == 1
        assert payload["data"]["items"][0]["order_count"] == 1
        assert payload["data"]["items"][0]["order_amount"] == "0.00"

    def test_entry_manual_non_zero_order_counted_in_order_metrics(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        now = datetime(2025, 2, 10, 9, 0, 0)
        with app.app_context():
            self._seed_dashboard_course(
                shifu_bid="course-manual-paid", title="Manual Paid Course"
            )
            db.session.add(
                Order(
                    order_bid="order-manual-paid-1",
                    shifu_bid="course-manual-paid",
                    user_bid="manual-paid-user",
                    payment_channel="manual",
                    paid_price="12.34",
                    status=ORDER_STATUS_SUCCESS,
                    deleted=0,
                    created_at=now,
                    updated_at=now,
                )
            )
            db.session.commit()

        resp = test_client.get(
            "/api/dashboard/entry"
            "?start_date=2025-02-01"
            "&end_date=2025-02-28"
            "&page_index=1&page_size=20"
        )
        payload = resp.get_json(force=True)

        assert resp.status_code == 200
        assert payload["code"] == 0
        assert payload["data"]["summary"]["learner_count"] == 1
        assert payload["data"]["summary"]["order_count"] == 1
        assert payload["data"]["summary"]["order_amount"] == "12.34"
        assert payload["data"]["items"][0]["shifu_bid"] == "course-manual-paid"
        assert payload["data"]["items"][0]["order_count"] == 1
        assert payload["data"]["items"][0]["order_amount"] == "12.34"

    def test_entry_non_success_order_excluded_from_order_metrics(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        now = datetime(2025, 2, 10, 9, 0, 0)
        with app.app_context():
            self._seed_dashboard_course(
                shifu_bid="course-pending-order", title="Pending Order Course"
            )
            db.session.add(
                make_progress_record(
                    progress_record_bid="pending-order-progress-1",
                    shifu_bid="course-pending-order",
                    outline_item_bid="outline-pending-order-1",
                    user_bid="learner-pending",
                    status=LEARN_STATUS_IN_PROGRESS,
                    created_at=now,
                    updated_at=now,
                )
            )
            db.session.add(
                Order(
                    order_bid="order-pending-1",
                    shifu_bid="course-pending-order",
                    user_bid="learner-pending",
                    payment_channel="pingxx",
                    paid_price="66.66",
                    status=ORDER_STATUS_TO_BE_PAID,
                    deleted=0,
                    created_at=now,
                    updated_at=now,
                )
            )
            db.session.commit()

        resp = test_client.get(
            "/api/dashboard/entry"
            "?start_date=2025-02-01"
            "&end_date=2025-02-28"
            "&page_index=1&page_size=20"
        )
        payload = resp.get_json(force=True)

        assert resp.status_code == 200
        assert payload["code"] == 0
        assert payload["data"]["summary"]["course_count"] == 1
        assert payload["data"]["summary"]["learner_count"] == 1
        assert payload["data"]["summary"]["order_count"] == 0
        assert payload["data"]["summary"]["order_amount"] == "0.00"
        assert payload["data"]["items"][0]["shifu_bid"] == "course-pending-order"
        assert payload["data"]["items"][0]["order_count"] == 0
        assert payload["data"]["items"][0]["order_amount"] == "0.00"

    def test_entry_excludes_all_shared_courses(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        with app.app_context():
            self._seed_dashboard_course(
                shifu_bid="course-owned",
                title="Owned Course",
            )
            self._seed_dashboard_course(
                shifu_bid="course-view",
                title="Shared View",
                user_id="teacher-2",
            )
            self._seed_dashboard_course(
                shifu_bid="course-edit",
                title="Shared Edit",
                user_id="teacher-2",
            )
            self._seed_dashboard_course(
                shifu_bid="course-publish",
                title="Shared Publish",
                user_id="teacher-2",
            )
            self._seed_dashboard_course(
                shifu_bid="course-mixed",
                title="Shared Mixed",
                user_id="teacher-2",
            )
            self._seed_dashboard_course(
                shifu_bid="course-disabled",
                title="Shared Disabled",
                user_id="teacher-2",
            )
            self._seed_shared_course_auth(
                shifu_bid="course-view",
                auth_type='["view"]',
                status=1,
            )
            self._seed_shared_course_auth(
                shifu_bid="course-edit",
                auth_type='["edit"]',
                status=1,
            )
            self._seed_shared_course_auth(
                shifu_bid="course-publish",
                auth_type='["publish"]',
                status=1,
            )
            self._seed_shared_course_auth(
                shifu_bid="course-mixed",
                auth_type='["view","edit"]',
                status=1,
            )
            self._seed_shared_course_auth(
                shifu_bid="course-disabled",
                auth_type='["view"]',
                status=0,
            )
            self._seed_shared_course_auth(
                shifu_bid="course-view",
                auth_type='["view"]',
                status=1,
            )
            db.session.commit()

        resp = test_client.get("/api/dashboard/entry?page_index=1&page_size=20")
        payload = resp.get_json(force=True)

        assert resp.status_code == 200
        assert payload["code"] == 0
        assert payload["data"]["summary"]["course_count"] == 1
        assert payload["data"]["total"] == 1
        assert {item["shifu_bid"] for item in payload["data"]["items"]} == {
            "course-owned",
        }

    def test_entry_excludes_shared_courses_without_owned_copy(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)
        monkeypatch.setattr(
            "flaskr.service.dashboard.funcs.get_dynamic_config",
            lambda _key, default=None: default,
            raising=False,
        )

        with app.app_context():
            self._seed_dashboard_course(
                shifu_bid="course-live",
                title="Live Course",
            )
            self._seed_shared_course_auth(
                shifu_bid="course-stale",
                auth_type='["view"]',
                status=1,
            )
            db.session.commit()

        resp = test_client.get("/api/dashboard/entry?page_index=1&page_size=20")
        payload = resp.get_json(force=True)

        assert resp.status_code == 200
        assert payload["code"] == 0
        assert payload["data"]["summary"]["course_count"] == 1
        assert payload["data"]["total"] == 1
        assert payload["data"]["items"][0]["shifu_bid"] == "course-live"

    def test_entry_excludes_demo_courses(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)
        monkeypatch.setattr(
            "flaskr.service.shifu.demo_courses.get_dynamic_config",
            lambda key, default=None: (
                "course-demo" if key == "DEMO_SHIFU_BID" else default
            ),
            raising=False,
        )

        with app.app_context():
            self._seed_dashboard_course(
                shifu_bid="course-demo",
                title="Demo Course",
            )
            self._seed_dashboard_course(
                shifu_bid="course-live",
                title="Live Course",
            )
            db.session.commit()

        resp = test_client.get("/api/dashboard/entry?page_index=1&page_size=20")
        payload = resp.get_json(force=True)

        assert resp.status_code == 200
        assert payload["code"] == 0
        assert payload["data"]["summary"]["course_count"] == 1
        assert payload["data"]["total"] == 1
        assert payload["data"]["items"][0]["shifu_bid"] == "course-live"

    def test_entry_excludes_builtin_demo_titles_when_config_missing(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)
        monkeypatch.setattr(
            "flaskr.service.shifu.demo_courses.get_dynamic_config",
            lambda _key, default=None: default,
            raising=False,
        )

        with app.app_context():
            self._seed_dashboard_course(
                shifu_bid="e867343eaab44488ad792ec54d8b82b5",
                title="AI 师傅教学引导",
                user_id="system",
            )
            self._seed_dashboard_course(
                shifu_bid="b5d7844387e940ed9480a6f945a6db6a",
                title="AI-Shifu Creation Guide",
                user_id="system",
            )
            self._seed_dashboard_course(
                shifu_bid="course-live",
                title="Live Course",
            )
            db.session.commit()

        resp = test_client.get("/api/dashboard/entry?page_index=1&page_size=20")
        payload = resp.get_json(force=True)

        assert resp.status_code == 200
        assert payload["code"] == 0
        assert payload["data"]["summary"]["course_count"] == 1
        assert payload["data"]["total"] == 1
        assert payload["data"]["items"][0]["shifu_bid"] == "course-live"

    def test_course_detail_returns_real_metrics(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        draft_created_at = datetime(2025, 1, 1, 8, 0, 0)
        published_created_at = datetime(2025, 2, 1, 9, 0, 0)
        recent_now = now_utc().replace(microsecond=0)
        old_activity = recent_now - timedelta(days=10)

        with app.app_context():
            self._seed_dashboard_user(
                user_bid="learner-1",
                nickname="Alice",
                email="alice@example.com",
            )
            self._seed_dashboard_user(
                user_bid="learner-2",
                nickname="Bob",
                mobile="13800138000",
            )
            self._seed_dashboard_user(
                user_bid="learner-3",
                nickname="Charlie",
                identify="charlie-id",
            )
            self._seed_dashboard_course(
                shifu_bid="course-detail",
                title="Detail Course",
                created_at=draft_created_at,
                published_created_at=published_created_at,
            )
            self._seed_outline_item(
                shifu_bid="course-detail",
                outline_item_bid="chapter-1",
                title="Chapter 1",
                position="1",
            )
            self._seed_outline_item(
                shifu_bid="course-detail",
                outline_item_bid="lesson-1",
                title="Lesson 1",
                parent_bid="chapter-1",
                position="1.1",
            )
            self._seed_outline_item(
                shifu_bid="course-detail",
                outline_item_bid="lesson-2",
                title="Lesson 2",
                parent_bid="chapter-1",
                position="1.2",
            )
            self._seed_outline_item(
                shifu_bid="course-detail",
                outline_item_bid="chapter-2",
                title="Chapter 2",
                position="2",
            )
            self._seed_outline_item(
                shifu_bid="course-detail",
                outline_item_bid="lesson-3",
                title="Lesson 3",
                parent_bid="chapter-2",
                position="2.1",
            )

            db.session.add_all(
                [
                    make_progress_record(
                        progress_record_bid="detail-progress-u1-l1",
                        shifu_bid="course-detail",
                        outline_item_bid="lesson-1",
                        user_bid="learner-1",
                        status=LEARN_STATUS_COMPLETED,
                        created_at=recent_now - timedelta(hours=2),
                        updated_at=recent_now - timedelta(hours=1, minutes=30),
                    ),
                    make_progress_record(
                        progress_record_bid="detail-progress-u1-l2",
                        shifu_bid="course-detail",
                        outline_item_bid="lesson-2",
                        user_bid="learner-1",
                        status=LEARN_STATUS_COMPLETED,
                        created_at=recent_now - timedelta(hours=1, minutes=50),
                        updated_at=recent_now - timedelta(hours=1),
                    ),
                    make_progress_record(
                        progress_record_bid="detail-progress-u1-l3",
                        shifu_bid="course-detail",
                        outline_item_bid="lesson-3",
                        user_bid="learner-1",
                        status=LEARN_STATUS_COMPLETED,
                        created_at=recent_now - timedelta(hours=1, minutes=40),
                        updated_at=recent_now - timedelta(minutes=30),
                    ),
                    make_progress_record(
                        progress_record_bid="detail-progress-u2-l1",
                        shifu_bid="course-detail",
                        outline_item_bid="lesson-1",
                        user_bid="learner-2",
                        status=LEARN_STATUS_COMPLETED,
                        created_at=old_activity - timedelta(minutes=25),
                        updated_at=old_activity - timedelta(minutes=5),
                    ),
                    make_progress_record(
                        progress_record_bid="detail-progress-u2-l2",
                        shifu_bid="course-detail",
                        outline_item_bid="lesson-2",
                        user_bid="learner-2",
                        status=LEARN_STATUS_IN_PROGRESS,
                        created_at=old_activity - timedelta(minutes=20),
                        updated_at=old_activity,
                    ),
                ]
            )
            db.session.add_all(
                [
                    Order(
                        order_bid="detail-order-1",
                        shifu_bid="course-detail",
                        user_bid="learner-1",
                        paid_price="10.00",
                        status=ORDER_STATUS_SUCCESS,
                        deleted=0,
                        created_at=recent_now,
                        updated_at=recent_now,
                    ),
                    Order(
                        order_bid="detail-order-2",
                        shifu_bid="course-detail",
                        user_bid="learner-2",
                        paid_price="20.00",
                        status=ORDER_STATUS_SUCCESS,
                        deleted=0,
                        created_at=recent_now,
                        updated_at=recent_now,
                    ),
                    Order(
                        order_bid="detail-order-3",
                        shifu_bid="course-detail",
                        user_bid="learner-3",
                        payment_channel="manual",
                        paid_price="30.00",
                        status=ORDER_STATUS_SUCCESS,
                        deleted=0,
                        created_at=recent_now,
                        updated_at=recent_now,
                    ),
                ]
            )
            db.session.add_all(
                [
                    make_generated_block(
                        generated_block_bid="detail-ask-1",
                        progress_record_bid="detail-progress-u1-l1",
                        user_bid="learner-1",
                        outline_item_bid="lesson-1",
                        shifu_bid="course-detail",
                        type=BLOCK_TYPE_MDASK_VALUE,
                        role=ROLE_STUDENT,
                        generated_content="Question 1",
                        position=1,
                        status=1,
                        created_at=recent_now,
                        updated_at=recent_now,
                    ),
                    make_generated_block(
                        generated_block_bid="detail-ask-2",
                        progress_record_bid="detail-progress-u1-l2",
                        user_bid="learner-1",
                        outline_item_bid="lesson-2",
                        shifu_bid="course-detail",
                        type=BLOCK_TYPE_MDASK_VALUE,
                        role=ROLE_STUDENT,
                        generated_content="Question 2",
                        position=2,
                        status=1,
                        created_at=recent_now,
                        updated_at=recent_now,
                    ),
                    make_generated_block(
                        generated_block_bid="detail-ask-3",
                        progress_record_bid="detail-progress-u2-l1",
                        user_bid="learner-2",
                        outline_item_bid="lesson-1",
                        shifu_bid="course-detail",
                        type=BLOCK_TYPE_MDASK_VALUE,
                        role=ROLE_STUDENT,
                        generated_content="Question 3",
                        position=3,
                        status=1,
                        created_at=recent_now,
                        updated_at=recent_now,
                    ),
                    make_generated_block(
                        generated_block_bid="detail-ignore-teacher",
                        progress_record_bid="detail-progress-u2-l1",
                        user_bid="learner-2",
                        outline_item_bid="lesson-1",
                        shifu_bid="course-detail",
                        type=BLOCK_TYPE_MDASK_VALUE,
                        role=ROLE_TEACHER,
                        generated_content="Ignore",
                        position=4,
                        status=1,
                        created_at=recent_now,
                        updated_at=recent_now,
                    ),
                    make_generated_block(
                        generated_block_bid="detail-ignore-type",
                        progress_record_bid="detail-progress-u2-l2",
                        user_bid="learner-2",
                        outline_item_bid="lesson-2",
                        shifu_bid="course-detail",
                        type=BLOCK_TYPE_CONTENT_VALUE,
                        role=ROLE_STUDENT,
                        generated_content="Ignore",
                        position=5,
                        status=1,
                        created_at=recent_now,
                        updated_at=recent_now,
                    ),
                ]
            )
            db.session.add_all(
                [
                    LearnLessonFeedback(
                        bid="detail-feedback-1",
                        lesson_feedback_bid="detail-feedback-1",
                        shifu_bid="course-detail",
                        outline_item_bid="lesson-1",
                        progress_record_bid="detail-progress-u1-l1",
                        user_bid="learner-1",
                        score=5,
                        comment="Clear explanation",
                        mode="read",
                        created_at=recent_now - timedelta(minutes=15),
                        updated_at=recent_now - timedelta(minutes=10),
                    ),
                    LearnLessonFeedback(
                        bid="detail-feedback-2",
                        lesson_feedback_bid="detail-feedback-2",
                        shifu_bid="course-detail",
                        outline_item_bid="lesson-2",
                        progress_record_bid="detail-progress-u2-l2",
                        user_bid="learner-2",
                        score=3,
                        comment="",
                        mode="listen",
                        created_at=recent_now - timedelta(minutes=8),
                        updated_at=recent_now - timedelta(minutes=5),
                    ),
                ]
            )
            db.session.add_all(
                [
                    BillUsageRecord(
                        usage_bid="detail-usage-read-recent",
                        user_bid="learner-1",
                        shifu_bid="course-detail",
                        outline_item_bid="lesson-1",
                        progress_record_bid="detail-progress-u1-l1",
                        usage_type=BILL_USAGE_TYPE_LLM,
                        record_level=0,
                        usage_scene=BILL_USAGE_SCENE_PROD,
                        billable=1,
                        status=0,
                        extra={"learning_mode": "read"},
                        created_at=recent_now - timedelta(days=1),
                        updated_at=recent_now - timedelta(days=1),
                    ),
                    BillUsageRecord(
                        usage_bid="detail-usage-read-old",
                        user_bid="learner-2",
                        shifu_bid="course-detail",
                        outline_item_bid="lesson-2",
                        progress_record_bid="detail-progress-u2-l2",
                        usage_type=BILL_USAGE_TYPE_LLM,
                        record_level=0,
                        usage_scene=BILL_USAGE_SCENE_PROD,
                        billable=1,
                        status=0,
                        extra={},
                        created_at=old_activity,
                        updated_at=old_activity,
                    ),
                    BillUsageRecord(
                        usage_bid="detail-usage-listen",
                        user_bid="learner-1",
                        shifu_bid="course-detail",
                        outline_item_bid="lesson-3",
                        progress_record_bid="detail-progress-u1-l3",
                        usage_type=BILL_USAGE_TYPE_TTS,
                        record_level=0,
                        usage_scene=BILL_USAGE_SCENE_PROD,
                        billable=1,
                        status=0,
                        extra={},
                        created_at=recent_now - timedelta(days=2),
                        updated_at=recent_now - timedelta(days=2),
                    ),
                    BillUsageRecord(
                        usage_bid="detail-usage-classroom",
                        user_bid="learner-3",
                        shifu_bid="course-detail",
                        outline_item_bid="lesson-1",
                        progress_record_bid="",
                        usage_type=BILL_USAGE_TYPE_LLM,
                        record_level=0,
                        usage_scene=BILL_USAGE_SCENE_PROD,
                        billable=1,
                        status=0,
                        extra={"learning_mode": "classroom"},
                        created_at=recent_now - timedelta(days=3),
                        updated_at=recent_now - timedelta(days=3),
                    ),
                    BillUsageRecord(
                        usage_bid="detail-usage-debug-ignore",
                        user_bid="learner-1",
                        shifu_bid="course-detail",
                        outline_item_bid="lesson-1",
                        progress_record_bid="detail-progress-u1-l1",
                        usage_type=BILL_USAGE_TYPE_LLM,
                        record_level=0,
                        usage_scene=BILL_USAGE_SCENE_DEBUG,
                        billable=1,
                        status=0,
                        extra={"learning_mode": "read"},
                        created_at=recent_now,
                        updated_at=recent_now,
                    ),
                ]
            )
            db.session.add_all(
                [
                    CreditLedgerEntry(
                        ledger_bid="detail-ledger-read-recent",
                        creator_bid="teacher-1",
                        wallet_bid="wallet-1",
                        wallet_bucket_bid="bucket-1",
                        entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
                        source_type=CREDIT_SOURCE_TYPE_USAGE,
                        source_bid="detail-usage-read-recent",
                        idempotency_key="detail-ledger-read-recent",
                        amount="-70.00",
                        balance_after="0",
                        created_at=recent_now - timedelta(days=1),
                        updated_at=recent_now - timedelta(days=1),
                    ),
                    CreditLedgerEntry(
                        ledger_bid="detail-ledger-read-old",
                        creator_bid="teacher-1",
                        wallet_bid="wallet-1",
                        wallet_bucket_bid="bucket-1",
                        entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
                        source_type=CREDIT_SOURCE_TYPE_USAGE,
                        source_bid="detail-usage-read-old",
                        idempotency_key="detail-ledger-read-old",
                        amount="-30.00",
                        balance_after="0",
                        created_at=old_activity,
                        updated_at=old_activity,
                    ),
                    CreditLedgerEntry(
                        ledger_bid="detail-ledger-listen",
                        creator_bid="teacher-1",
                        wallet_bid="wallet-1",
                        wallet_bucket_bid="bucket-1",
                        entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
                        source_type=CREDIT_SOURCE_TYPE_USAGE,
                        source_bid="detail-usage-listen",
                        idempotency_key="detail-ledger-listen",
                        amount="-21.00",
                        balance_after="0",
                        created_at=recent_now - timedelta(days=2),
                        updated_at=recent_now - timedelta(days=2),
                    ),
                    CreditLedgerEntry(
                        ledger_bid="detail-ledger-classroom",
                        creator_bid="teacher-1",
                        wallet_bid="wallet-1",
                        wallet_bucket_bid="bucket-1",
                        entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
                        source_type=CREDIT_SOURCE_TYPE_USAGE,
                        source_bid="detail-usage-classroom",
                        idempotency_key="detail-ledger-classroom",
                        amount="-14.00",
                        balance_after="0",
                        created_at=recent_now - timedelta(days=3),
                        updated_at=recent_now - timedelta(days=3),
                    ),
                    CreditLedgerEntry(
                        ledger_bid="detail-ledger-debug-ignore",
                        creator_bid="teacher-1",
                        wallet_bid="wallet-1",
                        wallet_bucket_bid="bucket-1",
                        entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
                        source_type=CREDIT_SOURCE_TYPE_USAGE,
                        source_bid="detail-usage-debug-ignore",
                        idempotency_key="detail-ledger-debug-ignore",
                        amount="-999.00",
                        balance_after="0",
                        created_at=recent_now,
                        updated_at=recent_now,
                    ),
                ]
            )
            db.session.commit()

        detail_resp = test_client.get("/api/dashboard/shifus/course-detail/detail")
        detail_payload = detail_resp.get_json(force=True)
        learners_resp = test_client.get("/api/dashboard/shifus/course-detail/learners")
        learners_payload = learners_resp.get_json(force=True)

        assert detail_resp.status_code == 200
        assert detail_payload["code"] == 0
        assert detail_payload["data"]["basic_info"] == {
            "shifu_bid": "course-detail",
            "course_name": "Detail Course",
            "course_status": "published",
            "created_at": "2025-01-01T08:00:00Z",
            "chapter_count": 3,
            "learner_count": 3,
        }
        assert detail_payload["data"]["metrics"] == {
            "order_count": 3,
            "order_amount": "60.00",
            "learning_learner_count": 1,
            "completed_learner_count": 1,
            "completion_rate": "33.33",
            "total_follow_up_count": 3,
            "rating_score": "4.0",
        }
        assert detail_payload["data"]["learning_mode_metrics"] == [
            {
                "mode": "read",
                "participant_count": 2,
                "consumed_credits": "100.00",
                "consumption_speed": "10.00",
                "average_consumed_credits": "50.00",
            },
            {
                "mode": "listen",
                "participant_count": 1,
                "consumed_credits": "21.00",
                "consumption_speed": "3.00",
                "average_consumed_credits": "21.00",
            },
            {
                "mode": "classroom",
                "participant_count": 1,
                "consumed_credits": "14.00",
                "consumption_speed": "2.00",
                "average_consumed_credits": "14.00",
            },
        ]
        assert "learners" not in detail_payload["data"]

        assert learners_resp.status_code == 200
        assert learners_payload["code"] == 0
        assert learners_payload["data"]["page"] == 1
        assert learners_payload["data"]["page_size"] == 20
        assert learners_payload["data"]["page_count"] == 1
        assert learners_payload["data"]["total"] == 3
        assert [item["user_bid"] for item in learners_payload["data"]["items"]] == [
            "learner-1",
            "learner-2",
            "learner-3",
        ]
        assert learners_payload["data"]["items"][0]["email"] == "alice@example.com"
        assert learners_payload["data"]["items"][0]["nickname"] == "Alice"
        assert learners_payload["data"]["items"][0]["learned_lesson_count"] == 3
        assert learners_payload["data"]["items"][0]["learning_status"] == "completed"
        assert learners_payload["data"]["items"][0]["follow_up_count"] == 2
        assert learners_payload["data"]["items"][1]["mobile"] == "13800138000"
        assert learners_payload["data"]["items"][1]["learning_status"] == "learning"
        assert learners_payload["data"]["items"][2]["nickname"] == "Charlie"
        assert learners_payload["data"]["items"][2]["learning_status"] == "not_started"
        assert learners_payload["data"]["items"][0]["last_learning_at"] == (
            recent_now - timedelta(minutes=30)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        assert learners_payload["data"]["items"][0]["joined_at"] == (
            recent_now - timedelta(hours=2)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        assert learners_payload["data"]["items"][1]["last_learning_at"] == (
            old_activity
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        assert learners_payload["data"]["items"][1]["joined_at"] == (
            old_activity - timedelta(minutes=25)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        assert learners_payload["data"]["items"][2]["last_learning_at"] is None

    def test_course_learners_supports_search_and_pagination(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        now = datetime(2026, 4, 10, 12, 0, 0)
        with app.app_context():
            self._seed_dashboard_user(
                user_bid="learner-alpha",
                nickname="Alpha",
                mobile="13800138000",
            )
            self._seed_dashboard_user(
                user_bid="learner-beta",
                nickname="Beta",
                email="beta@example.com",
            )
            self._seed_dashboard_user(
                user_bid="learner-gamma",
                nickname="Gamma",
                email="gamma@example.com",
            )
            self._seed_dashboard_course(
                shifu_bid="course-learner-list",
                title="Learner List Course",
                created_at=now - timedelta(days=5),
                published_created_at=now - timedelta(days=4),
            )
            self._seed_outline_item(
                shifu_bid="course-learner-list",
                outline_item_bid="chapter-1",
                title="Chapter 1",
                position="1",
            )
            self._seed_outline_item(
                shifu_bid="course-learner-list",
                outline_item_bid="lesson-1",
                title="Lesson 1",
                parent_bid="chapter-1",
                position="1.1",
            )
            db.session.add_all(
                [
                    make_progress_record(
                        progress_record_bid="alpha-progress",
                        shifu_bid="course-learner-list",
                        outline_item_bid="lesson-1",
                        user_bid="learner-alpha",
                        status=LEARN_STATUS_COMPLETED,
                        created_at=now - timedelta(days=2),
                        updated_at=now - timedelta(days=1),
                    ),
                    make_progress_record(
                        progress_record_bid="beta-progress",
                        shifu_bid="course-learner-list",
                        outline_item_bid="lesson-1",
                        user_bid="learner-beta",
                        status=LEARN_STATUS_IN_PROGRESS,
                        created_at=now - timedelta(days=3),
                        updated_at=now - timedelta(days=2),
                    ),
                ]
            )
            db.session.add(
                Order(
                    order_bid="gamma-order",
                    shifu_bid="course-learner-list",
                    user_bid="learner-gamma",
                    payment_channel="manual",
                    paid_price="20.00",
                    status=ORDER_STATUS_SUCCESS,
                    deleted=0,
                    created_at=now - timedelta(days=4),
                    updated_at=now - timedelta(days=4),
                )
            )
            db.session.commit()

        resp = test_client.get(
            "/api/dashboard/shifus/course-learner-list/learners?page_index=2&page_size=1"
        )
        payload = resp.get_json(force=True)

        assert resp.status_code == 200
        assert payload["code"] == 0
        assert payload["data"]["page"] == 2
        assert payload["data"]["page_size"] == 1
        assert payload["data"]["page_count"] == 3
        assert payload["data"]["total"] == 3
        assert payload["data"]["items"][0]["user_bid"] == "learner-beta"

        search_resp = test_client.get(
            "/api/dashboard/shifus/course-learner-list/learners?keyword=beta@example.com"
        )
        search_payload = search_resp.get_json(force=True)

        assert search_resp.status_code == 200
        assert search_payload["code"] == 0
        assert search_payload["data"]["total"] == 1
        assert search_payload["data"]["items"][0]["user_bid"] == "learner-beta"
        assert search_payload["data"]["items"][0]["email"] == "beta@example.com"

        phone_partial_resp = test_client.get(
            "/api/dashboard/shifus/course-learner-list/learners?keyword=1380013"
        )
        phone_partial_payload = phone_partial_resp.get_json(force=True)

        assert phone_partial_resp.status_code == 200
        assert phone_partial_payload["code"] == 0
        assert phone_partial_payload["data"]["total"] == 0

        filtered_resp = test_client.get(
            "/api/dashboard/shifus/course-learner-list/learners"
            "?keyword=Alpha"
            "&learning_status=completed"
            "&last_learning_start_time=2026-04-09"
            "&last_learning_end_time=2026-04-09"
        )
        filtered_payload = filtered_resp.get_json(force=True)

        assert filtered_resp.status_code == 200
        assert filtered_payload["code"] == 0
        assert filtered_payload["data"]["total"] == 1
        assert filtered_payload["data"]["items"][0]["user_bid"] == "learner-alpha"

        clamped_resp = test_client.get(
            "/api/dashboard/shifus/course-learner-list/learners?page_index=99&page_size=2"
        )
        clamped_payload = clamped_resp.get_json(force=True)

        assert clamped_resp.status_code == 200
        assert clamped_payload["code"] == 0
        assert clamped_payload["data"]["page"] == 2
        assert clamped_payload["data"]["page_count"] == 2
        assert [item["user_bid"] for item in clamped_payload["data"]["items"]] == [
            "learner-gamma"
        ]

    @pytest.mark.parametrize(
        ("query_string", "expected_param"),
        [
            ("last_learning_start_time=invalid-date", "last_learning_start_time"),
            ("last_learning_end_time=invalid-date", "last_learning_end_time"),
            (
                "last_learning_start_time=2026-04-10&last_learning_end_time=2026-04-09",
                "last_learning_start_time/last_learning_end_time",
            ),
        ],
    )
    def test_course_learners_rejects_invalid_learner_date_filters(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
        query_string: object,
        expected_param: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        with app.app_context():
            self._seed_dashboard_course(
                shifu_bid="course-detail-invalid-date",
                title="Detail Invalid Date Course",
            )
            db.session.commit()

        response = test_client.get(
            f"/api/dashboard/shifus/course-detail-invalid-date/learners?{query_string}"
        )
        payload = response.get_json(force=True)

        assert response.status_code == 200
        assert payload["message"] == f"Params Error {expected_param}"

    @pytest.mark.parametrize(
        ("path", "expected_param"),
        [
            ("/api/dashboard/entry?page_index=invalid&page_size=20", "page_index"),
            ("/api/dashboard/entry?page_index=1&page_size=invalid", "page_size"),
            (
                "/api/dashboard/shifus/course-pagination-check/learners"
                "?page_index=invalid&page_size=20",
                "page_index",
            ),
            (
                "/api/dashboard/shifus/course-pagination-check/learners"
                "?page_index=1&page_size=invalid",
                "page_size",
            ),
            (
                "/api/dashboard/shifus/course-pagination-check/asks"
                "?page_index=invalid&page_size=20",
                "page_index",
            ),
            (
                "/api/dashboard/shifus/course-pagination-check/asks"
                "?page_index=1&page_size=invalid",
                "page_size",
            ),
            (
                "/api/dashboard/shifus/course-pagination-check/ratings"
                "?page_index=invalid&page_size=20",
                "page_index",
            ),
            (
                "/api/dashboard/shifus/course-pagination-check/ratings"
                "?page_index=1&page_size=invalid",
                "page_size",
            ),
        ],
    )
    def test_paginated_routes_reject_invalid_pagination_args(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
        path: object,
        expected_param: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        with app.app_context():
            self._seed_dashboard_course(
                shifu_bid="course-pagination-check",
                title="Pagination Check Course",
            )
            db.session.commit()

        response = test_client.get(path)
        payload = response.get_json(force=True)

        assert response.status_code == 200
        assert payload["message"] == f"Params Error {expected_param}"

    def test_course_ratings_returns_summary_and_filters(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        with app.app_context():
            self._seed_dashboard_user(
                user_bid="rating-learner-1",
                nickname="Alice",
                email="alice@example.com",
            )
            self._seed_dashboard_user(
                user_bid="rating-learner-2",
                nickname="Bob",
                mobile="13800138000",
            )
            self._seed_dashboard_course(
                shifu_bid="course-ratings",
                title="Ratings Course",
            )
            self._seed_outline_item(
                shifu_bid="course-ratings",
                outline_item_bid="chapter-1",
                title="Warm Up",
                position="1",
            )
            self._seed_outline_item(
                shifu_bid="course-ratings",
                outline_item_bid="lesson-1",
                title="Lesson Alpha",
                parent_bid="chapter-1",
                position="1.1",
            )
            self._seed_outline_item(
                shifu_bid="course-ratings",
                outline_item_bid="chapter-2",
                title="Deep Dive",
                position="2",
            )
            self._seed_outline_item(
                shifu_bid="course-ratings",
                outline_item_bid="lesson-2",
                title="Lesson Beta",
                parent_bid="chapter-2",
                position="2.1",
            )
            db.session.add_all(
                [
                    LearnLessonFeedback(
                        bid="rating-feedback-1",
                        lesson_feedback_bid="rating-feedback-1",
                        shifu_bid="course-ratings",
                        outline_item_bid="lesson-1",
                        progress_record_bid="rating-progress-1",
                        user_bid="rating-learner-1",
                        score=5,
                        comment="Very clear",
                        mode="read",
                        created_at=datetime(2026, 4, 4, 10, 0, 0),
                        updated_at=datetime(2026, 4, 4, 10, 3, 0),
                    ),
                    LearnLessonFeedback(
                        bid="rating-feedback-2",
                        lesson_feedback_bid="rating-feedback-2",
                        shifu_bid="course-ratings",
                        outline_item_bid="lesson-2",
                        progress_record_bid="rating-progress-2",
                        user_bid="rating-learner-2",
                        score=3,
                        comment="Needs more examples",
                        mode="listen",
                        created_at=datetime(2026, 4, 5, 11, 0, 0),
                        updated_at=datetime(2026, 4, 5, 11, 2, 0),
                    ),
                    LearnLessonFeedback(
                        bid="rating-feedback-3",
                        lesson_feedback_bid="rating-feedback-3",
                        shifu_bid="course-ratings",
                        outline_item_bid="lesson-2",
                        progress_record_bid="rating-progress-3",
                        user_bid="rating-learner-1",
                        score=4,
                        comment="",
                        mode="read",
                        created_at=datetime(2026, 4, 6, 9, 0, 0),
                        updated_at=datetime(2026, 4, 6, 9, 5, 0),
                    ),
                ]
            )
            db.session.commit()

        response = test_client.get(
            "/api/dashboard/shifus/course-ratings/ratings?timezone=Asia/Shanghai"
        )
        payload = response.get_json(force=True)

        assert response.status_code == 200
        assert payload["code"] == 0
        assert payload["data"]["summary"] == {
            "average_score": "4.0",
            "rating_count": 3,
            "user_count": 2,
            "latest_rated_at": "2026-04-06T09:05:00Z",
        }
        assert [item["lesson_feedback_bid"] for item in payload["data"]["items"]] == [
            "rating-feedback-3",
            "rating-feedback-2",
            "rating-feedback-1",
        ]
        assert payload["data"]["items"][0]["rated_at"] == "2026-04-06T09:05:00Z"
        assert payload["data"]["items"][1]["chapter_title"] == "Deep Dive"
        assert payload["data"]["items"][1]["lesson_title"] == "Lesson Beta"

        filtered_response = test_client.get(
            "/api/dashboard/shifus/course-ratings/ratings"
            "?keyword=13800138000&chapter_keyword=Deep Dive"
            "&score=3&has_comment=true&start_time=2026-04-05&end_time=2026-04-05"
        )
        filtered_payload = filtered_response.get_json(force=True)

        assert filtered_response.status_code == 200
        assert filtered_payload["code"] == 0
        assert filtered_payload["data"]["summary"] == {
            "average_score": "4.0",
            "rating_count": 3,
            "user_count": 2,
            "latest_rated_at": "2026-04-06T09:05:00Z",
        }
        assert filtered_payload["data"]["items"][0]["lesson_feedback_bid"] == (
            "rating-feedback-2"
        )

        email_response = test_client.get(
            "/api/dashboard/shifus/course-ratings/ratings?keyword=alice@example.com"
        )
        email_payload = email_response.get_json(force=True)

        assert email_response.status_code == 200
        assert email_payload["code"] == 0
        assert email_payload["data"]["total"] == 2

        clamped_response = test_client.get(
            "/api/dashboard/shifus/course-ratings/ratings?page_index=99&page_size=2"
        )
        clamped_payload = clamped_response.get_json(force=True)

        assert clamped_response.status_code == 200
        assert clamped_payload["code"] == 0
        assert clamped_payload["data"]["page"] == 2
        assert clamped_payload["data"]["page_count"] == 2
        assert [
            item["lesson_feedback_bid"] for item in clamped_payload["data"]["items"]
        ] == ["rating-feedback-1"]

    @pytest.mark.parametrize(
        ("query_string", "expected_param"),
        [
            ("score=999", "score"),
            ("has_comment=not_bool", "has_comment"),
            ("start_time=invalid-date", "start_time"),
            ("end_time=invalid-date", "end_time"),
            ("start_time=2026-04-06&end_time=2026-04-05", "start_time/end_time"),
        ],
    )
    def test_course_ratings_reject_invalid_filters(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
        query_string: object,
        expected_param: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        with app.app_context():
            self._seed_dashboard_course(
                shifu_bid="course-ratings-invalid",
                title="Ratings Invalid Course",
            )
            db.session.commit()

        response = test_client.get(
            f"/api/dashboard/shifus/course-ratings-invalid/ratings?{query_string}",
        )
        payload = response.get_json(force=True)

        assert response.status_code == 200
        assert payload["message"] == f"Params Error {expected_param}"

    @pytest.mark.parametrize("path", ["asks", "follow-ups"])
    @pytest.mark.parametrize("suffix", ["", "/ask-1/detail"])
    def test_course_asks_require_course_access(
        self,
        monkeypatch: pytest.MonkeyPatch,
        test_client: object,
        app: object,
        path: str,
        suffix: str,
    ) -> None:
        self._mock_request_user(monkeypatch, user_id="teacher-2")
        with app.app_context():
            self._seed_dashboard_course(shifu_bid="private-course", title="Private")
            db.session.commit()

        response = test_client.get(
            f"/api/dashboard/shifus/private-course/{path}{suffix}"
        )
        assert response.status_code == 200
        assert response.get_json()["code"] == 4008

    def test_course_asks_routes_return_creator_facing_data(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        now = now_utc().replace(microsecond=0)
        with app.app_context():
            self._seed_dashboard_user(
                user_bid="learner-ask-1",
                nickname="Alice",
                mobile="13800138000",
            )
            self._seed_dashboard_course(
                shifu_bid="course-asks",
                title="Ask Course",
            )
            self._seed_outline_item(
                shifu_bid="course-asks",
                outline_item_bid="chapter-1",
                title="Chapter 1",
                position="1",
            )
            self._seed_outline_item(
                shifu_bid="course-asks",
                outline_item_bid="lesson-1",
                title="Lesson 1",
                parent_bid="chapter-1",
                position="1.1",
            )
            db.session.add(
                make_progress_record(
                    progress_record_bid="ask-progress-1",
                    shifu_bid="course-asks",
                    outline_item_bid="lesson-1",
                    user_bid="learner-ask-1",
                    status=LEARN_STATUS_IN_PROGRESS,
                    created_at=now - timedelta(days=1),
                    updated_at=now,
                )
            )
            db.session.add_all(
                [
                    make_generated_block(
                        generated_block_bid="ask-source-1",
                        progress_record_bid="ask-progress-1",
                        user_bid="learner-ask-1",
                        outline_item_bid="lesson-1",
                        shifu_bid="course-asks",
                        type=BLOCK_TYPE_MDCONTENT_VALUE,
                        role=ROLE_TEACHER,
                        generated_content="Start by reviewing the lesson objective.",
                        position=1,
                        status=1,
                        created_at=now - timedelta(hours=2, minutes=5),
                        updated_at=now - timedelta(hours=2, minutes=5),
                    ),
                    make_generated_block(
                        generated_block_bid="ask-1",
                        progress_record_bid="ask-progress-1",
                        user_bid="learner-ask-1",
                        outline_item_bid="lesson-1",
                        shifu_bid="course-asks",
                        type=BLOCK_TYPE_MDASK_VALUE,
                        role=ROLE_STUDENT,
                        generated_content="How should I start lesson 1?",
                        position=1,
                        status=1,
                        created_at=now - timedelta(hours=2),
                        updated_at=now - timedelta(hours=2),
                    ),
                    make_generated_block(
                        generated_block_bid="ask-answer-1",
                        progress_record_bid="ask-progress-1",
                        user_bid="learner-ask-1",
                        outline_item_bid="lesson-1",
                        shifu_bid="course-asks",
                        type=BLOCK_TYPE_MDCONTENT_VALUE,
                        role=ROLE_TEACHER,
                        generated_content="Start with the first exercise.",
                        position=1,
                        status=1,
                        created_at=now - timedelta(hours=1, minutes=55),
                        updated_at=now - timedelta(hours=1, minutes=55),
                    ),
                    make_generated_block(
                        generated_block_bid="ask-2",
                        progress_record_bid="ask-progress-1",
                        user_bid="learner-ask-1",
                        outline_item_bid="lesson-1",
                        shifu_bid="course-asks",
                        type=BLOCK_TYPE_MDASK_VALUE,
                        role=ROLE_STUDENT,
                        generated_content="What if I still do not understand?",
                        position=2,
                        status=1,
                        created_at=now - timedelta(hours=1),
                        updated_at=now - timedelta(hours=1),
                    ),
                    make_generated_block(
                        generated_block_bid="ask-answer-2",
                        progress_record_bid="ask-progress-1",
                        user_bid="learner-ask-1",
                        outline_item_bid="lesson-1",
                        shifu_bid="course-asks",
                        type=BLOCK_TYPE_MDCONTENT_VALUE,
                        role=ROLE_TEACHER,
                        generated_content="Review the worked example once more.",
                        position=2,
                        status=1,
                        created_at=now - timedelta(minutes=55),
                        updated_at=now - timedelta(minutes=55),
                    ),
                ]
            )
            db.session.commit()

        list_resp = test_client.get(
            "/api/dashboard/shifus/course-asks/asks?timezone=Asia/Shanghai"
        )
        list_payload = list_resp.get_json(force=True)

        assert list_resp.status_code == 200
        assert list_payload["code"] == 0
        legacy_list = test_client.get(
            "/api/dashboard/shifus/course-asks/follow-ups?timezone=Asia/Shanghai"
        )
        assert legacy_list.get_json(force=True)["data"] == list_payload["data"]
        assert list_payload["data"]["summary"]["follow_up_count"] == 2
        assert list_payload["data"]["summary"]["user_count"] == 1
        assert list_payload["data"]["summary"]["lesson_count"] == 1
        assert list_payload["data"]["summary"]["latest_follow_up_at"] == (
            now - timedelta(hours=1)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        assert list_payload["data"]["items"][0]["generated_block_bid"] == "ask-2"
        assert list_payload["data"]["items"][0]["has_source_output"] is False
        assert list_payload["data"]["items"][0]["user_bid"] == "learner-ask-1"
        assert list_payload["data"]["items"][0]["mobile"] == "13800138000"
        assert list_payload["data"]["items"][0]["nickname"] == "Alice"
        assert list_payload["data"]["items"][0]["chapter_title"] == "Chapter 1"
        assert list_payload["data"]["items"][0]["lesson_title"] == "Lesson 1"
        assert list_payload["data"]["items"][0]["follow_up_content"] == (
            "What if I still do not understand?"
        )
        assert list_payload["data"]["items"][0]["turn_index"] == 2
        assert list_payload["data"]["items"][0]["created_at"] == (
            now - timedelta(hours=1)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        assert list_payload["data"]["items"][1]["generated_block_bid"] == "ask-1"
        assert list_payload["data"]["items"][1]["has_source_output"] is True

        filtered_list_resp = test_client.get(
            "/api/dashboard/shifus/course-asks/asks?user_bid=learner-ask-1"
        )
        filtered_list_payload = filtered_list_resp.get_json(force=True)

        assert filtered_list_resp.status_code == 200
        assert filtered_list_payload["code"] == 0
        assert filtered_list_payload["data"]["summary"]["follow_up_count"] == 2
        assert filtered_list_payload["data"]["summary"]["user_count"] == 1
        assert filtered_list_payload["data"]["summary"]["lesson_count"] == 1
        assert filtered_list_payload["data"]["total"] == 2
        assert filtered_list_payload["data"]["items"][0]["user_bid"] == (
            "learner-ask-1"
        )

        resolved_list_resp = test_client.get(
            "/api/dashboard/shifus/course-asks/asks?source_status=resolved"
        )
        resolved_list_payload = resolved_list_resp.get_json(force=True)

        assert resolved_list_resp.status_code == 200
        assert resolved_list_payload["code"] == 0
        assert resolved_list_payload["data"]["total"] == 1
        assert resolved_list_payload["data"]["items"][0]["generated_block_bid"] == (
            "ask-1"
        )

        missing_list_resp = test_client.get(
            "/api/dashboard/shifus/course-asks/asks?source_status=missing"
        )
        missing_list_payload = missing_list_resp.get_json(force=True)

        assert missing_list_resp.status_code == 200
        assert missing_list_payload["code"] == 0
        assert missing_list_payload["data"]["total"] == 1
        assert missing_list_payload["data"]["items"][0]["generated_block_bid"] == (
            "ask-2"
        )

        detail_resp = test_client.get(
            "/api/dashboard/shifus/course-asks/asks/ask-1/detail?timezone=Asia/Shanghai"
        )
        detail_payload = detail_resp.get_json(force=True)

        assert detail_resp.status_code == 200
        assert detail_payload["code"] == 0
        legacy_detail = test_client.get(
            "/api/dashboard/shifus/course-asks/follow-ups/ask-1/detail"
            "?timezone=Asia/Shanghai"
        )
        assert legacy_detail.get_json(force=True)["data"] == detail_payload["data"]
        assert detail_payload["data"]["basic_info"]["user_bid"] == "learner-ask-1"
        assert detail_payload["data"]["basic_info"]["nickname"] == "Alice"
        assert detail_payload["data"]["basic_info"]["turn_index"] == 1
        assert detail_payload["data"]["current_record"]["follow_up_content"] == (
            "How should I start lesson 1?"
        )
        assert detail_payload["data"]["current_record"]["answer_content"] == (
            "Start with the first exercise."
        )
        assert detail_payload["data"]["basic_info"]["created_at"] == (
            now - timedelta(hours=2)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        assert detail_payload["data"]["timeline"][0]["role"] == "student"
        assert detail_payload["data"]["timeline"][0]["is_current"] is True
        assert detail_payload["data"]["timeline"][0]["created_at"] == (
            now - timedelta(hours=2)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        assert detail_payload["data"]["timeline"][1]["role"] == "teacher"
        assert detail_payload["data"]["timeline"][1]["is_current"] is True
        assert detail_payload["data"]["timeline"][1]["created_at"] == (
            now - timedelta(hours=1, minutes=55)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")

    def test_course_asks_clamps_page_index_to_last_page(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        now = now_utc().replace(microsecond=0)
        with app.app_context():
            self._seed_dashboard_user(
                user_bid="learner-ask-page",
                nickname="Paged Learner",
                mobile="13800138001",
            )
            self._seed_dashboard_course(
                shifu_bid="course-asks-pages",
                title="Ask Paging Course",
            )
            self._seed_outline_item(
                shifu_bid="course-asks-pages",
                outline_item_bid="chapter-1",
                title="Chapter 1",
                position="1",
            )
            self._seed_outline_item(
                shifu_bid="course-asks-pages",
                outline_item_bid="lesson-1",
                title="Lesson 1",
                parent_bid="chapter-1",
                position="1.1",
            )
            db.session.add(
                make_progress_record(
                    progress_record_bid="ask-page-progress-1",
                    shifu_bid="course-asks-pages",
                    outline_item_bid="lesson-1",
                    user_bid="learner-ask-page",
                    status=LEARN_STATUS_IN_PROGRESS,
                    created_at=now - timedelta(days=1),
                    updated_at=now,
                )
            )
            db.session.add_all(
                [
                    make_generated_block(
                        generated_block_bid="ask-page-ask-1",
                        progress_record_bid="ask-page-progress-1",
                        user_bid="learner-ask-page",
                        outline_item_bid="lesson-1",
                        shifu_bid="course-asks-pages",
                        type=BLOCK_TYPE_MDASK_VALUE,
                        role=ROLE_STUDENT,
                        generated_content="First question",
                        position=1,
                        status=1,
                        created_at=now - timedelta(hours=2),
                        updated_at=now - timedelta(hours=2),
                    ),
                    make_generated_block(
                        generated_block_bid="ask-page-ask-2",
                        progress_record_bid="ask-page-progress-1",
                        user_bid="learner-ask-page",
                        outline_item_bid="lesson-1",
                        shifu_bid="course-asks-pages",
                        type=BLOCK_TYPE_MDASK_VALUE,
                        role=ROLE_STUDENT,
                        generated_content="Second question",
                        position=2,
                        status=1,
                        created_at=now - timedelta(hours=1),
                        updated_at=now - timedelta(hours=1),
                    ),
                ]
            )
            db.session.commit()

        response = test_client.get(
            "/api/dashboard/shifus/course-asks-pages/asks?page_index=99&page_size=1"
        )
        payload = response.get_json(force=True)

        assert response.status_code == 200
        assert payload["code"] == 0
        assert payload["data"]["page"] == 2
        assert payload["data"]["page_count"] == 2
        assert [item["generated_block_bid"] for item in payload["data"]["items"]] == [
            "ask-page-ask-1"
        ]

    @pytest.mark.parametrize(
        ("query_string", "expected_param"),
        [
            ("start_time=invalid-date", "start_time"),
            ("end_time=invalid-date", "end_time"),
            ("start_time=2026-04-06&end_time=2026-04-05", "start_time/end_time"),
        ],
    )
    def test_course_asks_reject_invalid_date_filters(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
        query_string: object,
        expected_param: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        with app.app_context():
            self._seed_dashboard_course(
                shifu_bid="course-asks-invalid-date",
                title="Ask Invalid Date Course",
            )
            db.session.commit()

        response = test_client.get(
            f"/api/dashboard/shifus/course-asks-invalid-date/asks?{query_string}"
        )
        payload = response.get_json(force=True)

        assert response.status_code == 200
        assert payload["message"] == f"Params Error {expected_param}"

    def test_course_asks_reject_invalid_source_status(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        with app.app_context():
            self._seed_dashboard_course(
                shifu_bid="course-asks-invalid-source",
                title="Ask Invalid Source Course",
            )
            db.session.commit()

        response = test_client.get(
            "/api/dashboard/shifus/course-asks-invalid-source/asks"
            "?source_status=invalid"
        )
        payload = response.get_json(force=True)

        assert response.status_code == 200
        assert payload["message"] == "Params Error source_status"

    def test_course_detail_emits_utc_created_at_ignoring_request_timezone(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        with app.app_context():
            created_at = datetime(2026, 3, 3, 0, 0, 0)
            self._seed_dashboard_course(
                shifu_bid="course-detail-tz",
                title="Detail TZ Course",
                created_at=created_at,
                published_created_at=created_at,
            )
            db.session.commit()

        resp = test_client.get(
            "/api/dashboard/shifus/course-detail-tz/detail?timezone=Asia/Shanghai"
        )
        payload = resp.get_json(force=True)

        assert resp.status_code == 200
        assert payload["code"] == 0
        assert payload["data"]["basic_info"]["created_at"] == "2026-03-03T00:00:00Z"
        assert "created_at_display" not in payload["data"]["basic_info"]

    def test_course_learners_emit_utc_timestamps_ignoring_request_timezone(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        joined_at = datetime(2026, 3, 4, 9, 15, 0)
        last_learning_at = datetime(2026, 3, 4, 10, 45, 0)
        with app.app_context():
            self._seed_dashboard_user(
                user_bid="course-detail-tz-learner",
                nickname="Timezone Learner",
                email="tz@example.com",
            )
            self._seed_dashboard_course(
                shifu_bid="course-detail-tz-learners",
                title="Detail TZ Learners Course",
            )
            self._seed_outline_item(
                shifu_bid="course-detail-tz-learners",
                outline_item_bid="tz-chapter-1",
                title="Chapter 1",
                position="1",
            )
            self._seed_outline_item(
                shifu_bid="course-detail-tz-learners",
                outline_item_bid="tz-lesson-1",
                title="Lesson 1",
                parent_bid="tz-chapter-1",
                position="1.1",
            )
            db.session.add(
                Order(
                    order_bid="course-detail-tz-order-1",
                    shifu_bid="course-detail-tz-learners",
                    user_bid="course-detail-tz-learner",
                    paid_price="10.00",
                    status=ORDER_STATUS_SUCCESS,
                    deleted=0,
                    created_at=joined_at,
                    updated_at=joined_at,
                )
            )
            db.session.add(
                make_progress_record(
                    progress_record_bid="course-detail-tz-progress-1",
                    shifu_bid="course-detail-tz-learners",
                    outline_item_bid="tz-lesson-1",
                    user_bid="course-detail-tz-learner",
                    status=LEARN_STATUS_IN_PROGRESS,
                    created_at=joined_at,
                    updated_at=last_learning_at,
                )
            )
            db.session.commit()

        response = test_client.get(
            "/api/dashboard/shifus/course-detail-tz-learners/learners"
            "?timezone=Asia/Shanghai"
        )
        payload = response.get_json(force=True)

        assert response.status_code == 200
        assert payload["code"] == 0
        assert payload["data"]["items"][0]["joined_at"] == "2026-03-04T09:15:00Z"
        assert payload["data"]["items"][0]["last_learning_at"] == "2026-03-04T10:45:00Z"
        assert "joined_at_display" not in payload["data"]["items"][0]

    def test_course_detail_counts_restudy_learners_as_completed(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        with app.app_context():
            self._seed_dashboard_course(
                shifu_bid="course-restudy",
                title="Restudy Course",
            )
            self._seed_outline_item(
                shifu_bid="course-restudy",
                outline_item_bid="chapter-1",
                title="Chapter 1",
                position="1",
            )
            self._seed_outline_item(
                shifu_bid="course-restudy",
                outline_item_bid="lesson-1",
                title="Lesson 1",
                parent_bid="chapter-1",
                position="1.1",
            )
            self._seed_outline_item(
                shifu_bid="course-restudy",
                outline_item_bid="lesson-2",
                title="Lesson 2",
                parent_bid="chapter-1",
                position="1.2",
            )

            now = now_utc()
            db.session.add_all(
                [
                    make_progress_record(
                        progress_record_bid="restudy-u1-l1-completed",
                        shifu_bid="course-restudy",
                        outline_item_bid="lesson-1",
                        user_bid="learner-1",
                        status=LEARN_STATUS_COMPLETED,
                        created_at=now - timedelta(hours=4),
                        updated_at=now - timedelta(hours=4),
                    ),
                    make_progress_record(
                        progress_record_bid="restudy-u1-l2-completed",
                        shifu_bid="course-restudy",
                        outline_item_bid="lesson-2",
                        user_bid="learner-1",
                        status=LEARN_STATUS_COMPLETED,
                        created_at=now - timedelta(hours=3),
                        updated_at=now - timedelta(hours=3),
                    ),
                    make_progress_record(
                        progress_record_bid="restudy-u2-l1-completed",
                        shifu_bid="course-restudy",
                        outline_item_bid="lesson-1",
                        user_bid="learner-2",
                        status=LEARN_STATUS_COMPLETED,
                        created_at=now - timedelta(hours=4),
                        updated_at=now - timedelta(hours=4),
                    ),
                    make_progress_record(
                        progress_record_bid="restudy-u2-l2-reset",
                        shifu_bid="course-restudy",
                        outline_item_bid="lesson-2",
                        user_bid="learner-2",
                        status=LEARN_STATUS_RESET,
                        created_at=now - timedelta(hours=2),
                        updated_at=now - timedelta(hours=2),
                    ),
                    make_progress_record(
                        progress_record_bid="restudy-u2-l2-restudy",
                        shifu_bid="course-restudy",
                        outline_item_bid="lesson-2",
                        user_bid="learner-2",
                        status=LEARN_STATUS_IN_PROGRESS,
                        created_at=now - timedelta(hours=1),
                        updated_at=now - timedelta(hours=1),
                    ),
                    make_progress_record(
                        progress_record_bid="restudy-u3-l1-completed",
                        shifu_bid="course-restudy",
                        outline_item_bid="lesson-1",
                        user_bid="learner-3",
                        status=LEARN_STATUS_COMPLETED,
                        created_at=now - timedelta(minutes=50),
                        updated_at=now - timedelta(minutes=50),
                    ),
                    make_progress_record(
                        progress_record_bid="restudy-u4-l1-in-progress",
                        shifu_bid="course-restudy",
                        outline_item_bid="lesson-1",
                        user_bid="learner-4",
                        status=LEARN_STATUS_IN_PROGRESS,
                        created_at=now - timedelta(minutes=40),
                        updated_at=now - timedelta(minutes=40),
                    ),
                    make_progress_record(
                        progress_record_bid="restudy-u4-l2-in-progress",
                        shifu_bid="course-restudy",
                        outline_item_bid="lesson-2",
                        user_bid="learner-4",
                        status=LEARN_STATUS_IN_PROGRESS,
                        created_at=now - timedelta(minutes=30),
                        updated_at=now - timedelta(minutes=30),
                    ),
                ]
            )
            db.session.commit()

        resp = test_client.get("/api/dashboard/shifus/course-restudy/detail")
        payload = resp.get_json(force=True)

        assert resp.status_code == 200
        assert payload["code"] == 0
        assert payload["data"]["basic_info"]["learner_count"] == 4
        assert payload["data"]["metrics"]["learning_learner_count"] == 2
        assert payload["data"]["metrics"]["completed_learner_count"] == 2
        assert payload["data"]["metrics"]["completion_rate"] == "50.00"

    def test_course_detail_rejects_non_owned_course(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)

        with app.app_context():
            self._seed_dashboard_course(
                shifu_bid="course-shared",
                title="Shared Course",
                user_id="another-teacher",
            )
            self._seed_shared_course_auth(shifu_bid="course-shared")
            db.session.commit()

        resp = test_client.get("/api/dashboard/shifus/course-shared/detail")
        payload = resp.get_json(force=True)

        assert resp.status_code == 200
        assert payload["code"] != 0
        assert payload["message"] == "Course not found"

    def test_course_detail_learning_mode_metrics_handles_split_and_unsettled_ledgers(
        self,
        monkeypatch: object,
        test_client: object,
        app: object,
    ) -> None:
        self._mock_request_user(monkeypatch)
        now = now_utc().replace(microsecond=0)
        old_time = now - timedelta(days=10)

        with app.app_context():
            self._seed_dashboard_course(
                shifu_bid="course-split-ledger",
                title="Split Ledger Course",
                user_id="teacher-1",
            )
            self._seed_dashboard_course(
                shifu_bid="course-unrelated",
                title="Unrelated Course",
                user_id="teacher-1",
            )
            db.session.add_all(
                [
                    BillUsageRecord(
                        usage_bid="split-usage-recent",
                        user_bid="learner-1",
                        shifu_bid="course-split-ledger",
                        outline_item_bid="lesson-1",
                        progress_record_bid="pr-1",
                        usage_type=BILL_USAGE_TYPE_LLM,
                        record_level=0,
                        usage_scene=BILL_USAGE_SCENE_PROD,
                        billable=1,
                        status=0,
                        extra={"learning_mode": "read"},
                        created_at=now - timedelta(days=1),
                        updated_at=now - timedelta(days=1),
                    ),
                    BillUsageRecord(
                        usage_bid="split-usage-old-unsettled",
                        user_bid="learner-2",
                        shifu_bid="course-split-ledger",
                        outline_item_bid="lesson-1",
                        progress_record_bid="pr-2",
                        usage_type=BILL_USAGE_TYPE_LLM,
                        record_level=0,
                        usage_scene=BILL_USAGE_SCENE_PROD,
                        billable=1,
                        status=0,
                        extra={"learning_mode": "read"},
                        created_at=old_time,
                        updated_at=old_time,
                    ),
                    BillUsageRecord(
                        usage_bid="unrelated-course-usage",
                        user_bid="learner-99",
                        shifu_bid="course-unrelated",
                        outline_item_bid="lesson-99",
                        progress_record_bid="pr-99",
                        usage_type=BILL_USAGE_TYPE_LLM,
                        record_level=0,
                        usage_scene=BILL_USAGE_SCENE_PROD,
                        billable=1,
                        status=0,
                        extra={"learning_mode": "read"},
                        created_at=now - timedelta(days=1),
                        updated_at=now - timedelta(days=1),
                    ),
                ]
            )
            db.session.add_all(
                [
                    # Two bucket deductions for the same usage must sum without
                    # double-counting the learner in participant_count.
                    CreditLedgerEntry(
                        ledger_bid="split-ledger-part-1",
                        creator_bid="teacher-1",
                        wallet_bid="wallet-1",
                        wallet_bucket_bid="bucket-1",
                        entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
                        source_type=CREDIT_SOURCE_TYPE_USAGE,
                        source_bid="split-usage-recent",
                        idempotency_key="split-ledger-part-1",
                        amount="-4.50",
                        balance_after="0",
                        created_at=now - timedelta(days=1),
                        updated_at=now - timedelta(days=1),
                    ),
                    CreditLedgerEntry(
                        ledger_bid="split-ledger-part-2",
                        creator_bid="teacher-1",
                        wallet_bid="wallet-1",
                        wallet_bucket_bid="bucket-2",
                        entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
                        source_type=CREDIT_SOURCE_TYPE_USAGE,
                        source_bid="split-usage-recent",
                        idempotency_key="split-ledger-part-2",
                        amount="-2.50",
                        balance_after="0",
                        created_at=now - timedelta(days=1),
                        updated_at=now - timedelta(days=1),
                    ),
                    # Soft-deleted, non-consume, and non-usage entries must be ignored.
                    CreditLedgerEntry(
                        ledger_bid="split-ledger-deleted",
                        creator_bid="teacher-1",
                        wallet_bid="wallet-1",
                        wallet_bucket_bid="bucket-1",
                        entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
                        source_type=CREDIT_SOURCE_TYPE_USAGE,
                        source_bid="split-usage-recent",
                        idempotency_key="split-ledger-deleted",
                        amount="-100.00",
                        balance_after="0",
                        deleted=1,
                        created_at=now - timedelta(days=1),
                        updated_at=now - timedelta(days=1),
                    ),
                    CreditLedgerEntry(
                        ledger_bid="split-ledger-non-consume",
                        creator_bid="teacher-1",
                        wallet_bid="wallet-1",
                        wallet_bucket_bid="bucket-1",
                        entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME + 1,
                        source_type=CREDIT_SOURCE_TYPE_USAGE,
                        source_bid="split-usage-recent",
                        idempotency_key="split-ledger-non-consume",
                        amount="50.00",
                        balance_after="0",
                        created_at=now - timedelta(days=1),
                        updated_at=now - timedelta(days=1),
                    ),
                    CreditLedgerEntry(
                        ledger_bid="unrelated-course-ledger",
                        creator_bid="teacher-1",
                        wallet_bid="wallet-1",
                        wallet_bucket_bid="bucket-1",
                        entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
                        source_type=CREDIT_SOURCE_TYPE_USAGE,
                        source_bid="unrelated-course-usage",
                        idempotency_key="unrelated-course-ledger",
                        amount="-500.00",
                        balance_after="0",
                        created_at=now - timedelta(days=1),
                        updated_at=now - timedelta(days=1),
                    ),
                ]
            )
            db.session.commit()

        resp = test_client.get("/api/dashboard/shifus/course-split-ledger/detail")
        payload = resp.get_json(force=True)

        assert resp.status_code == 200
        assert payload["code"] == 0
        read_metric = next(
            item
            for item in payload["data"]["learning_mode_metrics"]
            if item["mode"] == "read"
        )
        assert read_metric == {
            "mode": "read",
            "participant_count": 2,
            "consumed_credits": "7.00",
            "consumption_speed": "1.00",
            "average_consumed_credits": "3.50",
        }
