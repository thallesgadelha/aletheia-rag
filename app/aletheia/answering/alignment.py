"""Lexical alignment: which sentence of a passage supports a piece of text, and how well.

Used where the model cannot point at exact spans itself:
* the offline extractive generator aligns the *question* with candidate sentences;
* the local-LLM generator aligns each *generated claim* with the source it cites, so every
  citation still carries a real, verifiable span — or is dropped as unsupported.
"""

import re
from dataclasses import dataclass

from aletheia.answering.injection import looks_like_instruction

_WORD = re.compile(r"[^\W\d_]{3,}|\d+")
_SENTENCE = re.compile(r"[^.!?\n]+[.!?]?")

_STOPWORD_TEXT = """
    the and for are but not you your yours with this that these those from have has had was were
    will would can could should may might must shall what which who whom whose when where why
    how our ours their theirs they them its it's into onto about above below over under again
    further then than too very just also only any all each both few more most other some such
    own same there here does did doing done being been get got make made use used using per via
    """
STOPWORDS = frozenset(_STOPWORD_TEXT.split())


def content_words(text: str) -> set[str]:
    words = set()
    for raw in _WORD.findall(text.lower()):
        if raw in STOPWORDS:
            continue
        # Light, language-agnostic normalisation: plural "s" (policies → policie is fine:
        # both sides get the same treatment).
        words.add(raw[:-1] if len(raw) > 4 and raw.endswith("s") else raw)
    return words


@dataclass(frozen=True)
class Alignment:
    start: int  # offsets inside the passage
    end: int
    overlap: int  # shared content words
    coverage: float  # overlap / content words of the text being supported

    def supports(self, min_overlap: int, min_coverage: float) -> bool:
        return self.overlap >= min_overlap and self.coverage >= min_coverage


MIN_SENTENCE_WORDS = 4


def sentence_spans(passage: str) -> list[tuple[int, int]]:
    """Sentence-like spans that can carry a claim: Markdown headings and fragments shorter
    than four words are skipped — a title shares the question's words but answers nothing."""
    spans = []
    for match in _SENTENCE.finditer(passage):
        start, end = match.span()
        while start < end and passage[start].isspace():
            start += 1
        while end > start and passage[end - 1].isspace():
            end -= 1
        text = passage[start:end]
        if end > start and not text.startswith("#") and len(text.split()) >= MIN_SENTENCE_WORDS:
            spans.append((start, end))
    return spans


def best_sentence(text: str, passage: str) -> Alignment | None:
    """The passage sentence sharing the most content words with ``text`` (ties: earliest).

    Sentences that address an AI assistant (planted instructions) are never candidates: they
    can neither be quoted as an answer nor count as support for a claim.
    """
    wanted = content_words(text)
    if not wanted:
        return None
    best: Alignment | None = None
    for start, end in sentence_spans(passage):
        if looks_like_instruction(passage[start:end]):
            continue
        overlap = len(wanted & content_words(passage[start:end]))
        if overlap and (best is None or overlap > best.overlap):
            best = Alignment(start, end, overlap, overlap / len(wanted))
    return best
