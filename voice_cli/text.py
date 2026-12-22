"""A script's words, as the pieces that get said: paragraphs, sentences and pauses.

    A paragraph is a block of lines; a blank line starts the next one.
    A line that is only [pause 1.5] is that many seconds of silence.

Sentences are split here, not on the server, so each one is made on its own and we know exactly
where it starts and ends in the recording.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_REQUEST_CHARS = 900  # the server takes 1,000 a request
PAUSE = re.compile(r"^\[\s*pause\s+(\d+(?:\.\d+)?)\s*s?\s*\]$", re.IGNORECASE)
END = re.compile(r"[.!?…]+[\"'”’)\]]*\s+")
ABBREVIATIONS = frozenset(
    "mr mrs ms mx dr prof sr jr st vs etc e.g i.e no nos fig inc ltd co approx dept est mt ft".split())


@dataclass(frozen=True)
class Say:
    text: str
    paragraph: int


@dataclass(frozen=True)
class Pause:
    seconds: float


def _is_abbreviation(before: str, mark: str, after: str) -> bool:
    """A full stop that doesn't end a sentence: "Dr. Jones", "J. Smith", "e.g. this"."""
    if mark.strip().rstrip("\"'”’)]") != ".":
        return False
    words = before.split()
    last = words[-1].lower().lstrip("(\"'“‘") if words else ""
    if last in ABBREVIATIONS or re.fullmatch(r"[a-z]", last) and last != "i":
        return True
    return after[:1].islower()


def sentences(paragraph: str) -> list[str]:
    text = " ".join(paragraph.split())
    out, start = [], 0
    for m in END.finditer(text):
        if _is_abbreviation(text[start:m.start()], m.group(), text[m.end():]):
            continue
        out.append(text[start:m.end()].strip())
        start = m.end()
    if text[start:].strip():
        out.append(text[start:].strip())
    return out


def chunks(sentence: str, limit: int = MAX_REQUEST_CHARS) -> list[str]:
    """A sentence in pieces the server will take: whole if it fits, else cut at a comma or a space."""
    out = []
    while len(sentence) > limit:
        cut = max(sentence.rfind(", ", 0, limit) + 1, 0) or sentence.rfind(" ", 0, limit)
        if cut <= 0:
            cut = limit
        out.append(sentence[:cut].strip())
        sentence = sentence[cut:].strip()
    if sentence:
        out.append(sentence)
    return out


def parse(script: str) -> list[Say | Pause]:
    """The script as what's said and the pauses between, in order."""
    items: list[Say | Pause] = []
    paragraph, lines = 0, []

    def flush():
        nonlocal paragraph, lines
        if lines:
            for s in sentences(" ".join(lines)):
                items.append(Say(s, paragraph))
            paragraph += 1
            lines = []

    for raw in script.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        pause = PAUSE.match(line)
        if pause:
            flush()
            items.append(Pause(float(pause.group(1))))
        elif not line:
            flush()
        else:
            lines.append(line)
    flush()
    return items
