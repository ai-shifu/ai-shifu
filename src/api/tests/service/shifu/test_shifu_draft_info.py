"""Verify shifu draft info behavior."""

import json
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from flaskr import dao


def _seed_shifu(
    app: object,
    shifu_bid: str,
    owner_bid: str,
    price: Decimal,
    ask_provider_config: str = "{}",
) -> None:
    from flaskr.service.shifu.models import DraftShifu

    with app.app_context():
        DraftShifu.query.filter_by(shifu_bid=shifu_bid).delete()
        dao.db.session.add(
            DraftShifu(
                shifu_bid=shifu_bid,
                title="Test Shifu",
                description="desc",
                avatar_res_bid="res",
                keywords="test",
                llm="gpt-test",
                llm_temperature=Decimal("0.30"),
                llm_system_prompt="",
                ask_enabled_status=5101,
                ask_llm="gpt-ask",
                ask_llm_temperature=Decimal("0.20"),
                ask_llm_system_prompt="",
                ask_provider_config=ask_provider_config,
                price=price,
                created_user_bid=owner_bid,
                updated_user_bid=owner_bid,
            )
        )
        dao.db.session.commit()


def _mock_shifu_permissions(monkeypatch: object) -> None:
    from flaskr.service.shifu import shifu_draft_funcs

    monkeypatch.setattr(
        shifu_draft_funcs,
        "shifu_permission_verification",
        lambda *_args, **_kwargs: True,
        raising=False,
    )
    monkeypatch.setattr(
        shifu_draft_funcs,
        "get_config",
        lambda key: 0.5 if key == "MIN_SHIFU_PRICE" else None,
        raising=False,
    )


def _mock_route_user(monkeypatch: object, user_id: str) -> object:
    from types import SimpleNamespace

    dummy_user = SimpleNamespace(
        user_id=user_id,
        is_creator=True,
        language="en-US",
    )
    monkeypatch.setattr(
        "flaskr.route.user.validate_user",
        lambda _app, _token: dummy_user,
        raising=False,
    )
    return dummy_user


def _mock_route_permission(
    monkeypatch: object, permission_map: dict[str, bool]
) -> None:
    from flaskr.service.shifu import route

    def _has_permission(
        _app: object, _user_id: object, _shifu_bid: object, permission: str
    ) -> object:
        return permission_map.get(permission, False)

    monkeypatch.setattr(
        route,
        "shifu_permission_verification",
        _has_permission,
        raising=False,
    )


def test_course_temperatures_are_absent_from_public_response_and_request_schemas(
    app: object,
) -> None:
    from flasgger.utils import parse_docstring
    from flaskr.common.swagger import swagger_config
    from flaskr.service.shifu.dtos import ShifuDetailDto

    temperature_fields = {"temperature", "ask_temperature"}
    assert temperature_fields.isdisjoint(ShifuDetailDto.model_fields)
    assert temperature_fields.isdisjoint(
        ShifuDetailDto.model_json_schema()["properties"]
    )
    schema = swagger_config["components"]["schemas"]["ShifuDetailDto"]
    assert temperature_fields.isdisjoint(schema["properties"])
    assert temperature_fields.isdisjoint(schema.get("required", []))

    for endpoint in ("save_shifu_detail_api", "ask_preview_api"):
        _, _, specification = parse_docstring(
            app.view_functions[endpoint], process_doc=lambda text: text
        )
        if "requestBody" in specification:
            request_schema = specification["requestBody"]["content"][
                "application/json"
            ]["schema"]
        else:
            request_schema = next(
                parameter["schema"]
                for parameter in specification["parameters"]
                if parameter.get("in") == "body"
            )
        assert temperature_fields.isdisjoint(request_schema["properties"])
        assert temperature_fields.isdisjoint(request_schema.get("required", []))


@pytest.mark.parametrize(
    ("minimum", "default", "price", "expected"),
    [
        (0.01, 0.0, None, 0.0),
        (0.01, 0.0, 0.0, 0.0),
        (0.01, 0.0, 0.01, 0.01),
        (0.5, 0.5, 0.0, 0.0),
        (0.5, 0.5, 0.5, 0.5),
    ],
)
def test_course_price_policy_accepts_market_boundaries(
    monkeypatch: pytest.MonkeyPatch,
    minimum: float,
    default: float,
    price: float | None,
    expected: float,
) -> None:
    from flaskr.service.shifu import shifu_draft_funcs

    values = {"MIN_SHIFU_PRICE": minimum, "DEFAULT_SHIFU_PRICE": default}
    monkeypatch.setattr(shifu_draft_funcs, "get_config", values.__getitem__)

    assert shifu_draft_funcs._resolve_shifu_price(price) == Decimal(str(expected))


def test_global_course_price_policy_rejects_positive_amount_below_stripe_minimum(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from flaskr.service.common.models import AppError
    from flaskr.service.shifu import shifu_draft_funcs

    values = {"MIN_SHIFU_PRICE": 0.5, "DEFAULT_SHIFU_PRICE": 0.5}
    monkeypatch.setattr(shifu_draft_funcs, "get_config", values.__getitem__)

    with pytest.raises(AppError):
        shifu_draft_funcs._resolve_shifu_price(0.01)


@pytest.mark.parametrize(
    "price",
    [
        0.011,
        0.501,
        float("nan"),
        float("inf"),
        Decimal("100000000.00"),
        Decimal("1e100"),
    ],
)
def test_course_price_policy_rejects_values_that_cannot_be_stored_exactly(
    monkeypatch: pytest.MonkeyPatch, price: float
) -> None:
    from flaskr.service.common.models import AppError
    from flaskr.service.shifu import shifu_draft_funcs

    values = {"MIN_SHIFU_PRICE": 0.01, "DEFAULT_SHIFU_PRICE": 0.0}
    monkeypatch.setattr(shifu_draft_funcs, "get_config", values.__getitem__)

    with pytest.raises(AppError):
        shifu_draft_funcs._resolve_shifu_price(price)


def test_save_shifu_draft_info_keeps_existing_price_when_input_is_none(
    app: object, monkeypatch: object
) -> None:
    from flaskr.service.shifu import shifu_draft_funcs
    from flaskr.service.shifu.models import DraftShifu

    shifu_bid = "test-save-shifu-none-price"
    owner_bid = "owner-none-price"
    original_price = Decimal("9.99")
    _seed_shifu(app, shifu_bid, owner_bid, original_price)
    _mock_shifu_permissions(monkeypatch)

    result = shifu_draft_funcs.save_shifu_draft_info(
        app=app,
        user_id=owner_bid,
        shifu_id=shifu_bid,
        shifu_name="Test Shifu",
        shifu_description="desc",
        shifu_avatar="res",
        shifu_keywords=["test"],
        shifu_model=None,
        shifu_temperature=0.3,
        shifu_price=None,
        shifu_system_prompt=None,
        base_url="http://localhost:5000",
    )

    assert result.price == pytest.approx(9.99)

    with app.app_context():
        latest = (
            DraftShifu.query.filter_by(shifu_bid=shifu_bid, deleted=0)
            .order_by(DraftShifu.id.desc())
            .first()
        )
        assert latest is not None
        assert float(latest.price) == pytest.approx(9.99)
        assert DraftShifu.query.filter_by(shifu_bid=shifu_bid, deleted=0).count() == 1


def test_save_and_get_shifu_draft_info_roundtrip_ask_provider_config(
    app: object, monkeypatch: object
) -> None:
    from flaskr.service.shifu import shifu_draft_funcs
    from flaskr.service.shifu.models import DraftShifu

    shifu_bid = "test-save-shifu-ask-provider-config"
    owner_bid = "owner-ask-provider-config"
    _seed_shifu(app, shifu_bid, owner_bid, Decimal("1.23"))
    _mock_shifu_permissions(monkeypatch)

    ask_provider_config = {
        "provider": "dify",
        "mode": "provider_only",
        "config": {
            "conversation_id": "conv-123",
            "inputs": {"topic": "pricing"},
        },
    }

    result = shifu_draft_funcs.save_shifu_draft_info(
        app=app,
        user_id=owner_bid,
        shifu_id=shifu_bid,
        shifu_name="Test Shifu",
        shifu_description="desc",
        shifu_avatar="res",
        shifu_keywords=["test"],
        shifu_model="gpt-test",
        shifu_temperature=0.3,
        shifu_price=1.23,
        shifu_system_prompt="",
        base_url="http://localhost:5000",
        ask_enabled_status=5103,
        ask_model="gpt-ask-next",
        ask_temperature=0.8,
        ask_system_prompt="ask prompt",
        ask_provider_config=ask_provider_config,
    )

    assert result.ask_enabled_status == 5103
    assert result.ask_model == "1"
    assert {"temperature", "ask_temperature"}.isdisjoint(result.__json__())
    assert result.ask_system_prompt == "ask prompt"
    assert result.ask_provider_config == ask_provider_config

    with app.app_context():
        latest = (
            DraftShifu.query.filter_by(shifu_bid=shifu_bid, deleted=0)
            .order_by(DraftShifu.id.desc())
            .first()
        )
        assert latest is not None
        assert latest.ask_enabled_status == 5103
        assert latest.ask_llm == "1"
        assert float(latest.ask_llm_temperature) == pytest.approx(0.8)
        assert latest.ask_llm_system_prompt == "ask prompt"
        assert json.loads(latest.ask_provider_config) == ask_provider_config

    detail = shifu_draft_funcs.get_shifu_draft_info(
        app=app,
        user_id=owner_bid,
        shifu_id=shifu_bid,
        base_url="http://localhost:5000",
    )

    assert detail.ask_enabled_status == 5103
    assert detail.ask_model == "1"
    assert {"temperature", "ask_temperature"}.isdisjoint(detail.__json__())
    assert detail.ask_system_prompt == "ask prompt"
    assert detail.ask_provider_config == ask_provider_config


def test_save_live_ask_defaults_voice_and_persists_provider_contract(
    app: object, monkeypatch: object
) -> None:
    from flaskr.api.llm.live_catalog import GEMINI_LIVE_MODEL_ID
    from flaskr.service.shifu import shifu_draft_funcs
    from flaskr.service.shifu.models import DraftShifu

    shifu_bid = "test-save-shifu-live-default-voice"
    owner_bid = "owner-live-default-voice"
    _seed_shifu(app, shifu_bid, owner_bid, Decimal("1.23"))
    _mock_shifu_permissions(monkeypatch)

    result = shifu_draft_funcs.save_shifu_draft_info(
        app=app,
        user_id=owner_bid,
        shifu_id=shifu_bid,
        shifu_name="Test Shifu",
        shifu_description="desc",
        shifu_avatar="res",
        shifu_keywords=["test"],
        shifu_model="gpt-test",
        shifu_temperature=0.3,
        shifu_price=1.23,
        shifu_system_prompt="",
        base_url="http://localhost:5000",
        ask_model=GEMINI_LIVE_MODEL_ID,
        ask_provider_config={
            "provider": "llm",
            "mode": "provider_only",
            "config": {},
        },
    )

    assert result.ask_provider_config["config"]["live_voice"] == "Kore"
    assert result.follow_up_mode == "live_voice"
    with app.app_context():
        latest = (
            DraftShifu.query.filter_by(shifu_bid=shifu_bid, deleted=0)
            .order_by(DraftShifu.id.desc())
            .first()
        )
        assert json.loads(latest.ask_provider_config) == {
            "provider": "llm",
            "mode": "provider_only",
            "config": {"live_voice": "Kore"},
        }

    detail = shifu_draft_funcs.get_shifu_draft_info(
        app=app,
        user_id=owner_bid,
        shifu_id=shifu_bid,
        base_url="http://localhost:5000",
    )
    assert detail.follow_up_mode == "live_voice"
    assert detail.__json__()["follow_up_mode"] == "live_voice"


@pytest.mark.parametrize(
    ("provider", "mode", "config"),
    [
        ("dify", "provider_only", {"live_voice": "Kore"}),
        ("coze", "provider_only", {"live_voice": "Kore"}),
        ("get_biji_knowledge", "provider_only", {"live_voice": "Kore"}),
        ("llm", "provider_then_llm", {"live_voice": "Kore"}),
        ("llm", "provider_only", {"live_voice": "NotARealVoice"}),
    ],
)
def test_save_live_ask_rejects_external_or_invalid_config(
    app: object,
    monkeypatch: object,
    provider: str,
    mode: str,
    config: dict[str, object],
) -> None:
    from flaskr.api.llm.live_catalog import GEMINI_LIVE_MODEL_ID
    from flaskr.service.common.models import AppError
    from flaskr.service.shifu import shifu_draft_funcs

    shifu_bid = f"test-save-live-invalid-{provider}-{mode}-{len(config)}"
    owner_bid = "owner-live-invalid"
    _seed_shifu(app, shifu_bid, owner_bid, Decimal("1.23"))
    _mock_shifu_permissions(monkeypatch)

    with pytest.raises(AppError):
        shifu_draft_funcs.save_shifu_draft_info(
            app=app,
            user_id=owner_bid,
            shifu_id=shifu_bid,
            shifu_name="Test Shifu",
            shifu_description="desc",
            shifu_avatar="res",
            shifu_keywords=["test"],
            shifu_model="gpt-test",
            shifu_temperature=0.3,
            shifu_price=1.23,
            shifu_system_prompt="",
            base_url="http://localhost:5000",
            ask_model=GEMINI_LIVE_MODEL_ID,
            ask_provider_config={
                "provider": provider,
                "mode": mode,
                "config": config,
            },
        )


def test_save_rejects_live_model_as_primary_course_model(
    app: object, monkeypatch: object
) -> None:
    from flaskr.api.llm.live_catalog import GEMINI_LIVE_MODEL_ID
    from flaskr.service.common.models import AppError
    from flaskr.service.shifu import shifu_draft_funcs

    shifu_bid = "test-save-live-primary-model"
    owner_bid = "owner-live-primary-model"
    _seed_shifu(app, shifu_bid, owner_bid, Decimal("1.23"))
    _mock_shifu_permissions(monkeypatch)

    with pytest.raises(AppError):
        shifu_draft_funcs.save_shifu_draft_info(
            app=app,
            user_id=owner_bid,
            shifu_id=shifu_bid,
            shifu_name="Test Shifu",
            shifu_description="desc",
            shifu_avatar="res",
            shifu_keywords=["test"],
            shifu_model=GEMINI_LIVE_MODEL_ID,
            shifu_temperature=0.3,
            shifu_price=1.23,
            shifu_system_prompt="",
            base_url="http://localhost:5000",
        )


def test_create_rejects_live_model_as_primary_course_model(app: object) -> None:
    from flaskr.api.llm.live_catalog import GEMINI_LIVE_MODEL_ID
    from flaskr.service.common.models import AppError
    from flaskr.service.shifu import shifu_draft_funcs

    with pytest.raises(AppError):
        shifu_draft_funcs.create_shifu_draft(
            app=app,
            user_id="owner-live-create",
            shifu_name="Invalid Live primary",
            shifu_description="desc",
            shifu_image="",
            shifu_model=GEMINI_LIVE_MODEL_ID,
        )


def test_patch_preserves_omitted_legacy_live_primary_model(
    app: object,
    monkeypatch: object,
) -> None:
    from flaskr.api.llm.live_catalog import GEMINI_LIVE_MODEL_ID
    from flaskr.service.shifu import shifu_draft_funcs
    from flaskr.service.shifu.models import DraftShifu

    shifu_bid = "test-patch-legacy-live-primary"
    owner_bid = "owner-legacy-live-primary"
    _seed_shifu(app, shifu_bid, owner_bid, Decimal("1.23"))
    _mock_shifu_permissions(monkeypatch)
    with app.app_context():
        latest = DraftShifu.query.filter_by(shifu_bid=shifu_bid, deleted=0).one()
        latest.llm = GEMINI_LIVE_MODEL_ID
        dao.db.session.commit()

    result = shifu_draft_funcs.save_shifu_draft_info(
        app=app,
        user_id=owner_bid,
        shifu_id=shifu_bid,
        shifu_name="Updated title",
        shifu_description="desc",
        shifu_avatar="res",
        shifu_keywords=["test"],
        shifu_model=None,
        shifu_temperature=0.3,
        shifu_price=1.23,
        shifu_system_prompt="",
        base_url="http://localhost:5000",
    )

    assert result.model == "1"
    assert result.model_fallback
    with app.app_context():
        latest = shifu_draft_funcs.get_latest_shifu_draft(shifu_bid)
        assert latest.llm == GEMINI_LIVE_MODEL_ID
        assert latest.title == "Updated title"


def test_draft_read_resolves_default_voice_for_legacy_live_config(
    app: object,
    monkeypatch: object,
) -> None:
    from flaskr.api.llm.live_catalog import GEMINI_LIVE_MODEL_ID
    from flaskr.service.shifu import shifu_draft_funcs
    from flaskr.service.shifu.models import DraftShifu

    shifu_bid = "test-read-live-default-voice"
    owner_bid = "owner-read-live-default-voice"
    _seed_shifu(app, shifu_bid, owner_bid, Decimal("1.23"), "{}")
    _mock_shifu_permissions(monkeypatch)
    with app.app_context():
        latest = DraftShifu.query.filter_by(shifu_bid=shifu_bid, deleted=0).one()
        latest.ask_llm = GEMINI_LIVE_MODEL_ID
        dao.db.session.commit()

    result = shifu_draft_funcs.get_shifu_draft_info(
        app,
        owner_bid,
        shifu_bid,
        "http://localhost:5000",
    )

    assert result.ask_provider_config == {
        "provider": "llm",
        "mode": "provider_only",
        "config": {"live_voice": "Kore"},
    }


def test_save_shifu_draft_info_normalizes_removed_tts_fields(
    app: object, monkeypatch: object
) -> None:
    from flaskr.service.shifu import shifu_draft_funcs
    from flaskr.service.shifu.models import DraftShifu

    shifu_bid = "test-save-shifu-tts-normalized"
    owner_bid = "owner-tts-normalized"
    _seed_shifu(app, shifu_bid, owner_bid, Decimal("1.23"))
    _mock_shifu_permissions(monkeypatch)

    captured: dict[str, object] = {}

    def _fake_validate_tts_settings_strict(**kwargs: object) -> object:
        captured.update(kwargs)
        return SimpleNamespace(
            provider="minimax",
            model="speech-01-turbo",
            voice_id="voice-1",
            speed=1.2,
            pitch=kwargs["pitch"],
            emotion=kwargs["emotion"],
        )

    monkeypatch.setattr(
        shifu_draft_funcs,
        "validate_tts_settings_strict",
        _fake_validate_tts_settings_strict,
        raising=False,
    )

    shifu_draft_funcs.save_shifu_draft_info(
        app=app,
        user_id=owner_bid,
        shifu_id=shifu_bid,
        shifu_name="Test Shifu",
        shifu_description="desc",
        shifu_avatar="res",
        shifu_keywords=["test"],
        shifu_model="gpt-test",
        shifu_temperature=0.3,
        shifu_price=1.23,
        shifu_system_prompt="",
        base_url="http://localhost:5000",
        tts_enabled=True,
        tts_provider="minimax",
        tts_model="speech-01-turbo",
        tts_voice_id="voice-1",
        tts_speed=1.2,
        tts_pitch=9,
        tts_emotion="happy",
    )

    assert captured["pitch"] == 0
    assert captured["emotion"] == ""

    with app.app_context():
        latest = (
            DraftShifu.query.filter_by(shifu_bid=shifu_bid, deleted=0)
            .order_by(DraftShifu.id.desc())
            .first()
        )
        assert latest is not None
        assert latest.tts_pitch == 0
        assert latest.tts_emotion == ""


def test_save_shifu_draft_info_normalizes_legacy_tts_fields_when_omitted(
    app: object, monkeypatch: object
) -> None:
    from flaskr.service.shifu import shifu_draft_funcs
    from flaskr.service.shifu.models import DraftShifu

    shifu_bid = "test-save-shifu-tts-legacy-omitted"
    owner_bid = "owner-tts-legacy-omitted"
    _seed_shifu(app, shifu_bid, owner_bid, Decimal("1.23"))
    _mock_shifu_permissions(monkeypatch)

    # Existing draft still carries legacy non-default pitch/emotion.
    with app.app_context():
        legacy = (
            DraftShifu.query.filter_by(shifu_bid=shifu_bid, deleted=0)
            .order_by(DraftShifu.id.desc())
            .first()
        )
        legacy.tts_enabled = 1
        legacy.tts_provider = "minimax"
        legacy.tts_model = "speech-01-turbo"
        legacy.tts_voice_id = "voice-1"
        legacy.tts_speed = Decimal("1.20")
        legacy.tts_pitch = 9
        legacy.tts_emotion = "happy"
        dao.db.session.commit()

    def _fake_validate_tts_settings_strict(**kwargs: object) -> object:
        return SimpleNamespace(
            provider=kwargs["provider"],
            model=kwargs["model"],
            voice_id=kwargs["voice_id"],
            speed=kwargs["speed"],
            pitch=kwargs["pitch"],
            emotion=kwargs["emotion"],
        )

    monkeypatch.setattr(
        shifu_draft_funcs,
        "validate_tts_settings_strict",
        _fake_validate_tts_settings_strict,
        raising=False,
    )

    # Caller omits pitch/emotion entirely (frontend no longer sends them).
    shifu_draft_funcs.save_shifu_draft_info(
        app=app,
        user_id=owner_bid,
        shifu_id=shifu_bid,
        shifu_name="Test Shifu",
        shifu_description="desc",
        shifu_avatar="res",
        shifu_keywords=["test"],
        shifu_model="gpt-test",
        shifu_temperature=0.3,
        shifu_price=1.23,
        shifu_system_prompt="",
        base_url="http://localhost:5000",
        tts_enabled=True,
        tts_provider="minimax",
        tts_model="speech-01-turbo",
        tts_voice_id="voice-1",
        tts_speed=1.2,
    )

    with app.app_context():
        latest = (
            DraftShifu.query.filter_by(shifu_bid=shifu_bid, deleted=0)
            .order_by(DraftShifu.id.desc())
            .first()
        )
        assert latest is not None
        assert latest.tts_pitch == 0
        assert latest.tts_emotion == ""


def test_save_shifu_draft_info_persists_default_listen_mode_setting(
    app: object, monkeypatch: object
) -> None:
    from flaskr.service.shifu import shifu_draft_funcs
    from flaskr.service.shifu.models import DraftShifu

    shifu_bid = "test-save-shifu-default-listen"
    owner_bid = "owner-default-listen"
    _seed_shifu(app, shifu_bid, owner_bid, Decimal("1.23"))
    _mock_shifu_permissions(monkeypatch)

    monkeypatch.setattr(
        shifu_draft_funcs,
        "validate_tts_settings_strict",
        lambda **kwargs: SimpleNamespace(
            provider=kwargs["provider"],
            model=kwargs["model"],
            voice_id=kwargs["voice_id"],
            speed=kwargs["speed"],
            pitch=kwargs["pitch"],
            emotion=kwargs["emotion"],
        ),
        raising=False,
    )

    result = shifu_draft_funcs.save_shifu_draft_info(
        app=app,
        user_id=owner_bid,
        shifu_id=shifu_bid,
        shifu_name="Test Shifu",
        shifu_description="desc",
        shifu_avatar="res",
        shifu_keywords=["test"],
        shifu_model="gpt-test",
        shifu_temperature=0.3,
        shifu_price=1.23,
        shifu_system_prompt="",
        base_url="http://localhost:5000",
        tts_enabled=True,
        tts_provider="minimax",
        tts_model="speech-01-turbo",
        tts_voice_id="voice-1",
        tts_speed=1.2,
        default_listen_mode_enabled=True,
    )

    assert result.default_listen_mode_enabled is True

    with app.app_context():
        latest = (
            DraftShifu.query.filter_by(shifu_bid=shifu_bid, deleted=0)
            .order_by(DraftShifu.id.desc())
            .first()
        )
        assert latest is not None
        assert latest.default_listen_mode_enabled == 1


def test_save_shifu_draft_info_clears_default_listen_mode_when_tts_is_disabled(
    app: object, monkeypatch: object
) -> None:
    from flaskr.service.shifu import shifu_draft_funcs
    from flaskr.service.shifu.models import DraftShifu

    shifu_bid = "test-save-shifu-default-listen-disabled"
    owner_bid = "owner-default-listen-disabled"
    _seed_shifu(app, shifu_bid, owner_bid, Decimal("1.23"))
    _mock_shifu_permissions(monkeypatch)

    with app.app_context():
        draft = (
            DraftShifu.query.filter_by(shifu_bid=shifu_bid, deleted=0)
            .order_by(DraftShifu.id.desc())
            .first()
        )
        draft.tts_enabled = 1
        draft.default_listen_mode_enabled = 1
        dao.db.session.commit()

    result = shifu_draft_funcs.save_shifu_draft_info(
        app=app,
        user_id=owner_bid,
        shifu_id=shifu_bid,
        shifu_name="Test Shifu",
        shifu_description="desc",
        shifu_avatar="res",
        shifu_keywords=["test"],
        shifu_model="gpt-test",
        shifu_temperature=0.3,
        shifu_price=1.23,
        shifu_system_prompt="",
        base_url="http://localhost:5000",
        tts_enabled=False,
    )

    assert result.default_listen_mode_enabled is False

    with app.app_context():
        latest = (
            DraftShifu.query.filter_by(shifu_bid=shifu_bid, deleted=0)
            .order_by(DraftShifu.id.desc())
            .first()
        )
        assert latest is not None
        assert latest.tts_enabled == 0
        assert latest.default_listen_mode_enabled == 0


@pytest.mark.parametrize(
    "invalid_value",
    ["yes", "", " true ", "TRUE", 1, 0, [], {}],
)
def test_save_shifu_detail_route_rejects_invalid_default_listen_mode_enabled(
    app: object, test_client: object, monkeypatch: object, invalid_value: object
) -> None:
    shifu_bid = "test-save-shifu-default-listen-invalid"
    owner_bid = "owner-default-listen-invalid"
    _seed_shifu(app, shifu_bid, owner_bid, Decimal("1.23"))
    _mock_route_user(monkeypatch, owner_bid)
    _mock_route_permission(monkeypatch, {"edit": True})

    response = test_client.post(
        f"/api/shifu/shifus/{shifu_bid}/detail",
        json={"default_listen_mode_enabled": invalid_value},
        headers={"Token": "test-token"},
    )
    payload = response.get_json(force=True)

    assert response.status_code == 200
    assert payload["code"] != 0


def test_get_draft_meta_route_serializes_utc_timestamp(
    app: object, test_client: object, monkeypatch: object
) -> None:
    from flaskr.service.shifu.models import DraftOutlineItem

    shifu_bid = "test-draft-meta-timezone"
    owner_bid = "owner-draft-meta-timezone"
    outline_bid = "lesson-draft-meta-timezone"
    _seed_shifu(app, shifu_bid, owner_bid, Decimal("1.00"))
    _mock_route_user(monkeypatch, owner_bid)

    with app.app_context():
        DraftOutlineItem.query.filter_by(
            shifu_bid=shifu_bid,
            outline_item_bid=outline_bid,
        ).delete()
        dao.db.session.add(
            DraftOutlineItem(
                shifu_bid=shifu_bid,
                outline_item_bid=outline_bid,
                title="Lesson",
                content="content",
                updated_user_bid=owner_bid,
                created_user_bid=owner_bid,
                updated_at=datetime(2026, 6, 30, 5, 37, 42),
                created_at=datetime(2026, 6, 30, 5, 37, 42),
            )
        )
        dao.db.session.commit()

    response = test_client.get(
        f"/api/shifu/shifus/{shifu_bid}/draft-meta?outline_bid={outline_bid}",
        headers={"Token": "test-token"},
    )
    payload = response.get_json(force=True)

    assert response.status_code == 200
    assert payload["code"] == 0
    assert payload["data"]["updated_at"] == "2026-06-30T05:37:42Z"


def test_get_draft_meta_route_allows_view_only_permission(
    app: object, test_client: object, monkeypatch: object
) -> None:
    from flaskr.service.shifu.models import DraftOutlineItem

    shifu_bid = "test-draft-meta-view-only"
    owner_bid = "owner-draft-meta-view-only"
    shared_user_bid = "shared-draft-meta-view-only"
    outline_bid = "lesson-draft-meta-view-only"
    _seed_shifu(app, shifu_bid, owner_bid, Decimal("1.00"))
    _mock_route_user(monkeypatch, shared_user_bid)
    _mock_route_permission(monkeypatch, {"view": True, "edit": False})

    with app.app_context():
        DraftOutlineItem.query.filter_by(
            shifu_bid=shifu_bid,
            outline_item_bid=outline_bid,
        ).delete()
        dao.db.session.add(
            DraftOutlineItem(
                shifu_bid=shifu_bid,
                outline_item_bid=outline_bid,
                title="Lesson",
                content="content",
                updated_user_bid=owner_bid,
                created_user_bid=owner_bid,
                updated_at=datetime(2026, 7, 2, 10, 0, 0),
                created_at=datetime(2026, 7, 2, 10, 0, 0),
            )
        )
        dao.db.session.commit()

    response = test_client.get(
        f"/api/shifu/shifus/{shifu_bid}/draft-meta?outline_bid={outline_bid}",
        headers={"Token": "test-token"},
    )
    payload = response.get_json(force=True)

    assert response.status_code == 200
    assert payload["code"] == 0
    assert payload["data"]["updated_at"] == "2026-07-02T10:00:00Z"


def test_numbered_save_uses_original_fields_and_supports_live_roundtrip(
    app: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    from flaskr.api.llm import model_selection
    from flaskr.service.learn.live_ask_config import GEMINI_LIVE_MODEL_ID
    from flaskr.service.shifu import shifu_draft_funcs as module
    from flaskr.service.shifu.models import DraftShifu

    mapping = {
        "LLM_MODEL_1_NAME": "Default",
        "LLM_MODEL_1_ID": "physical-1",
        "LLM_MODEL_3_NAME": "Third",
        "LLM_MODEL_3_ID": "physical-3",
    }
    monkeypatch.setattr(
        model_selection,
        "get_config",
        lambda key, default=None: mapping.get(key, default),
    )
    _seed_shifu(app, "selection-save-course", "selection-owner", Decimal(1))
    _mock_shifu_permissions(monkeypatch)
    with app.app_context():

        def save(**kwargs: object) -> object:
            defaults = {
                "shifu_name": None,
                "shifu_description": None,
                "shifu_avatar": None,
                "shifu_keywords": None,
                "shifu_model": None,
                "shifu_temperature": None,
                "shifu_price": None,
                "shifu_system_prompt": None,
            }
            defaults.update(kwargs)
            return module.save_shifu_draft_info(
                app=app,
                user_id="selection-owner",
                shifu_id="selection-save-course",
                base_url="http://localhost",
                **defaults,
            )

        result = save(shifu_model="3", ask_model="1")
        assert result.model == "3"
        assert result.ask_model == "1"
        row = (
            DraftShifu.query.filter_by(shifu_bid="selection-save-course", deleted=0)
            .order_by(DraftShifu.id.desc())
            .first()
        )
        assert row.llm == "3"
        assert row.ask_llm == "1"
        first_id = row.id
        assert save().model == "3"
        assert save(shifu_model="other-legacy").model == "1"
        result = save(ask_model=GEMINI_LIVE_MODEL_ID)
        assert result.ask_model == GEMINI_LIVE_MODEL_ID
        assert result.follow_up_mode == "live_voice"
        result = save(ask_model="1")
        assert result.follow_up_mode == "text"
        assert result.ask_model == "1"
        assert result.model == "1"
        assert db_latest_id("selection-save-course") > first_id
        # An explicit default selection stores model 1 in the existing fields.
        result = save(shifu_model="", ask_model="")
        assert result.model == "1"
        assert result.ask_model == "1"


def db_latest_id(bid: str) -> int:
    from flaskr.service.shifu.models import DraftShifu

    return (
        DraftShifu.query.filter_by(shifu_bid=bid, deleted=0)
        .order_by(DraftShifu.id.desc())
        .first()
        .id
    )


@pytest.mark.parametrize("original", ["", " \t", "legacy-id", "fast", "9"])
def test_detail_read_and_unrelated_save_preserve_original_model_values(
    app: object, monkeypatch: pytest.MonkeyPatch, original: str
) -> None:
    from uuid import uuid4

    from flaskr.api.llm import model_selection
    from flaskr.service.shifu import shifu_draft_funcs as module
    from flaskr.service.shifu.models import DraftShifu

    bid = uuid4().hex
    _seed_shifu(app, bid, "preserve-owner", Decimal(1))
    _mock_shifu_permissions(monkeypatch)
    monkeypatch.setattr(module, "check_text_with_risk_control", lambda *_args: None)
    config = {"LLM_MODEL_1_NAME": "Everyday", "LLM_MODEL_1_ID": "private/model"}
    monkeypatch.setattr(
        model_selection,
        "get_config",
        lambda key, default=None: config.get(key, default),
    )
    with app.app_context():
        row = DraftShifu.query.filter_by(shifu_bid=bid).one()
        row.llm = original
        row.ask_llm = original
        dao.db.session.commit()
        row_id, updated_at = row.id, row.updated_at
        detail = module.return_shifu_draft_dto(row, "", readonly=False)
        assert detail.model == detail.ask_model == "1"
        assert detail.model_fallback
        assert detail.ask_model_fallback
        assert detail.model_display_name == detail.ask_model_display_name == "Everyday"
        assert "private/model" not in str(detail.__json__())
        assert row.llm == row.ask_llm == original
        assert row.updated_at == updated_at
        assert row not in dao.db.session.dirty
        saved = module.save_shifu_draft_info(
            app,
            "preserve-owner",
            bid,
            shifu_name="Renamed",
            shifu_description=None,
            shifu_avatar=None,
            shifu_keywords=None,
            shifu_model=None,
            shifu_temperature=None,
            shifu_price=None,
            shifu_system_prompt=None,
            base_url="",
        )
        assert saved.model_fallback
        assert saved.ask_model_fallback
        latest = module.get_latest_shifu_draft(bid)
        assert latest.id != row_id
        assert latest.llm == latest.ask_llm == original
        assert dao.db.session.get(DraftShifu, row_id).updated_at == updated_at
        assert latest.title == "Renamed"


@pytest.mark.parametrize("selection", [None, "", "old-model", "9"])
def test_explicit_invalid_api_selections_write_number_one(
    app: object, test_client: object, monkeypatch: pytest.MonkeyPatch, selection: object
) -> None:
    from uuid import uuid4

    from flaskr.service.shifu import shifu_draft_funcs as module

    bid = uuid4().hex
    _seed_shifu(app, bid, "explicit-owner", Decimal(1))
    _mock_shifu_permissions(monkeypatch)
    _mock_route_user(monkeypatch, "explicit-owner")
    _mock_route_permission(monkeypatch, {"view": True, "edit": True})
    monkeypatch.setattr(module, "check_text_with_risk_control", lambda *_args: None)
    response = test_client.post(
        f"/api/shifu/shifus/{bid}/detail",
        headers={"Token": "test-token"},
        json={"model": selection, "ask_model": selection},
    )
    assert response.get_json(force=True)["code"] == 0
    with app.app_context():
        latest = module.get_latest_shifu_draft(bid)
        assert latest.llm == latest.ask_llm == "1"


def test_dictation_settings_read_write_and_preserve_removed_slot(
    app: object, test_client: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    from uuid import uuid4

    from flaskr.api.dictation import register_dictation_catalog
    from flaskr.dao.uow import unit_of_work
    from flaskr.service.learn.live_ask_config import GEMINI_LIVE_MODEL_ID
    from flaskr.service.shifu import shifu_draft_funcs as module
    from flaskr.service.shifu.consts import ASK_MODE_DISABLE

    bid = uuid4().hex
    owner = "dictation-owner"
    _seed_shifu(app, bid, owner, Decimal(1))
    _mock_shifu_permissions(monkeypatch)
    _mock_route_user(monkeypatch, owner)
    _mock_route_permission(monkeypatch, {"view": True, "edit": True})
    monkeypatch.setattr(module, "check_text_with_risk_control", lambda *_args: None)
    legacy_ask = {
        "provider": "llm",
        "mode": "provider_only",
        "config": {"live_voice": "retired-voice"},
    }
    with app.app_context(), unit_of_work():
        draft = module.get_latest_shifu_draft(bid)
        draft.ask_enabled_status = ASK_MODE_DISABLE
        draft.ask_llm = GEMINI_LIVE_MODEL_ID
        draft.ask_llm_system_prompt = "Use the course glossary."
        draft.ask_provider_config = json.dumps(legacy_ask)
    for name, value in {
        "DICTATION_ENABLED": True,
        "DICTATION_MODEL_1_ID": "openai/test-default",
        "DICTATION_MODEL_3_ID": "unregistered/test-unusable",
        "OPENAI_API_KEY": "sandbox-key",
        "OPENAI_BASE_URL": "https://speech.invalid/v1",
    }.items():
        monkeypatch.setitem(app.config, name, value)
    monkeypatch.setitem(app.extensions, "dictation_catalog", None)
    register_dictation_catalog(app)
    url = f"/api/shifu/shifus/{bid}/detail"
    headers = {"Token": "test-token"}

    def save(**fields: object) -> dict:
        response = test_client.post(url, headers=headers, json=fields).get_json()
        assert response["code"] == 0, response
        return response["data"]

    initial = test_client.get(url, headers=headers).get_json()["data"]
    assert initial["dictation_enabled"] is False
    assert initial["dictation_model_slot"] == "1"

    selected = save(dictation_enabled=True, dictation_model_slot="3")
    assert selected["dictation_enabled"] is True
    assert selected["dictation_model_slot"] == selected["dictation_model_index"] == "3"
    assert selected["dictation_model_fallback"] is False
    assert selected["ask_enabled_status"] == ASK_MODE_DISABLE
    assert selected["ask_model"] == GEMINI_LIVE_MODEL_ID
    assert selected["ask_system_prompt"] == "Use the course glossary."
    assert selected["ask_provider_config"] == legacy_ask

    monkeypatch.setitem(app.config, "DICTATION_MODEL_3_ID", "")
    register_dictation_catalog(app)
    read = test_client.get(url, headers=headers).get_json()["data"]
    renamed = save(name="Different title")
    for result in (read, renamed):
        assert result["dictation_enabled"] is True
        assert result["dictation_model_slot"] == "3"
        assert result["dictation_model_index"] == "1"
        assert result["dictation_model_fallback"] is True
        assert "openai/test-default" not in str(result)

    assert save(dictation_enabled=False)["dictation_model_slot"] == "3"
    assert save(dictation_enabled=True)["dictation_model_slot"] == "3"
    accepted = save(dictation_model_slot="1")
    assert accepted["dictation_model_slot"] == accepted["dictation_model_index"] == "1"
    assert accepted["dictation_model_fallback"] is False
    invalid = test_client.post(
        url, headers=headers, json={"dictation_model_slot": "openai/test-default"}
    ).get_json()
    assert invalid["code"] != 0
