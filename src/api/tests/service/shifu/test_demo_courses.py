"""Verify built-in demo courses are identified without false matches."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from flask import Flask
from flaskr import dao
from flaskr.service.shifu.demo_courses import (
    get_demo_course_content_language,
    get_demo_course_title_language,
    is_builtin_demo_shifu,
)
from flaskr.service.shifu.models import PublishedShifu
from markdownflow import InteractionParser, MarkdownFlowDocument

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture
def demo_course_app() -> Iterator[Flask]:
    app = Flask(__name__)
    app.testing = True
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_BINDS={
            "ai_shifu_saas": "sqlite:///:memory:",
            "ai_shifu_admin": "sqlite:///:memory:",
        },
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        TZ="UTC",
    )
    dao.db.init_app(app)
    with app.app_context():
        dao.db.create_all()
        yield app
        dao.db.session.remove()
        dao.db.drop_all()


def test_is_builtin_demo_shifu_matches_configured_demo_id(
    demo_course_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.shifu.demo_courses.get_dynamic_config",
        lambda key, default="": (
            "demo-configured-1" if key == "DEMO_SHIFU_BID" else default
        ),
    )

    assert is_builtin_demo_shifu(demo_course_app, "demo-configured-1") is True


def test_demo_course_title_language_uses_exact_configured_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configured = {
        "DEMO_SHIFU_BID": "demo-zh",
        "DEMO_EN_SHIFU_BID": "demo-en",
    }
    monkeypatch.setattr(
        "flaskr.service.shifu.demo_courses.get_dynamic_config",
        lambda key, default="": configured.get(key, default),
    )

    assert get_demo_course_title_language("demo-en") == "en-US"
    assert get_demo_course_title_language("demo-zh") == "zh-CN"
    assert get_demo_course_title_language("other-course") is None
    assert get_demo_course_title_language("") is None

    configured["DEMO_EN_SHIFU_BID"] = "demo-zh"
    assert get_demo_course_title_language("demo-zh") is None


def test_demo_course_content_language_uses_exact_configured_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configured = {
        "DEMO_SHIFU_BID": "demo-zh",
        "DEMO_EN_SHIFU_BID": "demo-en",
    }
    monkeypatch.setattr(
        "flaskr.service.shifu.demo_courses.get_dynamic_config",
        lambda key, default="": configured.get(key, default),
    )

    assert get_demo_course_content_language("demo-en") == "en-US"
    assert get_demo_course_content_language("demo-zh") == "zh-CN"
    assert get_demo_course_content_language("other-course") is None
    assert get_demo_course_content_language("") is None

    configured["DEMO_EN_SHIFU_BID"] = "demo-zh"
    assert get_demo_course_content_language("demo-zh") is None


def test_is_builtin_demo_shifu_matches_system_title_fallback(
    demo_course_app: Flask,
) -> None:
    with demo_course_app.app_context():
        dao.db.session.add(
            PublishedShifu(
                shifu_bid="demo-fallback-1",
                title="AI-Shifu Creation Guide",
                created_user_bid="system",
            )
        )
        dao.db.session.commit()

    assert is_builtin_demo_shifu(demo_course_app, "demo-fallback-1") is True


def test_is_builtin_demo_shifu_excludes_other_system_courses(
    demo_course_app: Flask,
) -> None:
    with demo_course_app.app_context():
        dao.db.session.add(
            PublishedShifu(
                shifu_bid="system-course-1",
                title="Custom System Course",
                created_user_bid="system",
            )
        )
        dao.db.session.commit()

    assert is_builtin_demo_shifu(demo_course_app, "system-course-1") is False


def test_cn_demo_does_not_advertise_retired_style_variable() -> None:
    demo_path = Path(__file__).parents[3] / "demo_shifus" / "cn_demo.json"
    demo = json.loads(demo_path.read_text(encoding="utf-8"))

    assert "{{sys_user_style}} ：用户偏好的内容风格" not in json.dumps(
        demo,
        ensure_ascii=False,
    )


def test_cn_demo_teaches_answer_references_in_its_literal_examples() -> None:
    demo_path = Path(__file__).parents[3] / "demo_shifus" / "cn_demo.json"
    demo = json.loads(demo_path.read_text(encoding="utf-8"))
    lessons = {item["title"]: item["content"] for item in demo["outline_items"]}
    for title in ("掌握 MarkdownFlow", "怎么加强课程的个性化"):
        lesson = lessons[title]
        assert "变量" not in lesson
        assert "UNKNOWN" not in lesson
        assert "{{variable_name}}" not in lesson
        # Check a copyable example, independently of the demo's own saved answers.
        examples = lesson.split("```")[1::2]
        assert any(
            "?[{{ 你想学习什么？ }}" in example
            and "根据 {{ 你想学习什么？ }}" in example
            for example in examples
        )


@pytest.mark.parametrize(
    ("filename", "expected_count", "ending"),
    [("cn_demo.json", 24, "？"), ("en_demo.json", 5, "?")],
)
def test_demo_questions_use_learner_wording_and_references_match(
    filename: str, expected_count: int, ending: str
) -> None:
    """These two demos teach authors to ask full questions and reuse the exact text."""
    path = Path(__file__).parents[3] / "demo_shifus" / filename
    demo = json.loads(path.read_text(encoding="utf-8"))
    texts = [demo["shifu"]["llm_system_prompt"]]
    texts.extend(item["content"] for item in demo["outline_items"])
    parser = InteractionParser()
    questions = []
    references = set()
    for text in texts:
        for block in MarkdownFlowDocument(text).get_all_blocks():
            if not block.is_interaction:
                references.update(
                    MarkdownFlowDocument(block.content).extract_variables()
                )
                continue
            if question := parser.parse(block.content).get("variable"):
                assert question.endswith(ending), question
                assert "_" not in question
                questions.append(question)
    assert len(questions) == len(set(questions)) == expected_count
    assert references - {"sys_user_background"} == set(questions)
