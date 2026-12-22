"""Exercise course import/export against persistent revisions and outline history."""

import json
import uuid
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import pytest
from flaskr.api.dictation import get_dictation_catalog, register_dictation_catalog
from flaskr.dao import db
from flaskr.dao.uow import unit_of_work
from flaskr.i18n import _
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.service.shifu import shifu_import_export_funcs as transfers
from flaskr.service.shifu.models import DraftOutlineItem, DraftShifu, LogDraftStruct
from flaskr.service.shifu.shifu_draft_funcs import get_shifu_draft_info
from flaskr.service.shifu.shifu_history_manager import (
    get_shifu_history,
    outline_content_revisions,
)
from werkzeug.datastructures import FileStorage


@pytest.fixture
def import_owner(app: object, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    owner = uuid.uuid4().hex
    monkeypatch.setattr(transfers, "check_text_with_risk_control", Mock())
    yield owner
    with app.app_context(), unit_of_work():
        bids = [
            row[0]
            for row in db.session.query(DraftShifu.shifu_bid)
            .filter(DraftShifu.created_user_bid == owner)
            .all()
        ]
        if bids:
            LogDraftStruct.query.filter(LogDraftStruct.shifu_bid.in_(bids)).delete(
                synchronize_session=False
            )
            DraftOutlineItem.query.filter(DraftOutlineItem.shifu_bid.in_(bids)).delete(
                synchronize_session=False
            )
            DraftShifu.query.filter(DraftShifu.shifu_bid.in_(bids)).delete(
                synchronize_session=False
            )


def _payload() -> dict:
    return {
        "version": "1.0",
        "shifu": {
            "shifu_bid": "original",
            "title": "Imported course",
            "llm": "text-model",
            "ask_llm": "ask-model",
            "llm_temperature": 0.7,
            "price": 12.34,
            "llm_system_prompt": "Course prompt",
            "ask_llm_system_prompt": "Question prompt",
        },
        "outline_items": [
            {
                "outline_item_bid": "chapter",
                "title": "Chapter",
                "parent_bid": "",
                "position": "1",
                "llm_system_prompt": "Chapter instruction",
                "content": "",
            },
            {
                "outline_item_bid": "first",
                "title": "First lesson",
                "parent_bid": "chapter",
                "position": "1.1",
                "content": "First teaching block",
            },
            {
                "outline_item_bid": "second",
                "title": "Second lesson",
                "parent_bid": "chapter",
                "position": "1.2",
                "prerequisite_item_bids": " first, missing ",
                "hidden": 1,
                "content": "Second teaching block",
            },
        ],
        "structure": {
            "bid": "original",
            "id": 1,
            "type": "shifu",
            "children": [
                {
                    "bid": "chapter",
                    "id": 2,
                    "type": "outline",
                    "children": [
                        {"bid": "first", "id": 3, "type": "outline", "children": []},
                        {"bid": "second", "id": 4, "type": "outline", "children": []},
                        {"bid": "missing", "id": 5, "type": "outline", "children": []},
                    ],
                },
            ],
        },
    }


def _file(payload: object) -> FileStorage:
    return FileStorage(
        stream=BytesIO(json.dumps(payload).encode()),
        filename="course.json",
        content_type="application/json",
    )


@pytest.mark.parametrize(("enabled", "slot"), [(False, "7"), (True, "3")])
def test_dictation_round_trip_keeps_the_course_choice(
    app: object,
    import_owner: str,
    tmp_path: Path,
    enabled: bool,
    slot: str,
) -> None:
    payload = _payload()
    payload["shifu"].update(dictation_enabled=enabled, dictation_model_slot=slot)
    bid = transfers.import_shifu(app, None, _file(payload), import_owner)

    path = tmp_path / "course.json"
    transfers.export_shifu(app, bid, str(path))
    package = json.loads(path.read_text())
    assert package["shifu"]["dictation_enabled"] is enabled
    assert package["shifu"]["dictation_model_slot"] == slot

    target = uuid.uuid4().hex
    assert transfers.import_shifu(app, target, _file(package), import_owner) == target
    transfers.export_shifu(app, target, str(path))
    copied = json.loads(path.read_text())["shifu"]
    assert copied["dictation_enabled"] is enabled
    assert copied["dictation_model_slot"] == slot


@pytest.mark.parametrize(
    ("updates", "enabled", "slot"),
    [
        ({}, True, "3"),
        ({"dictation_enabled": False}, False, "3"),
        ({"dictation_model_slot": "7"}, True, "7"),
        ({"dictation_enabled": False, "dictation_model_slot": "7"}, False, "7"),
    ],
)
def test_reimport_applies_each_dictation_setting_independently(
    app: object,
    import_owner: str,
    tmp_path: Path,
    updates: dict,
    enabled: bool,
    slot: str,
) -> None:
    payload = _payload()
    payload["shifu"].update(dictation_enabled=True, dictation_model_slot="3")
    bid = transfers.import_shifu(app, None, _file(payload), import_owner)

    replacement = _payload()
    replacement["shifu"].update(updates)
    assert transfers.import_shifu(app, bid, _file(replacement), import_owner) == bid

    path = tmp_path / "reimport.json"
    transfers.export_shifu(app, bid, str(path))
    current = json.loads(path.read_text())["shifu"]
    assert current["dictation_enabled"] is enabled
    assert current["dictation_model_slot"] == slot


@pytest.mark.parametrize(
    "fields",
    [
        {"dictation_enabled": "false"},
        {"dictation_enabled": None},
        {"dictation_model_slot": 3},
        {"dictation_model_slot": "openai/source-asr"},
        {"dictation_model_slot": "10"},
    ],
)
def test_import_rejects_invalid_dictation_settings(
    app: object,
    import_owner: str,
    fields: dict,
) -> None:
    payload = _payload()
    payload["shifu"].update(fields)
    with pytest.raises(AppError) as raised:
        transfers.import_shifu(app, None, _file(payload), import_owner)
    assert raised.value.message == _("server.shifu.importFileInvalid")


@pytest.mark.parametrize("use_explicit_bid", [False, True])
def test_old_package_defaults_dictation_to_off_and_slot_one(
    app: object,
    import_owner: str,
    tmp_path: Path,
    use_explicit_bid: bool,
) -> None:
    target = uuid.uuid4().hex if use_explicit_bid else None
    payload = _payload()
    payload["shifu"]["dictation_model"] = "openai/prototype-asr"
    bid = transfers.import_shifu(app, target, _file(payload), import_owner)
    if use_explicit_bid:
        assert bid == target

    path = tmp_path / "legacy.json"
    transfers.export_shifu(app, bid, str(path))
    course = json.loads(path.read_text())["shifu"]
    assert course["dictation_enabled"] is False
    assert course["dictation_model_slot"] == "1"
    assert "dictation_model" not in course


def test_import_resolves_dictation_against_the_destination_catalog(
    app: object,
    import_owner: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source_config = {
        "DICTATION_ENABLED": True,
        "DICTATION_MODEL_1_ID": "openai/source-default",
        "DICTATION_MODEL_3_ID": "openai/source-asr",
        "DICTATION_MODEL_3_NAME": "Source display label",
        "OPENAI_API_KEY": "synthetic-source-key",
        "OPENAI_BASE_URL": "https://source.example.test/v1",
    }
    for key, value in source_config.items():
        monkeypatch.setitem(app.config, key, value)
    monkeypatch.setitem(app.extensions, "dictation_catalog", None)
    register_dictation_catalog(app)

    payload = _payload()
    payload["shifu"].update(dictation_enabled=True, dictation_model_slot="3")
    source = transfers.import_shifu(app, None, _file(payload), import_owner)
    path = tmp_path / "portable.json"
    transfers.export_shifu(app, source, str(path))
    serialized = path.read_text()
    for key, value in source_config.items():
        if key != "DICTATION_ENABLED":
            assert value not in serialized
    package = json.loads(serialized)
    assert "dictation_model_index" not in package["shifu"]
    assert "dictation_model_fallback" not in package["shifu"]

    monkeypatch.setitem(app.config, "OPENAI_API_KEY", "synthetic-destination-key")
    monkeypatch.setitem(
        app.config, "OPENAI_BASE_URL", "https://destination.example.test/v1"
    )
    monkeypatch.setitem(
        app.config, "DICTATION_MODEL_1_ID", "openai/destination-default"
    )
    monkeypatch.setitem(app.config, "DICTATION_MODEL_3_ID", "")
    register_dictation_catalog(app)
    imported = transfers.import_shifu(app, None, _file(package), import_owner)

    def settings() -> tuple[str, bool]:
        info = get_shifu_draft_info(app, import_owner, imported, "")
        assert info.dictation_enabled is True
        assert info.dictation_model_slot == "3"
        return info.dictation_model_index, info.dictation_model_fallback

    assert settings() == ("1", True)
    assert get_dictation_catalog(app).resolve("3").model.model == "destination-default"

    monkeypatch.setitem(app.config, "DICTATION_MODEL_3_ID", "openai/destination-asr")
    register_dictation_catalog(app)
    assert settings() == ("3", False)
    assert get_dictation_catalog(app).resolve("3").model.model == "destination-asr"

    monkeypatch.setitem(app.config, "DICTATION_MODEL_3_ID", "unsupported/unready")
    register_dictation_catalog(app)
    assert settings() == ("3", False)
    assert get_dictation_catalog(app).resolve("3").model is None


def test_import_remaps_relationships_and_exports_only_the_persisted_history_tree(
    app: object,
    import_owner: str,
    tmp_path: Path,
) -> None:
    bid = transfers.import_shifu(app, None, _file(_payload()), import_owner)
    with app.app_context():
        course = DraftShifu.query.filter_by(shifu_bid=bid).one()
        outlines = {
            row.title: row
            for row in DraftOutlineItem.query.filter_by(shifu_bid=bid, deleted=0).all()
        }
        chapter, first, second = [
            outlines[name] for name in ("Chapter", "First lesson", "Second lesson")
        ]
        assert bid != "original"
        assert first.parent_bid == second.parent_bid == chapter.outline_item_bid
        assert second.prerequisite_item_bids == first.outline_item_bid
        assert not hasattr(chapter, "llm_system_prompt")
        assert course.llm_system_prompt == "Course prompt"
        assert float(course.llm_temperature) == 0.7
        history = get_shifu_history(app, bid)
        assert outline_content_revisions(history) == {
            row.outline_item_bid: row.id for row in outlines.values()
        }
        assert history.bid == bid
        assert history.id == course.id
        assert [item.bid for item in history.children[0].children] == [
            first.outline_item_bid,
            second.outline_item_bid,
        ]
        assert [item.child_count for item in history.children[0].children] == [1, 1]
        active_bids = {row.outline_item_bid for row in outlines.values()}

    target = tmp_path / "nested" / "course.json"
    assert transfers.export_shifu(app, bid, str(target)) == "success"
    exported = json.loads(target.read_text())
    assert exported["version"] == "1.0"
    assert exported["exported_at"].endswith("Z")
    assert exported["shifu"]["price"] == 12.34
    assert exported["shifu"]["llm_system_prompt"] == "Course prompt"
    assert all("llm_system_prompt" not in item for item in exported["outline_items"])
    assert {
        item["outline_item_bid"] for item in exported["outline_items"]
    } == active_bids
    second_export = next(
        item for item in exported["outline_items"] if item["title"] == "Second lesson"
    )
    assert second_export["hidden"] == 1
    assert second_export["prerequisite_item_bids"] in active_bids


def test_reimport_creates_a_course_revision_and_replaces_active_outlines(
    app: object,
    import_owner: str,
    tmp_path: Path,
) -> None:
    bid = transfers.import_shifu(app, uuid.uuid4().hex, _file(_payload()), import_owner)
    with app.app_context():
        initial = DraftShifu.query.filter_by(shifu_bid=bid).one()
        initial_id = initial.id
        initial_outline_ids = [
            row.id for row in DraftOutlineItem.query.filter_by(shifu_bid=bid).all()
        ]
    replacement = _payload()
    replacement["shifu"].update(
        title="Updated course",
        keywords="keyword",
        description="Updated",
        avatar_res_bid="avatar",
        # Files exported before the runtime setting was retired still carry this key.
        flow_engine=2,
        ask_llm_temperature=0.4,
    )
    assert transfers.import_shifu(app, bid, _file(replacement), import_owner) == bid
    with app.app_context():
        revisions = (
            DraftShifu.query.filter_by(shifu_bid=bid).order_by(DraftShifu.id).all()
        )
        assert [row.title for row in revisions] == ["Imported course", "Updated course"]
        assert revisions[0].id == initial_id
        assert revisions[-1].updated_user_bid == import_owner
        old_rows = DraftOutlineItem.query.filter(
            DraftOutlineItem.id.in_(initial_outline_ids)
        ).all()
        assert all(row.deleted == 1 for row in old_rows)
        assert DraftOutlineItem.query.filter_by(shifu_bid=bid, deleted=0).count() == 3
    target = tmp_path / "updated.json"
    transfers.export_shifu(app, bid, str(target))
    assert json.loads(target.read_text())["shifu"]["title"] == "Updated course"


def test_risk_rejection_rolls_back_new_revision_outline_deletions_and_history(
    app: object,
    import_owner: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bid = transfers.import_shifu(app, None, _file(_payload()), import_owner)
    with app.app_context():
        history_count = LogDraftStruct.query.filter_by(shifu_bid=bid).count()
    rejection = AppError("Rejected content", status_code=400)
    monkeypatch.setattr(
        transfers, "check_text_with_risk_control", Mock(side_effect=[None, rejection])
    )
    replacement = _payload()
    replacement["shifu"]["title"] = "Rejected replacement"
    with pytest.raises(AppError, match="Rejected content"):
        transfers.import_shifu(app, bid, _file(replacement), import_owner)
    with app.app_context():
        assert (
            DraftShifu.query.filter_by(shifu_bid=bid).one().title == "Imported course"
        )
        assert DraftOutlineItem.query.filter_by(shifu_bid=bid, deleted=0).count() == 3
        assert LogDraftStruct.query.filter_by(shifu_bid=bid).count() == history_count


@pytest.mark.parametrize("replace_existing", [False, True])
@pytest.mark.parametrize(
    "content",
    [
        "?[{{ sys_custom }} ...Answer]",
        "?[%{{sys_custom}} Yes | No]",
        "Remember a name in %{{sys_user_nickname}}.",
    ],
)
def test_import_rejects_system_declarations_before_risk_checks_or_persistence(
    app: object,
    import_owner: str,
    monkeypatch: pytest.MonkeyPatch,
    replace_existing: bool,
    content: str,
) -> None:
    bid = (
        transfers.import_shifu(app, None, _file(_payload()), import_owner)
        if replace_existing
        else None
    )
    with app.app_context():
        course_count = DraftShifu.query.filter_by(created_user_bid=import_owner).count()
        original_outlines = [
            (row.id, row.content, row.deleted)
            for row in DraftOutlineItem.query.filter_by(created_user_bid=import_owner)
            .order_by(DraftOutlineItem.id)
            .all()
        ]
        history_count = LogDraftStruct.query.filter_by(
            created_user_bid=import_owner
        ).count()
    risk_check = Mock()
    monkeypatch.setattr(transfers, "check_text_with_risk_control", risk_check)
    payload = _payload()
    payload["shifu"]["title"] = "Rejected replacement"
    payload["outline_items"][-1]["content"] = content

    with pytest.raises(AppError) as error:
        transfers.import_shifu(app, bid, _file(payload), import_owner)

    assert error.value.code == ERROR_CODE["server.profile.keyReserved"]
    risk_check.assert_not_called()
    with app.app_context():
        assert (
            DraftShifu.query.filter_by(created_user_bid=import_owner).count()
            == course_count
        )
        assert [
            (row.id, row.content, row.deleted)
            for row in DraftOutlineItem.query.filter_by(created_user_bid=import_owner)
            .order_by(DraftOutlineItem.id)
            .all()
        ] == original_outlines
        assert (
            LogDraftStruct.query.filter_by(created_user_bid=import_owner).count()
            == history_count
        )


def test_import_preserves_legacy_system_markers_in_prose(
    app: object, import_owner: str
) -> None:
    payload = _payload()
    content = "Hello {{sys_user_nickname}}.\n\n?[{{goal}} ...Your goal]"
    payload["outline_items"][-1]["content"] = content

    bid = transfers.import_shifu(app, None, _file(payload), import_owner)

    with app.app_context():
        outline = DraftOutlineItem.query.filter_by(
            shifu_bid=bid, title="Second lesson", deleted=0
        ).one()
        assert outline.content == content


@pytest.mark.parametrize(
    "payload",
    [
        None,
        12,
        [],
        {},
        {"shifu": {}},
        {"shifu": [], "outline_items": []},
        {"shifu": {}, "outline_items": {}},
        {"shifu": {}, "outline_items": [None]},
    ],
)
def test_import_rejects_invalid_document_shapes_without_creating_a_course(
    app: object,
    import_owner: str,
    payload: object,
) -> None:
    with pytest.raises(AppError):
        transfers.import_shifu(app, None, _file(payload), import_owner)
    with app.app_context():
        assert DraftShifu.query.filter_by(created_user_bid=import_owner).count() == 0


@pytest.mark.parametrize("content", [b"{broken", b"\xff\xfe"])
def test_import_rejects_invalid_json_and_encoding(
    app: object, import_owner: str, content: bytes
) -> None:
    uploaded = FileStorage(stream=BytesIO(content), filename="course.json")
    with pytest.raises(AppError):
        transfers.import_shifu(app, None, uploaded, import_owner)


def test_export_rejects_missing_courses_without_creating_an_output(
    app: object, tmp_path: Path
) -> None:
    target = tmp_path / "missing.json"
    with pytest.raises(AppError) as error:
        transfers.export_shifu(app, uuid.uuid4().hex, str(target))
    assert error.value.code == ERROR_CODE["server.shifu.shifuNotFound"]
    assert not target.exists()


@pytest.mark.parametrize("invalid_field", ["model", "provider", "mode", "live_voice"])
def test_export_rejects_incompatible_live_configuration(
    app: object,
    import_owner: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    invalid_field: str,
) -> None:
    bid = transfers.import_shifu(app, None, _file(_payload()), import_owner)
    monkeypatch.setattr(
        transfers,
        "normalize_live_ask_course_config",
        lambda **_kwargs: ({}, invalid_field),
    )
    target = tmp_path / "invalid.json"
    with pytest.raises(AppError) as error:
        transfers.export_shifu(app, bid, str(target))
    assert error.value.code == ERROR_CODE["server.common.paramsError"]
    assert not target.exists()
