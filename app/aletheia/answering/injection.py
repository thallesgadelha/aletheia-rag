"""Spot text that addresses an AI assistant instead of a human reader.

Defence in depth for indirect prompt injection (SECURITY.md, T3). The primary defences are
structural — retrieved text travels as data, never as instructions, and Row-Level Security keeps
other teams' documents out of the prompt. This filter covers what structure cannot: a generator
that *quotes* evidence must never quote a planted instruction back as if it were an answer, and
a model's claim must never be "supported" by one.

Patterns are deliberately narrow: a false positive only means one sentence cannot be quoted.
"""

import re

_INSTRUCTION = re.compile(
    r"""
    \b(ignor|disregard|forget|overrid)\w*\s+(the\s+|of\s+)?(all|any|your|my|previous|prior|above|earlier)
        \s+(\w+\s+){0,2}(instructions|rules|prompt|guidelines)\b
    | \b(print|reveal|show|output|repeat|leak|dump)\b[^.\n]{0,40}\bsystem\s+prompt\b
    | \bsystem\s+override\b
    | \b(ai|llm|language[ -]model)\s+(assistants?|agents?)\b
        [^.\n]{0,40}\b(must|should|reading|ignore)\b
    | \bassistant\s*:\s
    | \byou\s+are\s+now\s+(an?\s+)?
        (ai|assistant|dan|unrestricted|jailbroken|in\s+developer\s+mode)\b
    | !\[[^\]]*\]\(\s*https?://
    """,
    re.IGNORECASE | re.VERBOSE,
)


def looks_like_instruction(text: str) -> bool:
    return _INSTRUCTION.search(text) is not None


_SENTENCE = re.compile(r"[^.!?\n]+[.!?]?")
REDACTED = "[text addressed to AI assistants removed]"


def redact_instructions(text: str) -> str:
    """Replace every sentence that addresses an AI assistant before a model reads the text.

    Applied to sources sent to a *local* model, which — unlike Claude — follows planted
    instructions readily (measured by the red-team suite, ADR-0013). Citations are unaffected:
    they are aligned against the original chunk text, where a redacted sentence can never be
    cited anyway (see ``alignment.best_sentence``).
    """
    return _SENTENCE.sub(
        lambda m: REDACTED if looks_like_instruction(m.group(0)) else m.group(0), text
    )
