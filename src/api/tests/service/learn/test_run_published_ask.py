"""Keep Ask settings and prompts on the publication a request binds to."""

from __future__ import annotations

import json
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from flaskr.api.llm import markdownflow_model, model_selection
from flaskr.common.i18n_utils import resolve_markdownflow_output_language
from flaskr.dao import db
from flaskr.dao.uow import unit_of_work
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.service.learn import routes
from flaskr.service.learn.ask import ask_run
from flaskr.service.learn.ask import handler as handle_input_ask
from flaskr.service.learn.ask.providers import (
    AskProviderError,
    AskProviderRuntime,
    AskProviderTimeoutError,
)
from flaskr.service.learn.utils_v2 import get_ask_info_v2
from flaskr.service.shifu import shifu_publish_funcs
from flaskr.service.shifu.consts import ASK_MODE_ENABLE
from flaskr.service.shifu.models import DraftOutlineItem, DraftShifu, PublishedShifu
from flaskr.service.shifu.shifu_struct_manager import get_shifu_struct
from flaskr.util.prompt_loader import load_prompt_template
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Query

from tests.service.learn import published_course as revision
from tests.service.learn.agent.test_gateway_model import FakeChunk

runtime_dependencies = revision.runtime_dependencies


@pytest.fixture
def ask_dependencies(
    monkeypatch: pytest.MonkeyPatch, runtime_dependencies: object
) -> SimpleNamespace:
    _ = runtime_dependencies
    calls = SimpleNamespace(
        guardrails=[],
        providers=[],
        llm=[],
        run_guardrail=handle_input_ask._run_guardrail,
    )

    def guardrail(*args: object, **_kwargs: object) -> list:
        calls.guardrails.append(args[8])
        return []

    def fake_chat(*_args: object, **kwargs: object) -> object:
        calls.llm.append(kwargs)
        yield SimpleNamespace(result="Answer")

    def fake_provider(**kwargs: object) -> object:
        calls.providers.append(kwargs)
        # Exercise the same runtime factory used by retrieval providers, so
        # selected model, temperature and the assembled prompt reach the LLM.
        for response in kwargs["runtime"].llm_stream_factory():
            yield SimpleNamespace(content=response.result)

    def fake_gateway_chat(*_args: object, **kwargs: object) -> object:
        # 2.0 courses answer through the memory-aware gateway model.
        calls.llm.append(kwargs)
        yield FakeChunk(result="Answer", finish_reason="stop")

    monkeypatch.setattr(handle_input_ask, "_run_guardrail", guardrail)
    monkeypatch.setattr(handle_input_ask, "chat_llm", fake_chat)
    monkeypatch.setattr(markdownflow_model, "chat_llm", fake_gateway_chat)
    monkeypatch.setattr(handle_input_ask, "stream_ask_provider_response", fake_provider)
    monkeypatch.setattr(handle_input_ask, "AskProviderRuntime", AskProviderRuntime)
    monkeypatch.setattr(handle_input_ask, "AskProviderError", AskProviderError)
    monkeypatch.setattr(
        handle_input_ask, "AskProviderTimeoutError", AskProviderTimeoutError
    )
    monkeypatch.setattr(
        handle_input_ask,
        "stream_provider_with_langfuse",
        lambda **kwargs: kwargs["provider_stream"],
    )
    monkeypatch.setattr(
        handle_input_ask, "update_langfuse_trace", lambda *_a, **_k: None
    )
    monkeypatch.setattr(
        handle_input_ask, "update_langfuse_observation", lambda *_a, **_k: None
    )
    monkeypatch.setattr(
        model_selection,
        "get_configured_model_slots",
        lambda: [
            {"index": "1", "model": "configured-1"},
            {"index": "8", "model": "configured-8"},
        ],
    )
    monkeypatch.setattr(
        model_selection, "resolve_model_slot", lambda index: f"configured-{index}"
    )
    return calls


def _configure_ask(
    app: object, course: SimpleNamespace, *, label: str, model: str, temperature: str
) -> dict:
    provider_config = {
        "provider": "get_biji_knowledge" if label == "Old" else "dify",
        "mode": "provider_only" if label == "Old" else "provider_then_llm",
        "config": {"topic_id": label, "api_key": "test-key"},
    }
    with app.app_context(), unit_of_work():
        draft = DraftShifu.query.filter_by(shifu_bid=course.course_bid, deleted=0).one()
        draft.llm_system_prompt = f"{label} course teaching prompt"
        draft.ask_llm = model
        draft.ask_llm_temperature = Decimal(temperature)
        draft.ask_llm_system_prompt = (
            f"{label} course Ask prompt::{{shifu_system_message}}"
        )
        draft.ask_enabled_status = ASK_MODE_ENABLE
        draft.ask_provider_config = json.dumps(provider_config)
        outline = DraftOutlineItem.query.filter_by(
            outline_item_bid=course.outline_bid, deleted=0
        ).one()
        outline.ask_llm_system_prompt = (
            f"{label} lesson Ask prompt::{{shifu_system_message}}"
        )
        outline.ask_enabled_status = ASK_MODE_ENABLE
    return provider_config


def _bound(app: object, course: SimpleNamespace, *, preview: bool = False) -> object:
    """Return the structure a request binds to, the way a question resolves it."""
    return SimpleNamespace(
        _struct=get_shifu_struct(app, course.course_bid, preview),
        _shifu_model=DraftShifu if preview else PublishedShifu,
    )


def _mock_ask_services(
    monkeypatch: pytest.MonkeyPatch, course: SimpleNamespace
) -> None:
    monkeypatch.setattr(
        ask_run,
        "create_trace_with_root_span",
        lambda **_kwargs: (MagicMock(), None),
    )
    monkeypatch.setattr(ask_run, "get_langfuse_client", lambda: None)
    monkeypatch.setattr(ask_run, "finalize_langfuse_trace", lambda **_k: None)
    monkeypatch.setattr(
        ask_run,
        "load_memory",
        lambda *_args, **_kwargs: SimpleNamespace(as_variables=dict),
    )
    monkeypatch.setattr(
        ask_run,
        "load_user_aggregate",
        lambda _bid: SimpleNamespace(
            user_id=course.user_bid, mobile="", email="learner@example.com"
        ),
    )


def _ask(
    app: object,
    monkeypatch: pytest.MonkeyPatch,
    course: SimpleNamespace,
    *,
    preview: bool,
) -> list:
    _mock_ask_services(monkeypatch, course)
    return list(
        ask_run.ask_events(
            app,
            user_bid=course.user_bid,
            outline_bid=course.outline_bid,
            user_input={"input": "Explain this"},
            reload_generated_block_bid=None,
            reload_element_bid=None,
            listen=False,
            learning_mode="read",
            preview_mode=preview,
            stop_event=None,
        )
    )


@pytest.mark.parametrize("starts_in_draft", [False, True])
def test_ask_uses_first_source_across_entry_points(
    app: object,
    monkeypatch: pytest.MonkeyPatch,
    ask_dependencies: SimpleNamespace,
    starts_in_draft: bool,
) -> None:
    course = revision._seed_course(app)
    old_provider = _configure_ask(app, course, label="Old", model="1", temperature="0")
    shifu_publish_funcs.publish_shifu_draft(
        app, course.user_bid, course.course_bid, "", sync_summary=True
    )
    draft_provider = _configure_ask(
        app, course, label="Draft", model="8", temperature="0.7"
    )
    with app.app_context():
        source = _bound(app, course, preview=starts_in_draft)
        for is_preview in (starts_in_draft, not starts_in_draft):
            _ask(app, monkeypatch, course, preview=is_preview)
        assert len(ask_dependencies.guardrails) == 2
        for info in ask_dependencies.guardrails:
            assert info.ask_model == ("8" if starts_in_draft else "1")
            assert info.model_args == {
                "temperature": Decimal("0.7" if starts_in_draft else "0")
            }
            assert info.ask_provider_config == (
                draft_provider if starts_in_draft else old_provider
            )
            assert info.usage_metadata["model_selection_table"] == (
                DraftShifu.__tablename__
                if starts_in_draft
                else PublishedShifu.__tablename__
            )
            assert info.usage_metadata["model_selection_record_id"] == source._struct.id
        for call in ask_dependencies.llm:
            prompt = call["messages"][0]["content"]
            assert ("Draft course teaching prompt" in prompt) is starts_in_draft
            assert ("Old course teaching prompt" in prompt) is not starts_in_draft


@pytest.mark.parametrize(
    ("missing_part", "error_key"),
    [
        ("course", "server.shifu.shifuNotFound"),
        ("outline", "server.shifu.outlineItemNotFound"),
    ],
)
def test_missing_ask_bound_row_returns_business_error(
    app: object, runtime_dependencies: object, missing_part: str, error_key: str
) -> None:
    _ = runtime_dependencies
    course = revision._seed_course(app)
    with app.app_context():
        context = _bound(app, course)
        node = (
            context._struct if missing_part == "course" else context._struct.children[0]
        )
        node.id = -1
        with pytest.raises(AppError) as error:
            get_ask_info_v2(
                app, course.course_bid, course.outline_bid, "", struct=context._struct
            )
        assert error.value.code == ERROR_CODE[error_key]


@pytest.mark.parametrize("preview", [False, True])
def test_ask_does_not_revive_a_deleted_course(
    app: object, runtime_dependencies: object, preview: bool
) -> None:
    _ = runtime_dependencies
    course = revision._seed_course(app)
    with app.app_context():
        context = _bound(app, course, preview=preview)
        with unit_of_work():
            context._shifu_model.query.filter_by(shifu_bid=course.course_bid).update(
                {"deleted": 1}
            )
        with pytest.raises(AppError) as error:
            get_ask_info_v2(
                app,
                course.course_bid,
                course.outline_bid,
                "",
                preview,
                struct=context._struct,
            )
        assert error.value.code == ERROR_CODE["server.shifu.shifuNotFound"]


def test_retired_ask_preview_does_not_use_latest_draft(
    app: object, runtime_dependencies: object
) -> None:
    _ = runtime_dependencies
    course = revision._seed_course(app)
    with app.app_context():
        preview = _bound(app, course, preview=True)
        with unit_of_work():
            DraftShifu.query.filter_by(id=preview._struct.id).update({"deleted": 1})
            db.session.add(DraftShifu(shifu_bid=course.course_bid, ask_llm="8"))
        with pytest.raises(AppError) as error:
            get_ask_info_v2(
                app,
                course.course_bid,
                course.outline_bid,
                "",
                is_preview=True,
                struct=preview._struct,
            )
        assert error.value.code == ERROR_CODE["server.shifu.shifuNotFound"]


@pytest.mark.parametrize("mismatched_part", ["course", "outline"])
def test_ask_rejects_physical_row_from_another_course(
    app: object, runtime_dependencies: object, mismatched_part: str
) -> None:
    _ = runtime_dependencies
    course = revision._seed_course(app)
    other_course = revision._seed_course(app)
    with app.app_context():
        context = _bound(app, course)
        other = _bound(app, other_course)
        if mismatched_part == "course":
            context._struct.id = other._struct.id
            error_key = "server.shifu.shifuNotFound"
        else:
            context._struct.children[0].id = other._struct.children[0].id
            error_key = "server.shifu.outlineItemNotFound"
        with pytest.raises(AppError) as error:
            get_ask_info_v2(
                app, course.course_bid, course.outline_bid, "", struct=context._struct
            )
        assert error.value.code == ERROR_CODE[error_key]


def test_ask_configuration_database_error_propagates(
    app: object, monkeypatch: pytest.MonkeyPatch, runtime_dependencies: object
) -> None:
    _ = runtime_dependencies
    course = revision._seed_course(app)
    with app.app_context():
        context = _bound(app, course)
        failure = OperationalError("SELECT question", {}, RuntimeError("DB failure"))

        def fail_query(_query: object) -> None:
            raise failure

        monkeypatch.setattr(Query, "first", fail_query)
        with pytest.raises(OperationalError) as error:
            get_ask_info_v2(
                app, course.course_bid, course.outline_bid, "", struct=context._struct
            )
        assert error.value is failure


@pytest.mark.parametrize(
    ("legacy", "locale", "question"),
    [
        (True, "zh-CN", "在哪里输入我学习 AI 的诉求"),
        (False, "zh-CN", "在哪里输入我学习 AI 的诉求"),
        (False, "en-US", "Where can I share my learning preferences?"),
        (False, "fr-FR", "Où puis-je préciser mes objectifs d’apprentissage ?"),
    ],
)
def test_learning_requests_reach_published_ask(
    app: object,
    monkeypatch: pytest.MonkeyPatch,
    ask_dependencies: SimpleNamespace,
    test_client: object,
    legacy: bool,
    locale: str,
    question: str,
) -> None:
    """Check the actual model input for existing and newly published lessons."""
    course = revision._seed_course(app, publish=False)
    _configure_ask(app, course, label="Old", model="1", temperature="0")
    template = load_prompt_template("ask")
    if legacy:
        template = (
            """**你的任务变更为只回答用户的问题**
# 回答规则
- 如果用户的提问与教学平台有关（比如：平台使用问题；售卖、订单、退费等；账号、密码、登录等），请耐心地告知用户在微信搜索并关注「AI师傅」服务号，联系人工客服处理。
- 如果用户的提问与已学过的内容有关，请根据已学过的内容进行回答。已学过的内容在<learned></learned>两个标签中间
{knowledge_rule}
- 如果用户的提问与已学内容无关，但和尚未学习的内容有关，请做简单解答，并告知后续学习中可以了解这个问题。尚未学习的内容在<unlearned></unlearned>两个标签中间
- 如果用户的提问和以上内容都无关，请友好地拒绝回答，并请用户专注在课程内容的学习上。
- 如果用户要修改昵称、风格、背景等个性化信息，请在页面的个人中心手动设置。

"""
            + "# 课程内容"
            + template.partition("# 课程内容")[2]
        )
    with app.app_context(), unit_of_work():
        draft = DraftShifu.query.filter_by(shifu_bid=course.course_bid).one()
        draft.use_learner_language = 1
        lesson = DraftOutlineItem.query.filter_by(
            outline_item_bid=course.outline_bid
        ).one()
        lesson.ask_llm_system_prompt = shifu_publish_funcs._make_ask_prompt(
            app, template, "Learned example", "Upcoming example"
        )
    shifu_publish_funcs.publish_shifu_draft(
        app, course.user_bid, course.course_bid, "", sync_summary=True
    )
    _mock_ask_services(monkeypatch, course)
    user = SimpleNamespace(
        user_id=course.user_bid, is_creator=True, is_operator=False, language=locale
    )
    monkeypatch.setattr("flaskr.route.user.validate_user", lambda *_: user)
    monkeypatch.setattr(routes, "is_builtin_demo_shifu", lambda *_: True)
    response = test_client.put(
        f"/api/learn/shifu/{course.course_bid}/run/{course.outline_bid}",
        headers={"Token": "test-token", "Accept-Language": locale},
        json={
            "input_type": "ask",
            "input": {"input": [question]},
            "language": locale,
            "listen": False,
        },
    )
    assert "Answer" in response.get_data(as_text=True)
    messages = ask_dependencies.llm[0]["messages"]
    assert question in messages[-1]["content"]
    prompt = messages[0]["content"]
    language = resolve_markdownflow_output_language(locale)
    assert f"IMPORTANT: You MUST respond in {language}." in prompt
    assert "服务号" not in prompt
    assert "微信" not in prompt
    assert "昵称、风格" not in prompt
    assert "服务号" not in ask_dependencies.guardrails[0].ask_prompt
    assert "Learned example" in prompt
    assert "Upcoming example" in prompt
    assert "right here in a follow-up question" in prompt
    assert "explicitly ask you to remember reasonable requests" in prompt
    assert "remembered for this course" in prompt
    assert "Never promise permanent or cross-course memory" in prompt
    assert "Only confirm a save after a successful tool result" in prompt
    assert "try to follow them in later lessons" in prompt
    assert "Without the tool, do not promise storage" in prompt
    assert "platform support" in prompt
