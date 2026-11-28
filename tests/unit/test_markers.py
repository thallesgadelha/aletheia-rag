import pytest

from aletheia.answering.markers import Marker, MarkerParser, Text


def _run(chunks: list[str]) -> tuple[str, list[Marker]]:
    parser = MarkerParser()
    events = [e for c in chunks for e in parser.feed(c)] + parser.finish()
    text = "".join(e.text for e in events if isinstance(e, Text))
    return text, [e for e in events if isinstance(e, Marker)]


def test_markers_are_removed_and_attached_to_their_sentence() -> None:
    text, markers = _run(["Meals are covered up to 120 USD [1]. Tips count [2][3]."])

    assert text == "Meals are covered up to 120 USD. Tips count."
    assert markers == [
        Marker(1, "Meals are covered up to 120 USD"),
        Marker(2, "Tips count"),
        Marker(3, "Tips count"),
    ]


@pytest.mark.parametrize(
    "chunks",
    [
        ["Leave is 16 weeks [", "1]."],
        ["Leave is 16 weeks ", "[1", "]."],
        ["Leave is 16 weeks", " [", "1", "]", "."],
    ],
)
def test_markers_split_across_chunks(chunks: list[str]) -> None:
    text, markers = _run(chunks)
    assert text == "Leave is 16 weeks."
    assert markers == [Marker(1, "Leave is 16 weeks")]


def test_marker_after_the_period_cites_the_previous_sentence() -> None:
    text, markers = _run(["Report it to security. [2] Then delete it."])
    assert markers == [Marker(2, "Report it to security.")]
    assert text == "Report it to security. Then delete it."


def test_brackets_that_are_not_markers_pass_through() -> None:
    text, markers = _run(["Use the [deploy] channel or [", "12a] if needed."])
    assert text == "Use the [deploy] channel or [12a] if needed."
    assert markers == []


def test_trailing_partial_marker_is_flushed_at_the_end() -> None:
    text, _ = _run(["It costs 3 [EUR"])
    assert text == "It costs 3 [EUR"
