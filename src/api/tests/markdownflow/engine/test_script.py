"""Script bundling: variable substitution, script syntax detection, prompt assembly."""

import pytest
from markdownflow.engine import (
    ScriptBundle,
    collected_names,
    detect_syntax,
    render_first_prompt,
    substitute_variables,
)
from markdownflow.engine.script import parsed_script, substitution_names
from markdownflow.syntax.parser.output import is_preserved_content_block


def test_detects_each_syntax_marker() -> None:
    assert detect_syntax("intro\n---\nnext")
    assert detect_syntax("ask ?[%{{x}} A | B]")
    assert detect_syntax("?[{{What is your name?}} ...Name]")
    assert detect_syntax("===verbatim===")
    assert detect_syntax("!===\nblock\n!===")


def test_plain_prose_has_no_syntax_markers() -> None:
    assert not detect_syntax(
        "Greet the learner. Ask how they feel. Offer three options."
    )
    assert not detect_syntax("a link ?[text](http://x) is not an interaction")
    assert not detect_syntax("escaped \\?[not one]")
    assert not detect_syntax("A literal {{name}} in prose.")
    assert not detect_syntax("A legacy %{{name}} alone.")


def test_markers_inside_code_fences_are_ignored() -> None:
    assert not detect_syntax("```\n---\n?[x|y]\n{{v}}\n```\nprose")


@pytest.mark.parametrize(
    "example",
    [
        "!====\nUse ?[A | B] for a choice.\n!====",
        "===Ask {{a===b}} ?[A | B]===",
        "!===\n{{\n!===\n}}\nUse ?[A | B] for a choice.\n!===",
    ],
)
def test_preserved_examples_keep_the_whole_lesson_on_notation(example: str) -> None:
    assert is_preserved_content_block(example)
    source = "Start.\n?[Next]\n" + example
    bundle = ScriptBundle(script=source, parsed_controls=True)

    assert parsed_script(bundle) is None
    assert f"<script>\n{source}\n</script>" in render_first_prompt(bundle, {})


def test_fence_inside_a_variable_does_not_hide_a_live_control() -> None:
    source = "{{\n!===\n}}\nPick.\n?[A | B]"
    rendered = parsed_script(ScriptBundle(script=source, parsed_controls=True))

    assert rendered is not None
    assert rendered.startswith("{{\n!===\n}}\nPick.\n<control>")


def test_substitute_replaces_known_and_keeps_unknown_and_preserved() -> None:
    out = substitute_variables(
        "Hi {{name}}, {{missing}} and %{{name}} and {{ name }}", {"name": "Lin"}
    )
    assert out == "Hi Lin, {{missing}} and %{{name}} and Lin"


def test_substitute_list_and_fence() -> None:
    out = substitute_variables("picks: {{p}}\n```\n{{p}}\n```\n", {"p": ["a", "b"]})
    assert out == "picks: a, b\n```\n{{p}}\n```\n"


def test_first_prompt_layout() -> None:
    b = ScriptBundle(
        script="Greet the learner by name.", constraints="Be brief", extras={"ref": "R"}
    )
    p = render_first_prompt(b, {"name": "Lin"})
    assert (
        p.index("<memory>")
        < p.index("<script>")
        < p.index("<constraints>")
        < p.index('<extra name="ref">')
    )
    assert "Greet the learner by name." in p
    assert '"name": "Lin"' in p


def test_bundle_roundtrip() -> None:
    b = ScriptBundle(script="s", constraints=None, extras={"a": "1"})
    assert ScriptBundle.from_dict(b.to_dict()) == b


def test_a_longer_fence_is_not_closed_by_a_shorter_one_inside_it() -> None:
    """A ``` line inside a ```` block is content, so the block must stay open across it."""
    text = "````markdown\n```\n{{name}}\n```\n````\n{{name}}\n"
    out = substitute_variables(text, {"name": "Ada"})
    assert out.count("{{name}}") == 1  # the one inside the fence survives
    assert out.endswith("Ada\n")


def test_a_closing_fence_carries_nothing_else() -> None:
    """`\u0060\u0060\u0060python` opens a block; only a bare marker line closes it."""
    text = "```\n{{name}}\n``` trailing words\n{{name}}\n```\n{{name}}\n"
    out = substitute_variables(text, {"name": "Ada"})
    assert out.count("{{name}}") == 2  # both lines inside the block are untouched


def test_an_indented_marker_does_not_close_a_fence() -> None:
    """Openings must start at column 0, so an indented marker inside a block is content.

    A lesson that teaches fenced code blocks contains exactly this.
    """
    text = "```markdown\n    ```\n{{name}}\n```\n{{name}}\n"
    out = substitute_variables(text, {"name": "Ada"})
    assert out.count("{{name}}") == 1  # the one inside the block survives
    assert out.endswith("Ada\n")


@pytest.mark.parametrize("fence", ["```", "~~~~"])
@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r", "\x85", "\u2028"])
@pytest.mark.parametrize(
    "example",
    ["{{unclosed", "%{{unclosed", "<!-- {{unclosed -->", "<!-- %{{unclosed -->"],
)
def test_unclosed_code_example_cannot_capture_markers_after_its_fence(
    fence: str, newline: str, example: str
) -> None:
    """An example's opener cannot hide the closing fence or consume real course keys."""
    before = f"{fence}{newline}{example}{newline}{fence}{newline}Outside "
    text = before + "{{name}} %{{answer}}"

    assert substitution_names(ScriptBundle(script=text)) == frozenset({"name"})
    assert collected_names(text) == frozenset({"answer"})
    assert substitute_variables(text, {"name": "Ada", "answer": "old"}) == (
        before + "Ada %{{answer}}"
    )


def test_marker_outside_code_keeps_fence_and_comment_text_inside_its_name() -> None:
    """Only a real outer fence wins; an opaque key's punctuation remains ordinary text."""
    text = "{{\n```\n}} {{ <!-- key --> }} %{{\n~~~\n}}"

    assert substitution_names(ScriptBundle(script=text)) == frozenset(
        {"```", "<!-- key -->"}
    )
    assert collected_names(text) == frozenset({"~~~"})
    assert (
        substitute_variables(
            text, {"```": "fence", "<!-- key -->": "comment", "~~~": "old"}
        )
        == "fence comment %{{\n~~~\n}}"
    )


# The exported legacy template helper is separate from native lesson prompts.


def test_legacy_formatter_skips_collected_names() -> None:
    template = "?[%{{purpose}} ...Goal]\n{{purpose}}"
    out = substitute_variables(
        template, {"purpose": "An old answer"}, collected=collected_names(template)
    )
    assert out == template


def test_the_memory_block_drops_what_this_lesson_will_ask_for() -> None:
    """The model needs the learner's new answer before it can discuss that goal."""
    bundle = ScriptBundle(
        script="?[{{ Why are you learning AI? }} Not sure yet | ...My goal]\n"
        "Comment on whether the learner's goal is realistic."
    )

    prompt = render_first_prompt(
        bundle, {"Why are you learning AI?": "An old answer", "nickname": "Lin"}
    )

    assert "An old answer" not in prompt
    assert bundle.script in prompt
    assert '"nickname": "Lin"' in prompt


def test_a_collected_name_is_recognised_wherever_the_script_names_it() -> None:
    assert collected_names("?[%{{a}} x | y]\n- remember %{{ b }}\n") == frozenset(
        {"a", "b"}
    )
    assert collected_names("just {{c}} here\n") == frozenset()


def test_a_marker_inside_a_fenced_block_is_an_example_not_a_question() -> None:
    """A lesson teaching MarkdownFlow shows the notation; it is not asking anything.

    Counted as collected, the fenced example would drop a real memory value that nothing in the
    lesson asks for again -- the lesson would erase the learner's own answer by quoting syntax.
    """
    text = "greet {{nickname}}\n```\n?[%{{nickname}} A | B]\n```\n"

    assert collected_names(text) == frozenset()
    assert (
        substitute_variables(
            text, {"nickname": "Lin"}, collected=collected_names(text)
        ).splitlines()[0]
        == "greet Lin"
    )


def test_a_marker_outside_a_fence_is_still_collected_when_one_is_present() -> None:
    text = "?[%{{purpose}} A | B]\n```\n?[%{{nickname}} X]\n```\n"

    assert collected_names(text) == frozenset({"purpose"})
