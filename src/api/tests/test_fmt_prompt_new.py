"""Keep MarkdownFlow questions and literal braces out of host formatting."""

from flaskr.service.memory import MemorySnapshot


def test_fmt_prompt_preserves_double_braces(app: object, monkeypatch: object) -> None:
    from flaskr.service.learn import utils_v2

    monkeypatch.setattr(
        utils_v2,
        "load_memory",
        lambda _app, _user_id, _course_id: MemorySnapshot(
            variables={"nickname": "Alice"}
        ),
    )

    with app.app_context():
        prompt = "Literal {{nickname}}, {{ nickname }}, ?[{{ What is {nickname}? }} ...Hint] and {nickname}"
        fmt_prompt = utils_v2.get_fmt_prompt(app, "user-1", "course-1", prompt)
        assert fmt_prompt == prompt.removesuffix("{nickname}") + "Alice"
        assert utils_v2.extract_variables("{{nickname}}") == []


def test_unclosed_example_does_not_swallow_a_later_host_field() -> None:
    from flaskr.service.learn import utils_v2

    template = "Example {{ incomplete\n{shifu_system_message}"
    assert utils_v2.extract_variables(template) == ["shifu_system_message"]
    assert (
        utils_v2.safe_format_template(
            template, {"shifu_system_message": "Course instructions"}
        )
        == "Example {{ incomplete\nCourse instructions"
    )


def test_unmatched_opener_does_not_hide_fields_before_a_later_question() -> None:
    from flaskr.service.learn import utils_v2

    template = "Broken {{ then {goal} and later {{ What is {hidden}? }} end"
    assert utils_v2.extract_variables(template) == ["goal"]
    assert (
        utils_v2.safe_format_template(template, {"goal": "G", "hidden": "H"})
        == "Broken {{ then G and later {{ What is {hidden}? }} end"
    )


def test_complete_question_keeps_inner_fields_when_it_contains_a_literal_opener() -> (
    None
):
    from flaskr.service.learn import utils_v2

    language_prompt = (
        "?[{{ What does {language} mean after `{{`? }} ...Answer] and {language}"
    )
    assert utils_v2.extract_variables(language_prompt) == ["language"]
    assert (
        utils_v2.safe_format_template(language_prompt, {"language": "en-US"})
        == "?[{{ What does {language} mean after `{{`? }} ...Answer] and en-US"
    )

    goal_prompt = "?[{{ Explain {goal} and the {{ opener }} ...Answer]"
    assert utils_v2.extract_variables(goal_prompt) == []
    assert utils_v2.safe_format_template(goal_prompt, {"goal": "G"}) == goal_prompt


def test_fmt_prompt_ignores_invalid_variable_names(
    app: object, monkeypatch: object
) -> None:
    from flaskr.service.learn import utils_v2

    monkeypatch.setattr(
        utils_v2,
        "load_memory",
        lambda _app, _user_id, _course_id: MemorySnapshot(
            variables={"user_name": "Alice"}
        ),
    )

    with app.app_context():
        prompt = "Hello, {user.name}!"
        fmt_prompt = utils_v2.get_fmt_prompt(app, "user-1", "course-1", prompt)
        assert fmt_prompt == "Hello, {user.name}!"
