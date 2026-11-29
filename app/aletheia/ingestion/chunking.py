"""Three chunking strategies, compared by the week-2 retrieval benchmark.

* ``fixed``      — sliding window of N tokens with overlap. The classic baseline.
* ``recursive``  — split on the coarsest boundary that fits (paragraph → line → sentence →
                   token window), then greedily merge neighbours up to N tokens.
* ``structure``  — one section per Markdown heading, labelled with its heading breadcrumb
                   ("Expenses > Travel > Meals"); oversized sections fall back to ``recursive``.

Invariant for every strategy: ``text[chunk.char_start:chunk.char_end] == chunk.content``.
Citations rely on it.

Tokens are approximated as words and punctuation marks (``\\w+|[^\\w\\s]``). That is
tokenizer-independent and close enough for sizing; embedding models will see slightly
different counts.
"""

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from enum import StrEnum


class Strategy(StrEnum):
    FIXED = "fixed"
    RECURSIVE = "recursive"
    STRUCTURE = "structure"


# Bump whenever a change alters chunk boundaries or text for the same input (ADR-0014).
CHUNKER_VERSION = 1


@dataclass(frozen=True)
class ChunkingConfig:
    max_tokens: int = 256
    overlap_tokens: int = 32  # fixed strategy only

    def __post_init__(self) -> None:
        if self.max_tokens < 8:
            raise ValueError("max_tokens must be at least 8")
        if not 0 <= self.overlap_tokens < self.max_tokens:
            raise ValueError("overlap_tokens must be in [0, max_tokens)")


@dataclass(frozen=True)
class ChunkDraft:
    content: str
    char_start: int
    char_end: int
    token_count: int
    section: str | None = None


_TOKEN = re.compile(r"\w+|[^\w\s]")


def count_tokens(text: str) -> int:
    return sum(1 for _ in _TOKEN.finditer(text))


def chunk(text: str, strategy: Strategy, config: ChunkingConfig | None = None) -> list[ChunkDraft]:
    config = config or ChunkingConfig()
    return _STRATEGIES[Strategy(strategy)](text, config)


# ---------------------------------------------------------------- spans

# (start, end, tokens) — a half-open character range of the source text.
Span = tuple[int, int, int]


def _strip(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _draft(text: str, start: int, end: int, tokens: int, section: str | None) -> ChunkDraft:
    return ChunkDraft(text[start:end], start, end, tokens, section)


def _token_windows(text: str, start: int, end: int, size: int, overlap: int) -> list[Span]:
    tokens = [m.span() for m in _TOKEN.finditer(text, start, end)]
    if not tokens:
        return []
    step = size - overlap
    spans: list[Span] = []
    for i in range(0, len(tokens), step):
        window = tokens[i : i + size]
        spans.append((window[0][0], window[-1][1], len(window)))
        if i + size >= len(tokens):
            break
    return spans


# ---------------------------------------------------------------- fixed


def _fixed(text: str, config: ChunkingConfig) -> list[ChunkDraft]:
    windows = _token_windows(text, 0, len(text), config.max_tokens, config.overlap_tokens)
    return [_draft(text, s, e, n, None) for s, e, n in windows]


# ---------------------------------------------------------------- recursive

_SEPARATORS = (
    re.compile(r"\n[ \t]*\n"),  # paragraphs
    re.compile(r"\n"),  # lines
    re.compile(r"(?<=[.!?;:])[ \t]+"),  # sentences
)


def _split_on(text: str, start: int, end: int, sep: re.Pattern[str]) -> Iterator[tuple[int, int]]:
    cursor = start
    for match in sep.finditer(text, start, end):
        yield cursor, match.start()
        cursor = match.end()
    yield cursor, end


def _atomic_spans(text: str, start: int, end: int, level: int, max_tokens: int) -> list[Span]:
    start, end = _strip(text, start, end)
    if start >= end:
        return []
    tokens = count_tokens(text[start:end])
    if tokens == 0:
        return []
    if tokens <= max_tokens:
        return [(start, end, tokens)]
    if level == len(_SEPARATORS):
        return _token_windows(text, start, end, max_tokens, 0)
    spans: list[Span] = []
    for s, e in _split_on(text, start, end, _SEPARATORS[level]):
        spans.extend(_atomic_spans(text, s, e, level + 1, max_tokens))
    return spans


def _merge(spans: list[Span], max_tokens: int) -> list[Span]:
    merged: list[Span] = []
    for start, end, tokens in spans:
        if merged and merged[-1][2] + tokens <= max_tokens:
            prev_start, _, prev_tokens = merged[-1]
            merged[-1] = (prev_start, end, prev_tokens + tokens)
        else:
            merged.append((start, end, tokens))
    return merged


def _recursive_spans(text: str, start: int, end: int, max_tokens: int) -> list[Span]:
    return _merge(_atomic_spans(text, start, end, 0, max_tokens), max_tokens)


def _recursive(text: str, config: ChunkingConfig) -> list[ChunkDraft]:
    return [
        _draft(text, s, e, n, None)
        for s, e, n in _recursive_spans(text, 0, len(text), config.max_tokens)
    ]


# ---------------------------------------------------------------- structure

_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$", re.M)
_FENCE = re.compile(r"^[ \t]*(```|~~~)", re.M)


def _headings(text: str) -> list[tuple[int, int, int, str]]:
    """(line_start, line_end, level, title) for headings outside fenced code blocks."""
    fences = [m.start() for m in _FENCE.finditer(text)]
    in_code: list[tuple[int, int]] = list(zip(fences[::2], fences[1::2], strict=False))
    if len(fences) % 2:  # unterminated fence runs to the end
        in_code.append((fences[-1], len(text)))
    found = []
    for m in _HEADING.finditer(text):
        if any(a <= m.start() < b for a, b in in_code):
            continue
        found.append((m.start(), m.end(), len(m.group(1)), m.group(2).strip()))
    return found


def _structure(text: str, config: ChunkingConfig) -> list[ChunkDraft]:
    headings = _headings(text)
    # Sections: preamble before the first heading, then heading-to-next-heading.
    bounds = [(0, None, 0, "")] + [(s, e, lvl, title) for s, e, lvl, title in headings]
    trail: list[tuple[int, str]] = []  # (level, title) breadcrumb stack
    drafts: list[ChunkDraft] = []
    for i, (start, heading_end, level, title) in enumerate(bounds):
        end = bounds[i + 1][0] if i + 1 < len(bounds) else len(text)
        if heading_end is not None:
            while trail and trail[-1][0] >= level:
                trail.pop()
            trail.append((level, title))
            body_start = heading_end
        else:
            body_start = start
        if count_tokens(text[body_start:end]) == 0:
            # Heading directly followed by a sub-heading: its title lives on in the trail.
            continue
        section = " > ".join(t for _, t in trail) or None
        s, e = _strip(text, start, end)
        tokens = count_tokens(text[s:e])
        if tokens <= config.max_tokens:
            drafts.append(_draft(text, s, e, tokens, section))
        else:
            drafts.extend(
                _draft(text, ss, ee, n, section)
                for ss, ee, n in _recursive_spans(text, s, e, config.max_tokens)
            )
    return drafts


_STRATEGIES: dict[Strategy, Callable[[str, ChunkingConfig], list[ChunkDraft]]] = {
    Strategy.FIXED: _fixed,
    Strategy.RECURSIVE: _recursive,
    Strategy.STRUCTURE: _structure,
}
