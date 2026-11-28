import re

import pytest

from aletheia.ingestion.chunking import (
    ChunkDraft,
    ChunkingConfig,
    Strategy,
    chunk,
    count_tokens,
)

DOC = """# Expenses

Intro paragraph about how we spend money responsibly.

## Travel

### Meals

Meals while traveling are reimbursable up to the daily limit. Tips count toward it.

### Lodging

Book hotels through the travel tool. Exceptions need approval from your manager.

```bash
# not a heading: inside a code fence
book --hotel
```

## Software

Request licenses through procurement.
"""

LONG = "\n\n".join(
    " ".join(f"word{p}_{i}." if i % 12 == 11 else f"word{p}_{i}" for i in range(90))
    for p in range(12)
)

SMALL = ChunkingConfig(max_tokens=40, overlap_tokens=8)


def _assert_spans_exact(text: str, drafts: list[ChunkDraft]) -> None:
    for d in drafts:
        assert text[d.char_start : d.char_end] == d.content
        assert d.content == d.content.strip()
        assert d.token_count == count_tokens(d.content)


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text)


@pytest.mark.parametrize("strategy", list(Strategy))
@pytest.mark.parametrize("text", [DOC, LONG])
def test_spans_point_exactly_at_content(strategy: Strategy, text: str) -> None:
    _assert_spans_exact(text, chunk(text, strategy, SMALL))


@pytest.mark.parametrize("strategy", list(Strategy))
def test_respects_max_tokens(strategy: Strategy) -> None:
    for d in chunk(LONG, strategy, SMALL):
        assert d.token_count <= SMALL.max_tokens


def test_recursive_covers_every_word_exactly_once() -> None:
    for text in (DOC, LONG):
        drafts = chunk(text, Strategy.RECURSIVE, SMALL)
        assert [w for d in drafts for w in _words(d.content)] == _words(text)


def test_structure_covers_every_word_once_except_heading_only_sections() -> None:
    # "## Travel" has no body of its own: it survives only in its children's section labels.
    drafts = chunk(DOC, Strategy.STRUCTURE, SMALL)
    assert [w for d in drafts for w in _words(d.content)] == _words(DOC.replace("## Travel", ""))
    assert all("Travel" in (d.section or "") for d in drafts if "Meals" in d.content)
    long_drafts = chunk(LONG, Strategy.STRUCTURE, SMALL)
    assert [w for d in long_drafts for w in _words(d.content)] == _words(LONG)


def test_fixed_windows_overlap_and_cover_everything() -> None:
    drafts = chunk(LONG, Strategy.FIXED, SMALL)
    covered: set[int] = set()
    for d in drafts:
        covered.update(range(d.char_start, d.char_end))
    assert all(i in covered for m in re.finditer(r"\w+", LONG) for i in range(*m.span()))
    # consecutive windows share overlap_tokens tokens
    first, second = drafts[0], drafts[1]
    assert second.char_start < first.char_end
    assert count_tokens(LONG[second.char_start : first.char_end]) == SMALL.overlap_tokens


def test_recursive_prefers_paragraph_boundaries() -> None:
    text = "Alpha one two three.\n\nBeta four five six.\n\nGamma seven eight nine."
    drafts = chunk(text, Strategy.RECURSIVE, ChunkingConfig(max_tokens=10, overlap_tokens=0))
    assert [d.content for d in drafts] == [
        "Alpha one two three.\n\nBeta four five six.",
        "Gamma seven eight nine.",
    ]


def test_structure_labels_sections_with_heading_breadcrumbs() -> None:
    drafts = chunk(DOC, Strategy.STRUCTURE, ChunkingConfig(max_tokens=200, overlap_tokens=0))
    assert [d.section for d in drafts] == [
        "Expenses",
        "Expenses > Travel > Meals",
        "Expenses > Travel > Lodging",
        "Expenses > Software",
    ]
    assert drafts[1].content.startswith("### Meals")
    assert "# not a heading" in drafts[2].content  # fenced code stays in its section


def test_structure_splits_oversized_sections_but_keeps_the_label() -> None:
    text = "# Big\n\n" + LONG
    drafts = chunk(text, Strategy.STRUCTURE, SMALL)
    assert len(drafts) > 1
    assert {d.section for d in drafts} == {"Big"}


@pytest.mark.parametrize("strategy", list(Strategy))
def test_empty_or_blank_text_yields_no_chunks(strategy: Strategy) -> None:
    assert chunk("   \n\n  ", strategy) == []


def test_chunking_is_deterministic() -> None:
    for strategy in Strategy:
        assert chunk(DOC, strategy, SMALL) == chunk(DOC, strategy, SMALL)


@pytest.mark.parametrize(("max_tokens", "overlap"), [(4, 0), (100, 100), (100, -1)])
def test_invalid_config_is_rejected(max_tokens: int, overlap: int) -> None:
    with pytest.raises(ValueError):
        ChunkingConfig(max_tokens=max_tokens, overlap_tokens=overlap)
