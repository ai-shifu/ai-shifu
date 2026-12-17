"""Verify learning APIs expose draft and published course state."""

from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from flaskr.dao import db
from flaskr.service.learn.learn_funcs import get_outline_item_tree, get_shifu_info
from flaskr.service.shifu.models import (
    DraftOutlineItem,
    DraftShifu,
    LogDraftStruct,
    LogPublishedStruct,
    PublishedOutlineItem,
    PublishedShifu,
)
from flaskr.service.shifu.shifu_history_manager import HistoryItem

from tests.common.fixtures.model_factories import make_progress_record


def test_get_shifu_info_returns_dto(app: object) -> None:
    with app.app_context():
        shifu = PublishedShifu(
            shifu_bid="shifu-learn-1",
            title="Test Shifu",
            description="Desc",
            price=Decimal("9.99"),
            keywords="a,b",
            tts_enabled=1,
            default_listen_mode_enabled=1,
        )
        db.session.add(shifu)
        db.session.commit()

    dto = get_shifu_info(app, "shifu-learn-1", preview_mode=False)
    assert dto.bid == "shifu-learn-1"
    assert dto.title == "Test Shifu"
    assert dto.price == "9.99"
    assert dto.keywords == ["a", "b"]
    assert dto.tts_enabled is True
    assert dto.default_listen_mode_enabled is True
    assert dto.__json__()["default_listen_mode_enabled"] is True
    assert dto.is_owner is False


def test_get_shifu_info_marks_matching_preview_viewer_as_owner(app: object) -> None:
    with app.app_context():
        shifu = DraftShifu(
            shifu_bid="shifu-preview-owner",
            title="Owner Preview",
            description="Desc",
            price=Decimal(0),
            created_user_bid="owner-1",
        )
        db.session.add(shifu)
        db.session.commit()

    owner_dto = get_shifu_info(
        app,
        "shifu-preview-owner",
        preview_mode=True,
        viewer_user_bid="owner-1",
    )
    collaborator_dto = get_shifu_info(
        app,
        "shifu-preview-owner",
        preview_mode=True,
        viewer_user_bid="collaborator-1",
    )

    assert owner_dto.is_owner is True
    assert collaborator_dto.is_owner is False


def test_get_shifu_info_preview_mode_uses_draft_tts_flag(app: object) -> None:
    with app.app_context():
        draft = DraftShifu(
            shifu_bid="shifu-learn-tts",
            title="Draft Shifu",
            description="Draft Desc",
            price=Decimal("1.00"),
            keywords="listen",
            tts_enabled=1,
            default_listen_mode_enabled=1,
        )
        published = PublishedShifu(
            shifu_bid="shifu-learn-tts",
            title="Published Shifu",
            description="Published Desc",
            price=Decimal("2.00"),
            keywords="listen",
            tts_enabled=0,
            default_listen_mode_enabled=0,
        )
        db.session.add_all([draft, published])
        db.session.commit()

    preview_dto = get_shifu_info(app, "shifu-learn-tts", preview_mode=True)
    live_dto = get_shifu_info(app, "shifu-learn-tts", preview_mode=False)

    assert preview_dto.title == "Draft Shifu"
    assert preview_dto.tts_enabled is True
    assert preview_dto.default_listen_mode_enabled is True
    assert live_dto.title == "Published Shifu"
    assert live_dto.tts_enabled is False
    assert live_dto.default_listen_mode_enabled is False


def test_get_outline_item_tree_preview_mode(
    app: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.shifu.demo_courses.get_dynamic_config",
        lambda key, default="": (
            "shifu-learn-1" if key == "DEMO_EN_SHIFU_BID" else default
        ),
    )
    with app.app_context():
        outline = DraftOutlineItem(
            outline_item_bid="outline-learn-1",
            shifu_bid="shifu-learn-1",
            title="Outline",
            position="1",
            type=401,
            hidden=0,
        )
        db.session.add(outline)
        db.session.commit()

        struct = HistoryItem(
            bid="shifu-learn-1",
            id=0,
            type="shifu",
            children=[
                HistoryItem(
                    bid="outline-learn-1",
                    id=outline.id,
                    type="outline",
                    children=[],
                )
            ],
        ).to_json()
        log = LogDraftStruct(
            struct_bid="struct-learn-1",
            shifu_bid="shifu-learn-1",
            struct=struct,
        )
        db.session.add(log)
        db.session.commit()

    result = get_outline_item_tree(app, "shifu-learn-1", "user-1", preview_mode=True)
    assert result.outline_items
    assert result.outline_items[0].bid == "outline-learn-1"
    assert result.outline_items[0].is_paid is True
    assert result.outline_items[0].has_content_update_for_current_user is False
    assert result.outline_items[0].follow_up_mode == "text"
    assert result.title_language == "en-US"
    assert result.__json__()["title_language"] == "en-US"
    assert result.content_language == "en-US"
    assert result.__json__()["content_language"] == "en-US"


def test_get_outline_item_tree_uses_course_model_with_outline_ask_status(
    app: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from flaskr.api.llm.live_catalog import GEMINI_LIVE_MODEL_ID

    available_models = {GEMINI_LIVE_MODEL_ID}
    monkeypatch.setattr(
        "flaskr.service.learn.learn_funcs.is_live_follow_up_model_available",
        lambda model: model in available_models,
    )

    shifu_bid = "shifu-live-follow-up-tree"
    with app.app_context():
        course = DraftShifu(
            shifu_bid=shifu_bid,
            title="Live Follow-up Course",
            description="Desc",
            price=Decimal("1.00"),
            llm="gpt-main",
            ask_llm=GEMINI_LIVE_MODEL_ID,
            ask_enabled_status=5103,
        )
        text_chapter = DraftOutlineItem(
            outline_item_bid="chapter-text-follow-up",
            shifu_bid=shifu_bid,
            title="Text Chapter",
            position="1",
            type=401,
            hidden=0,
            ask_enabled_status=5103,
        )
        inherited_lesson = DraftOutlineItem(
            outline_item_bid="lesson-inherited-text-follow-up",
            shifu_bid=shifu_bid,
            title="Inherited Text Lesson",
            position="1.1",
            type=401,
            hidden=0,
            ask_enabled_status=5101,
        )
        live_lesson = DraftOutlineItem(
            outline_item_bid="lesson-live-follow-up",
            shifu_bid=shifu_bid,
            title="Live Lesson",
            position="2",
            type=401,
            hidden=0,
            ask_enabled_status=5101,
        )
        disabled_lesson = DraftOutlineItem(
            outline_item_bid="lesson-disabled-follow-up",
            shifu_bid=shifu_bid,
            title="Disabled Lesson",
            position="3",
            type=401,
            hidden=0,
            ask_enabled_status=5102,
        )
        db.session.add_all(
            [course, text_chapter, inherited_lesson, live_lesson, disabled_lesson]
        )
        db.session.commit()

        struct = HistoryItem(
            bid=shifu_bid,
            id=0,
            type="shifu",
            children=[
                HistoryItem(
                    bid=text_chapter.outline_item_bid,
                    id=text_chapter.id,
                    type="outline",
                    children=[
                        HistoryItem(
                            bid=inherited_lesson.outline_item_bid,
                            id=inherited_lesson.id,
                            type="outline",
                            children=[],
                        )
                    ],
                ),
                HistoryItem(
                    bid=live_lesson.outline_item_bid,
                    id=live_lesson.id,
                    type="outline",
                    children=[],
                ),
                HistoryItem(
                    bid=disabled_lesson.outline_item_bid,
                    id=disabled_lesson.id,
                    type="outline",
                    children=[],
                ),
            ],
        ).to_json()
        db.session.add(
            LogDraftStruct(
                struct_bid="struct-live-follow-up-tree",
                shifu_bid=shifu_bid,
                struct=struct,
            )
        )
        db.session.commit()

    result = get_outline_item_tree(app, shifu_bid, "teacher-1", preview_mode=True)

    assert result.outline_items[0].follow_up_mode == "live_voice"
    assert result.outline_items[0].children[0].follow_up_mode == "live_voice"
    assert result.outline_items[1].follow_up_mode == "live_voice"
    assert result.outline_items[2].follow_up_mode == "disabled"
    assert result.outline_items[1].__json__()["live_provider"] == "google"
    assert result.content_language is None
    assert "content_language" not in result.__json__()

    available_models.clear()
    assert (
        get_outline_item_tree(app, shifu_bid, "teacher-1", preview_mode=True)
        .outline_items[1]
        .follow_up_mode
        == "disabled"
    )
    available_models.add(GEMINI_LIVE_MODEL_ID)
    with app.app_context():
        course = DraftShifu.query.filter_by(shifu_bid=shifu_bid).one()
        course.ask_llm = "gpt-live-1.1"
        db.session.commit()

    # Gemini is still available, but a saved GPT selection must never fall back.
    unavailable_result = get_outline_item_tree(
        app, shifu_bid, "teacher-1", preview_mode=True
    )

    assert unavailable_result.outline_items[0].follow_up_mode == "disabled"
    assert unavailable_result.outline_items[1].follow_up_mode == "disabled"
    assert unavailable_result.outline_items[2].follow_up_mode == "disabled"

    available_models.add("gpt-live-1.1")
    preview = get_outline_item_tree(app, shifu_bid, "teacher-1", preview_mode=True)
    assert preview.outline_items[1].follow_up_mode == "live_voice"
    assert preview.outline_items[1].__json__()["live_provider"] == "openai"
    assert preview.outline_items[2].follow_up_mode == "disabled"

    for unsupported_model in (
        "gemini-3.1-flash-live-preview",
        "gemini-3.8-live-extended-thinking",
    ):
        with app.app_context():
            stored_course = DraftShifu.query.filter_by(shifu_bid=shifu_bid).one()
            stored_course.ask_llm = unsupported_model
            db.session.commit()

        unsupported_result = get_outline_item_tree(
            app, shifu_bid, "teacher-1", preview_mode=True
        )
        assert unsupported_result.outline_items[0].follow_up_mode == "disabled"
        assert unsupported_result.outline_items[1].follow_up_mode == "disabled"
        assert unsupported_result.outline_items[2].follow_up_mode == "disabled"

    with app.app_context():
        stored_course = DraftShifu.query.filter_by(shifu_bid=shifu_bid).one()
        stored_course.ask_llm = GEMINI_LIVE_MODEL_ID
        stored_course.ask_enabled_status = 5102
        db.session.commit()

    course_disabled_result = get_outline_item_tree(
        app, shifu_bid, "teacher-1", preview_mode=True
    )

    assert course_disabled_result.outline_items[0].follow_up_mode == "live_voice"
    assert (
        course_disabled_result.outline_items[0].children[0].follow_up_mode
        == "live_voice"
    )
    assert course_disabled_result.outline_items[1].follow_up_mode == "disabled"
    assert course_disabled_result.outline_items[2].follow_up_mode == "disabled"


def test_get_outline_item_tree_never_infers_live_mode_from_primary_model(
    app: object,
) -> None:
    from flaskr.api.llm.live_catalog import GEMINI_LIVE_MODEL_ID

    shifu_bid = "shifu-invalid-live-primary-tree"
    with app.app_context():
        course = DraftShifu(
            shifu_bid=shifu_bid,
            title="Legacy invalid Live primary",
            description="Desc",
            price=Decimal("1.00"),
            llm=GEMINI_LIVE_MODEL_ID,
            ask_llm="",
            ask_enabled_status=5103,
        )
        lesson = DraftOutlineItem(
            outline_item_bid="legacy-live-primary-lesson",
            shifu_bid=shifu_bid,
            title="Lesson",
            position="1",
            type=401,
            hidden=0,
            ask_enabled_status=5101,
        )
        db.session.add_all([course, lesson])
        db.session.commit()
        struct = HistoryItem(
            bid=shifu_bid,
            id=course.id,
            type="shifu",
            children=[
                HistoryItem(
                    bid=lesson.outline_item_bid,
                    id=lesson.id,
                    type="outline",
                    children=[],
                )
            ],
        ).to_json()
        db.session.add(
            LogDraftStruct(
                struct_bid="struct-invalid-live-primary-tree",
                shifu_bid=shifu_bid,
                struct=struct,
            )
        )
        db.session.commit()

    result = get_outline_item_tree(app, shifu_bid, "teacher-1", preview_mode=True)

    assert result.outline_items[0].follow_up_mode == "text"


def test_get_outline_item_tree_does_not_infer_legacy_updates_from_timestamps(
    app: object,
) -> None:
    with app.app_context():
        chapter = PublishedOutlineItem(
            outline_item_bid="chapter-learn-1",
            shifu_bid="shifu-learn-published-1",
            title="Chapter",
            position="1",
            type=401,
            hidden=0,
        )
        lesson = PublishedOutlineItem(
            outline_item_bid="lesson-learn-1",
            shifu_bid="shifu-learn-published-1",
            title="Lesson",
            position="1.1",
            type=401,
            hidden=0,
        )
        db.session.add_all([chapter, lesson])
        db.session.commit()

        progress = make_progress_record(
            progress_record_bid="progress-learn-1",
            shifu_bid="shifu-learn-published-1",
            outline_item_bid="lesson-learn-1",
            user_bid="user-1",
            status=602,
        )
        db.session.add(progress)
        db.session.commit()

        progress.updated_at = lesson.updated_at
        db.session.commit()

        lesson.updated_at = lesson.updated_at + timedelta(minutes=1)
        db.session.commit()

        struct = HistoryItem(
            bid="shifu-learn-published-1",
            id=0,
            type="shifu",
            children=[
                HistoryItem(
                    bid="chapter-learn-1",
                    id=chapter.id,
                    type="outline",
                    children=[
                        HistoryItem(
                            bid="lesson-learn-1",
                            id=lesson.id,
                            type="outline",
                            children=[],
                        )
                    ],
                )
            ],
        ).to_json()
        log = LogPublishedStruct(
            struct_bid="struct-learn-published-1",
            shifu_bid="shifu-learn-published-1",
            struct=struct,
        )
        published = PublishedShifu(
            shifu_bid="shifu-learn-published-1",
            title="Published Shifu",
            description="Desc",
            price=Decimal("9.99"),
            keywords="a,b",
        )
        db.session.add_all([log, published])
        db.session.commit()

    result = get_outline_item_tree(
        app, "shifu-learn-published-1", "user-1", preview_mode=False
    )

    assert result.outline_items
    assert result.outline_items[0].has_content_update_for_current_user is False
    assert (
        result.outline_items[0].children[0].has_content_update_for_current_user is False
    )


def test_get_outline_item_tree_keeps_update_notice_hidden_for_not_started_lessons(
    app: object,
) -> None:
    with app.app_context():
        lesson = PublishedOutlineItem(
            outline_item_bid="lesson-learn-not-started-1",
            shifu_bid="shifu-learn-not-started-1",
            title="Lesson",
            position="1",
            type=401,
            hidden=0,
        )
        db.session.add(lesson)
        db.session.commit()

        progress = make_progress_record(
            progress_record_bid="progress-learn-not-started-1",
            shifu_bid="shifu-learn-not-started-1",
            outline_item_bid="lesson-learn-not-started-1",
            user_bid="user-1",
        )
        db.session.add(progress)
        db.session.commit()

        progress.updated_at = lesson.updated_at
        db.session.commit()

        lesson.updated_at = lesson.updated_at + timedelta(minutes=1)
        db.session.commit()

        struct = HistoryItem(
            bid="shifu-learn-not-started-1",
            id=0,
            type="shifu",
            children=[
                HistoryItem(
                    bid="lesson-learn-not-started-1",
                    id=lesson.id,
                    type="outline",
                    children=[],
                )
            ],
        ).to_json()
        log = LogPublishedStruct(
            struct_bid="struct-learn-not-started-1",
            shifu_bid="shifu-learn-not-started-1",
            struct=struct,
        )
        published = PublishedShifu(
            shifu_bid="shifu-learn-not-started-1",
            title="Published Shifu",
            description="Desc",
            price=Decimal("9.99"),
            keywords="a,b",
        )
        db.session.add_all([log, published])
        db.session.commit()

    result = get_outline_item_tree(
        app, "shifu-learn-not-started-1", "user-1", preview_mode=False
    )

    assert result.outline_items
    assert result.outline_items[0].status.value == "not_started"
    assert result.outline_items[0].has_content_update_for_current_user is False


def test_get_outline_item_tree_does_not_infer_unknown_baselines_from_timezones(
    app: object,
) -> None:
    with app.app_context():
        lesson = PublishedOutlineItem(
            outline_item_bid="lesson-learn-published-timezone-1",
            shifu_bid="shifu-learn-published-timezone-1",
            title="Lesson",
            position="1",
            type=401,
            hidden=0,
            created_at=datetime(2026, 6, 30, 10, 14, 32),
            updated_at=datetime(2026, 6, 30, 18, 17, 29),
        )
        db.session.add(lesson)
        db.session.commit()

        progress = make_progress_record(
            progress_record_bid="progress-learn-published-timezone-1",
            shifu_bid="shifu-learn-published-timezone-1",
            outline_item_bid="lesson-learn-published-timezone-1",
            user_bid="user-1",
            status=602,
            updated_at=datetime(2026, 6, 30, 18, 11, 46),
        )
        db.session.add(progress)
        db.session.commit()

        struct = HistoryItem(
            bid="shifu-learn-published-timezone-1",
            id=0,
            type="shifu",
            children=[
                HistoryItem(
                    bid="lesson-learn-published-timezone-1",
                    id=lesson.id,
                    type="outline",
                    children=[],
                )
            ],
        ).to_json()
        log = LogPublishedStruct(
            struct_bid="struct-learn-published-timezone-1",
            shifu_bid="shifu-learn-published-timezone-1",
            struct=struct,
        )
        published = PublishedShifu(
            shifu_bid="shifu-learn-published-timezone-1",
            title="Published Shifu",
            description="Desc",
            price=Decimal("9.99"),
            keywords="a,b",
        )
        db.session.add_all([log, published])
        db.session.commit()

    result = get_outline_item_tree(
        app, "shifu-learn-published-timezone-1", "user-1", preview_mode=False
    )

    assert result.outline_items
    assert result.outline_items[0].has_content_update_for_current_user is False


def test_get_outline_item_tree_ignores_published_copy_created_at_for_updates(
    app: object,
) -> None:
    with app.app_context():
        lesson = PublishedOutlineItem(
            outline_item_bid="lesson-learn-published-copy-created-1",
            shifu_bid="shifu-learn-published-copy-created-1",
            title="Lesson",
            position="1",
            type=401,
            hidden=0,
            created_at=datetime(2026, 6, 30, 18, 30, 0),
            updated_at=datetime(2026, 6, 30, 10, 0, 0),
        )
        db.session.add(lesson)
        db.session.commit()

        progress = make_progress_record(
            progress_record_bid="progress-learn-published-copy-created-1",
            shifu_bid="shifu-learn-published-copy-created-1",
            outline_item_bid="lesson-learn-published-copy-created-1",
            user_bid="user-1",
            status=602,
            updated_at=datetime(2026, 6, 30, 18, 11, 46),
        )
        db.session.add(progress)
        db.session.commit()

        struct = HistoryItem(
            bid="shifu-learn-published-copy-created-1",
            id=0,
            type="shifu",
            children=[
                HistoryItem(
                    bid="lesson-learn-published-copy-created-1",
                    id=lesson.id,
                    type="outline",
                    children=[],
                )
            ],
        ).to_json()
        log = LogPublishedStruct(
            struct_bid="struct-learn-published-copy-created-1",
            shifu_bid="shifu-learn-published-copy-created-1",
            struct=struct,
        )
        published = PublishedShifu(
            shifu_bid="shifu-learn-published-copy-created-1",
            title="Published Shifu",
            description="Desc",
            price=Decimal("9.99"),
            keywords="a,b",
        )
        db.session.add_all([log, published])
        db.session.commit()

    result = get_outline_item_tree(
        app, "shifu-learn-published-copy-created-1", "user-1", preview_mode=False
    )

    assert result.outline_items
    assert result.outline_items[0].has_content_update_for_current_user is False
