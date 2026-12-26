"""Check that each lesson event owns its stream parts and keeps them private."""

from flaskr.service.learn.learn_dtos import GeneratedType, RunMarkdownFlowDTO


def _event() -> RunMarkdownFlowDTO:
    return RunMarkdownFlowDTO(
        outline_bid="outline",
        generated_block_bid="block",
        type=GeneratedType.CONTENT,
        content="example",
    )


def test_default_stream_parts_are_independent() -> None:
    one, two = _event(), _event()
    # Exercise the initial list directly. The public setter replaces it,
    # so a test using only the setter would miss a shared mutable default.
    one._mdflow_stream_parts.append(("example", "text", 3))
    assert one.get_mdflow_stream_parts() == [("example", "text", 3)]
    assert two.get_mdflow_stream_parts() == []
    assert _event().get_mdflow_stream_parts() == []


def test_private_stream_parts_do_not_change_the_payload() -> None:
    event = _event()
    payload, values = event.__json__(), event.model_dump()
    parts = [("example", "text", 3)]
    event.set_mdflow_stream_parts(parts)
    parts.clear()
    event.get_mdflow_stream_parts().clear()
    assert event.get_mdflow_stream_parts() == [("example", "text", 3)]
    assert event.__json__() == payload
    assert event.model_dump() == values
    event.set_mdflow_stream_parts(None)
    assert event.get_mdflow_stream_parts() == []
