"""Redaction of personal data before text reaches a model.

Only pattern-based redaction exists today (e-mail addresses, phone numbers and card-like
numbers). Names in interview transcripts need a named-entity recogniser that runs locally;
until then, keep ``redaction.enabled`` on for interviews and review speaker labels by hand.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from evidonto.ids import sha256_text
from evidonto.models import Chunk

PATTERNS: dict[str, re.Pattern[str]] = {
    "email": re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    "phone": re.compile(
        r"(?<!\w)(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)[\s.-]?|\d{2,4}[\s.-])\d{3,5}[\s.-]?\d{4}(?!\w)"
    ),
    "card": re.compile(r"(?<!\d)(?:\d{4}[ -]?){3}\d{1,4}(?!\d)"),
}

PLACEHOLDERS = {
    "email": "[EMAIL]",
    "phone": "[PHONE]",
    "card": "[CARD]",
}


@dataclass(frozen=True, slots=True)
class Redaction:
    kind: str
    start: int
    end: int


def redact(text: str, kinds: list[str] | None = None) -> tuple[str, list[Redaction]]:
    """Replace personal data in ``text``; return the new text and what was replaced.

    The offsets in the returned :class:`Redaction` objects refer to the original text.
    """
    selected = [k for k in (kinds or list(PATTERNS)) if k in PATTERNS]
    found: list[Redaction] = []
    for kind in selected:
        for match in PATTERNS[kind].finditer(text):
            found.append(Redaction(kind, match.start(), match.end()))
    found.sort(key=lambda r: (r.start, -(r.end - r.start)))
    kept: list[Redaction] = []
    last_end = -1
    for item in found:
        if item.start < last_end:
            continue  # overlaps a longer match already kept
        kept.append(item)
        last_end = item.end
    out: list[str] = []
    cursor = 0
    for item in kept:
        out.append(text[cursor : item.start])
        out.append(PLACEHOLDERS[item.kind])
        cursor = item.end
    out.append(text[cursor:])
    return "".join(out), kept


def redact_chunk(chunk: Chunk, kinds: list[str] | None = None) -> tuple[Chunk, list[Redaction]]:
    text, found = redact(chunk.text, kinds)
    if not found:
        return chunk, []
    return replace(chunk, text=text, sha256=sha256_text(text)), found
