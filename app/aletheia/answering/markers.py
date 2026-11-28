"""Streaming parser for inline citation markers (``[1]``, ``[2][3]``) in model output.

Models without a native citations API are asked to cite as ``… sentence [n].``. This parser
removes the markers from the streamed text — even when a marker arrives split across chunks
(``"[" + "1]"``) — and reports each one with the claim it supports: the sentence it closes.
"""

import re
from dataclasses import dataclass

_MARKER = re.compile(r"\[(\d{1,2})\]")
_PARTIAL = re.compile(r"\[\d{0,2}$")  # could still become a marker
_SENTENCE_END = re.compile(r"[.!?\n]")


@dataclass(frozen=True)
class Text:
    text: str


@dataclass(frozen=True)
class Marker:
    number: int  # as written by the model (1-based)
    claim: str  # the sentence the marker supports


class MarkerParser:
    def __init__(self) -> None:
        self._pending = ""  # held back: a partial marker and/or trailing whitespace
        self._sentence = ""  # current sentence, markers removed
        self._previous = ""  # last completed sentence (for "… done. [1]")

    def feed(self, chunk: str) -> list[Text | Marker]:
        return self._parse(self._pending + chunk, final=False)

    def finish(self) -> list[Text | Marker]:
        return self._parse(self._pending, final=True)

    def _parse(self, buffer: str, *, final: bool) -> list[Text | Marker]:
        out: list[Text | Marker] = []
        cursor = 0
        for match in _MARKER.finditer(buffer):
            # Drop the space between a claim and its marker: "covered [1]." → "covered."
            self._emit(out, buffer[cursor : match.start()].rstrip(" "))
            claim = self._sentence.strip() or self._previous.strip()
            out.append(Marker(int(match.group(1)), claim))
            cursor = match.end()
        rest = buffer[cursor:]
        if final:
            self._pending = ""
            self._emit(out, rest)
            return out
        hold = len(rest)
        if partial := _PARTIAL.search(rest):
            hold = partial.start()
        # Also hold trailing spaces: a marker may follow, and the space must go with it.
        while hold > 0 and rest[hold - 1] == " ":
            hold -= 1
        self._emit(out, rest[:hold])
        self._pending = rest[hold:]
        return out

    def _emit(self, out: list[Text | Marker], text: str) -> None:
        if not text:
            return
        out.append(Text(text))
        for char in text:
            self._sentence += char
            if _SENTENCE_END.match(char):
                if self._sentence.strip(" .!?\n"):
                    self._previous = self._sentence
                self._sentence = ""
