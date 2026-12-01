"""Verify translation loading, fallback, and locale selection."""

import json
from pathlib import Path

import pytest
from flask import Flask
from flaskr.i18n import (
    _ as t,
)
from flaskr.i18n import (
    _translations,
    clear_language,
    get_locale_labels,
    load_translations,
    set_language,
)


def _shared_i18n_root() -> Path:
    # Resolve repo/src/i18n relative to this test file
    return Path(__file__).resolve().parents[3] / "i18n"


@pytest.fixture(autouse=True)
def _isolate_i18n_state(monkeypatch: object) -> object:
    # SHARED_I18N_ROOT is restored by monkeypatch; the thread-local language
    # set via set_language() must be cleared so later tests (e.g. ask provider
    # adapters asserting en-US messages) are not affected by test order.
    monkeypatch.setenv("SHARED_I18N_ROOT", str(_shared_i18n_root()))
    yield
    clear_language()


def test_load_and_translate_basic() -> None:
    app = Flask(__name__)

    # Load translations from shared JSON
    load_translations(app)

    # Default language is en-US
    set_language("en-US")
    assert t("module.chat.ask") == "Ask"

    # Switch language to zh-CN
    set_language("zh-CN")
    assert t("module.chat.ask") == "追问"


def test_french_language_loads_shared_translations() -> None:
    app = Flask(__name__)

    load_translations(app)

    # Set a supported French language and verify shared JSON is loaded
    set_language("fr-FR")
    assert t("module.chat.ask") == "Demander"


def test_spanish_language_loads_shared_translations() -> None:
    app = Flask(__name__)

    load_translations(app)
    set_language("es-ES")
    assert t("module.chat.ask") == "Preguntar"


def test_german_language_loads_shared_translations() -> None:
    app = Flask(__name__)

    load_translations(app)
    set_language("de-DE")
    assert t("module.chat.ask") == "Nachfragen"


def test_arabic_and_thai_languages_load_shared_translations() -> None:
    app = Flask(__name__)

    load_translations(app)

    set_language("ar-SA")
    assert t("module.chat.ask") == "سؤال متابعة"

    set_language("th-TH")
    assert t("module.chat.ask") == "ถามต่อ"


def test_locale_labels_follow_shared_metadata_order() -> None:
    app = Flask(__name__)

    load_translations(app)

    assert get_locale_labels() == {
        "ar-SA": "العربية",
        "de-DE": "Deutsch",
        "en-US": "English",
        "es-ES": "Español",
        "fr-FR": "Français",
        "th-TH": "ไทย",
        "ur-PK": "اردو",
        "zh-CN": "中文",
    }


def test_spanish_display_label_omits_bracketed_region() -> None:
    app = Flask(__name__)

    load_translations(app)

    labels = get_locale_labels()
    assert labels["es-ES"] == "Español"
    assert not any("(" in label or ")" in label for label in labels.values())

    language_name = json.loads(
        (_shared_i18n_root() / "es-ES" / "common" / "language.json").read_text(
            encoding="utf-8"
        )
    )["name"]
    assert language_name == "Español"


def test_phone_field_label_names_the_number() -> None:
    app = Flask(__name__)

    load_translations(app)

    expected = {
        "ar-SA": "رقم الهاتف",
        "de-DE": "Telefonnummer",
        "en-US": "Phone number",
        "es-ES": "Número de teléfono",
        "fr-FR": "Numéro de téléphone",
        "th-TH": "หมายเลขโทรศัพท์",
        "ur-PK": "فون نمبر",
        "zh-CN": "手机号登录",
    }
    actual = {}
    for locale in expected:
        set_language(locale)
        actual[locale] = t("module.auth.phone")
    assert actual == expected


def test_language_fallback_to_default() -> None:
    app = Flask(__name__)

    load_translations(app)

    # Set an unsupported language and verify fallback to en-US
    set_language("xx-XX")
    assert t("module.chat.ask") == "Ask"


def test_existing_language_missing_key_falls_back_to_default() -> None:
    app = Flask(__name__)

    load_translations(app)

    fr_translations = _translations["fr-FR"]
    removed_normal = fr_translations.pop("module.chat.ask")
    removed_upper = fr_translations.pop("MODULE.CHAT.ASK")

    try:
        set_language("fr-FR")
        assert t("module.chat.ask") == "Ask"
    finally:
        fr_translations["module.chat.ask"] = removed_normal
        fr_translations["MODULE.CHAT.ASK"] = removed_upper


def test_flat_section_namespace_loading() -> None:
    app = Flask(__name__)

    load_translations(app)

    # __flat__ keys should be exposed under their declared namespace
    set_language("en-US")
    assert t("server.common.unknownError") == "Unknown Error"
    assert t("server.common.operationFailed") == "Service error, please try again later"

    set_language("fr-FR")
    assert (
        t("server.common.operationFailed")
        == "Erreur du service, veuillez réessayer plus tard"
    )


def test_urdu_loads_frontend_and_backend_translations() -> None:
    app = Flask(__name__)
    load_translations(app)
    set_language("ur-PK")
    assert t("module.chat.ask") == "مزید پوچھیں"
    assert t("server.user.userNotFound") == "صارف نہیں ملا"
