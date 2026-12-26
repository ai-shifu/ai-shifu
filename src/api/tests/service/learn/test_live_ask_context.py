"""Keep course instructions out of Live while retaining Ask context."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from flask import Flask
from flaskr.service.learn import live_ask_routes as routes
from flaskr.service.learn import utils_v2
from flaskr.service.learn.ask import context
from flaskr.service.learn.gemini_live_token import GeminiLiveHistoryTurn
from flaskr.service.learn.live_ask_session_store import LiveAskSessionBinding
from flaskr.service.memory import MemorySnapshot
from flaskr.util.prompt_loader import load_prompt_template


@pytest.mark.parametrize("preview_mode", [False, True])
@pytest.mark.parametrize("learning_mode", ["read", "listen"])
@pytest.mark.parametrize("language", ["zh-CN", "en-US", "fr-FR"])
@pytest.mark.parametrize(
    "ask_prompt",
    ["", " \n ", "ASK\n{shifu_system_message}", "Ask instructions only."],
)
def test_live_context_omits_course_prompt_and_preserves_ask_context(
    monkeypatch: pytest.MonkeyPatch,
    preview_mode: bool,
    learning_mode: str,
    language: str,
    ask_prompt: str,
) -> None:
    """Both learner and preview sessions omit course-prompt lookup and fallback."""
    app = Flask("live-context-test")
    binding = LiveAskSessionBinding(
        session_bid="session-1",
        user_bid="user-1",
        shifu_bid="course-1",
        outline_bid="lesson-1",
        anchor_element_bid="anchor-1",
        progress_record_bid="progress-1",
        preview_mode=preview_mode,
        origin="https://learn.example.com",
        model=routes.GEMINI_LIVE_MODEL_ID,
        voice_name="Kore",
        language=language,
        learning_mode=learning_mode,
        expires_at_epoch=900,
    )
    captured: dict[str, object] = {}
    history = [
        {"role": "assistant", "content": "Current learning content"},
        {"role": "user", "content": "Earlier question"},
        {"role": "assistant", "content": "Earlier answer"},
    ]

    def reject_course_prompt(*_args: object, **_kwargs: object) -> None:
        pytest.fail("Live must not load or inherit the course system prompt")

    def load_history(**kwargs: object) -> list[dict[str, str]]:
        captured["history_scope"] = kwargs
        return history

    def format_prompt(
        _app: Flask,
        _user_bid: str,
        _shifu_bid: str,
        prompt: str,
        *,
        resolved_profiles: dict[str, object],
    ) -> str:
        captured["profiles"] = resolved_profiles
        captured["base_prompt"] = prompt
        return prompt

    monkeypatch.setattr(
        routes, "resolve_course_system_prompt", reject_course_prompt, raising=False
    )
    monkeypatch.setattr(context, "resolve_course_system_prompt", reject_course_prompt)
    monkeypatch.setattr(
        routes,
        "load_user_aggregate",
        lambda _bid: SimpleNamespace(user_id="user-1", user_bid="user-1", identify=""),
    )
    monkeypatch.setattr(
        context,
        "load_memory",
        lambda *_args, **_kwargs: MemorySnapshot(
            variables={
                "sys_user_nickname": "Alex",
                "sys_user_background": "Synthetic learner background",
            }
        ),
    )
    monkeypatch.setattr(context, "get_fmt_prompt", format_prompt)
    monkeypatch.setattr(context, "load_ask_history", load_history)

    instruction, turns = routes._build_conversation(
        app,
        binding=binding,
        ask_info=SimpleNamespace(ask_prompt=ask_prompt),
    )

    voice_prompt = load_prompt_template("live_ask").strip()
    base_prompt = captured["base_prompt"]
    assert voice_prompt in base_prompt
    assert '"Alex"' in base_prompt
    assert '"Synthetic learner background"' in base_prompt
    assert "{shifu_system_message}" not in instruction
    if ask_prompt.strip() and "{shifu_system_message}" not in ask_prompt:
        assert instruction.startswith(ask_prompt)
    else:
        assert instruction.count(voice_prompt) == 1
        assert '"Synthetic learner background"' in instruction
        if ask_prompt.strip():
            assert instruction.startswith("ASK\n")
    assert "IMPORTANT: You MUST respond in" not in instruction
    assert "sys_user_language" not in captured["profiles"]
    assert "language" not in captured["profiles"]
    assert captured["history_scope"]["anchor_element_bid"] == "anchor-1"
    assert captured["history_scope"]["progress_record_bid"] == "progress-1"
    assert captured["history_scope"]["max_history_messages"] == 20
    assert turns == tuple(
        GeminiLiveHistoryTurn(role=item["role"], text=item["content"])
        for item in history
    )


@pytest.mark.parametrize("resolved_profiles", [{}, {"goal": "practice"}])
def test_ask_reuses_resolved_values_including_empty_values(
    monkeypatch: pytest.MonkeyPatch, resolved_profiles: dict[str, str]
) -> None:
    """Supplied request values prevent fallback reads in both context and formatter."""
    app = Flask("ask-resolved-memory")
    for module in (context, utils_v2):
        monkeypatch.setattr(
            module,
            "load_memory",
            lambda *_args: pytest.fail("Resolved values must not trigger another read"),
        )
    monkeypatch.setattr(context, "load_ask_history", lambda **_kwargs: [])
    with app.app_context():
        result = context.build_ask_conversation_context(
            app,
            user_info=SimpleNamespace(user_id="user-1"),
            shifu_bid="course-1",
            outline_item_bid="outline-1",
            progress_record_bid="progress-1",
            ask_info=SimpleNamespace(ask_prompt=""),
            course_system_prompt="Goal {goal}",
            use_learner_language=False,
            runtime_language="en-US",
            runtime_profiles=resolved_profiles,
        )
    expected_course = "Goal " + resolved_profiles.get("goal", "{goal}")
    assert (
        f"<course_prompt>\n{expected_course}\n</course_prompt>"
        in result.system_instruction
    )


@pytest.mark.parametrize(
    ("legacy_address", "nickname"),
    [
        pytest.param(None, "Alex", id="raw-course"),
        pytest.param("", "Alex", id="legacy-add-nickname"),
        pytest.param(
            "<preferred_address>\n{{sys_user_nickname}}\n</preferred_address>\n",
            "",
            id="legacy-remove-nickname",
        ),
    ],
)
def test_ask_keeps_authored_braces_separate_from_learner_data(
    monkeypatch: pytest.MonkeyPatch,
    legacy_address: str | None,
    nickname: str,
) -> None:
    """Refresh a legacy learner section without expanding matching course text."""
    app = Flask("ask-literal-course")
    monkeypatch.setattr(context, "load_ask_history", lambda **_kwargs: [])
    course = (
        "Greet {{sys_user_nickname}} in {language}.\n"
        "Adapt {{goal}} to {{sys_user_background}}. Ask about {{ missing }}.\n"
        "?[{{ What would you like to learn? }} ...Topic]"
    )
    supplied = course
    if legacy_address is not None:
        # Reproduce the old envelope independently of the current composer.
        supplied = (
            "<composition_contract>\n"
            "<!-- ai-shifu:composed-document-prompt:learner-profile -->\n"
            f"{load_prompt_template('learner_profile_context').strip()}\n"
            "</composition_contract>\n\n"
            f"<course_prompt>\n{course}\n</course_prompt>\n\n"
            f"<learner_context>\n{legacy_address}"
            "<learner_profile>\n{{sys_user_background}}\n</learner_profile>\n"
            "</learner_context>"
        )
    profiles = {
        "sys_user_nickname": nickname,
        "sys_user_background": "Teacher",
        "goal": "Geometry",
        "What would you like to learn?": "Calculus",
    }
    with app.app_context():
        result = context.build_ask_conversation_context(
            app,
            user_info=SimpleNamespace(user_id="user-1"),
            shifu_bid="course-1",
            outline_item_bid="outline-1",
            progress_record_bid="progress-1",
            ask_info=SimpleNamespace(
                ask_prompt="Literal {{shifu_system_message}}.\n{shifu_system_message}"
            ),
            course_system_prompt=supplied,
            use_learner_language=True,
            runtime_language="en-US",
            runtime_profiles=profiles,
        )
    expected_course = course.replace("{language}", "en-US")
    address = '<preferred_address>\n"Alex"\n</preferred_address>\n' if nickname else ""
    for messages in (result.llm_messages, result.provider_messages):
        prompt = messages[0]["content"]
        assert prompt.count("<composition_contract>") == 1
        assert prompt.count("<course_prompt>") == 1
        assert f"<course_prompt>\n{expected_course}\n</course_prompt>" in prompt
        assert prompt.count("<learner_context>") == 1
        assert (
            f"<learner_context>\n{address}"
            '<learner_profile>\n"Teacher"\n</learner_profile>\n</learner_context>'
            in prompt
        )
        assert '"goal":"Geometry"' in prompt.split("<course_memory>")[1]
    assert result.system_instruction.startswith("Literal {{shifu_system_message}}.")
