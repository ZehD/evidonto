"""Small text helpers shared by the parsers, the heuristic backend and the reports.

Nothing here tries to be a real NLP pipeline: the functions are deterministic, dependency-free
and good enough for policy-style English text.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator

_WS = re.compile(r"\s+")
_INLINE_MD = [
    (re.compile(r"!\[([^\]]*)\]\([^)]*\)"), r"\1"),  # images
    (re.compile(r"\[([^\]]+)\]\([^)]*\)"), r"\1"),  # links
    (re.compile(r"(\*\*|__)(.+?)\1"), r"\2"),  # bold
    (re.compile(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])"), r"\1"),  # italics
    (re.compile(r"`([^`]+)`"), r"\1"),  # inline code
]

# Abbreviations that end with a period but do not end a sentence.
_ABBREVIATIONS = {
    "e.g",
    "i.e",
    "etc",
    "vs",
    "mr",
    "mrs",
    "ms",
    "dr",
    "prof",
    "no",
    "nr",
    "approx",
    "fig",
    "art",
    "sec",
    "p",
    "pp",
    "inc",
    "ltd",
    "co",
    "st",
}

# Abbreviations that only count as such before a number ("No. 5", "p. 12").
_NUMERIC_ABBREVIATIONS = {"no", "nr", "p", "pp", "art", "sec", "fig"}

_SENTENCE_END = re.compile(r"[.!?]+(?:[\"'”’)\]]+)?(?=\s+|$)")

_NUMBER_WORDS = {
    "zero": 0,
    "none": 0,
    "one": 1,
    "a single": 1,
    "single": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "twenty": 20,
    "thirty": 30,
}

_IRREGULAR_PLURALS = {
    "people": "person",
    "children": "child",
    "men": "man",
    "women": "woman",
    "feet": "foot",
    "teeth": "tooth",
    "mice": "mouse",
    "data": "data",
    "criteria": "criterion",
    "media": "media",
    "series": "series",
    "species": "species",
}

_NO_SINGULAR = {
    "status",
    "business",
    "class",
    "address",
    "access",
    "process",
    "news",
    "analysis",
    "basis",
    "bus",
    "gas",
    "lens",
    "plus",
    "bonus",
    "census",
    "campus",
    "virus",
    "insurance",
    "baggage",
    "luggage",
    "economy",
    "boarding",
}


def normalize_ws(text: str) -> str:
    """Collapse runs of whitespace into single spaces and strip the ends."""
    return _WS.sub(" ", text).strip()


def strip_accents(text: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch)
    )


def strip_markdown_inline(text: str) -> str:
    """Remove inline Markdown markup (bold, italics, links, code) and keep the text."""
    for pattern, repl in _INLINE_MD:
        text = pattern.sub(repl, text)
    return text


def singularize(word: str) -> str:
    """Return a best-effort singular form of an English noun."""
    lower = word.lower()
    if lower in _IRREGULAR_PLURALS:
        return _match_case(word, _IRREGULAR_PLURALS[lower])
    if lower in _NO_SINGULAR or len(lower) <= 3:
        return word
    if lower.endswith("es") and lower[:-2] in _NO_SINGULAR:
        # statuses -> status, bonuses -> bonus
        return word[:-2]
    if lower.endswith("ies") and len(lower) > 4:
        return word[:-3] + _match_case(word[-3:], "y")
    if lower.endswith(("ches", "shes", "xes", "zes", "sses")):
        return word[:-2]
    if lower.endswith("ves") and lower not in {"moves", "gloves"}:
        return word[:-3] + _match_case(word[-3:], "f")
    if lower.endswith("s") and not lower.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def singularize_phrase(phrase: str) -> str:
    """Singularize the head (last word) of a noun phrase."""
    words = phrase.split()
    if not words:
        return phrase
    words[-1] = singularize(words[-1])
    return " ".join(words)


def _match_case(template: str, word: str) -> str:
    if template.isupper():
        return word.upper()
    if template[:1].isupper():
        return word[:1].upper() + word[1:]
    return word


def normalize_label(label: str) -> str:
    """Canonical form of a label, used to compare and merge proposals.

    Lowercases, removes accents and punctuation, and singularizes the last word, so that
    ``"Checked bags"`` and ``"checked-bag"`` compare equal.
    """
    text = strip_accents(strip_markdown_inline(label)).lower()
    text = re.sub(r"[_\-/]+", " ", text)
    text = re.sub(r"[^\w\s]", "", text)
    return singularize_phrase(normalize_ws(text))


def title_case(phrase: str) -> str:
    """Title-case a noun phrase without lowercasing acronyms (``"pnr code"`` -> ``"Pnr Code"``)."""
    words = []
    for word in normalize_ws(phrase).split(" "):
        if word.isupper() and len(word) > 1:
            words.append(word)
        else:
            words.append(word[:1].upper() + word[1:].lower())
    return " ".join(words)


def parse_number(token: str) -> int | None:
    """Parse ``"5"`` or ``"five"`` into an integer; return ``None`` when it is not a number."""
    token = token.strip().lower()
    if token.isdigit():
        return int(token)
    return _NUMBER_WORDS.get(token)


def estimate_tokens(text: str) -> int:
    """Rough token count used for chunking (about 1.3 tokens per English word)."""
    words = len(text.split())
    return max(1, round(words * 1.3)) if text.strip() else 0


def iter_sentences(text: str) -> Iterator[tuple[int, int]]:
    """Yield ``(start, end)`` offsets of the sentences in ``text``.

    Lines that look like list items or table rows are treated as sentences of their own, so
    a bullet list without final periods still splits per item.
    """
    for line_start, line_end in _iter_logical_blocks(text):
        segment = text[line_start:line_end]
        pos = 0
        for match in _SENTENCE_END.finditer(segment):
            end = match.end()
            candidate = segment[pos:end]
            last_word = re.findall(r"([\w.]+)[.!?]+[\"'”’)\]]*$", candidate)
            if last_word and _is_abbreviation(last_word[0], segment[end:]):
                continue
            start, stop = _trim(segment, pos, end)
            if stop > start:
                yield line_start + start, line_start + stop
            pos = end
        start, stop = _trim(segment, pos, len(segment))
        if stop > start:
            yield line_start + start, line_start + stop


def _is_abbreviation(word: str, following: str) -> bool:
    key = word.lower().rstrip(".")
    if key in _NUMERIC_ABBREVIATIONS:
        return bool(re.match(r"\s*\d", following))
    return key in _ABBREVIATIONS


def split_sentences(text: str) -> list[str]:
    """Return the sentences of ``text`` as strings."""
    return [text[start:end] for start, end in iter_sentences(text)]


_LIST_LINE = re.compile(r"^\s*(?:[-*+•]|\d+[.)]|\|)")


def _iter_logical_blocks(text: str) -> Iterator[tuple[int, int]]:
    """Split text into blocks: paragraphs, and single lines for list items and table rows."""
    offset = 0
    block_start: int | None = None
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        line_start, line_end = offset, offset + len(line.rstrip("\r\n"))
        offset += len(line)
        if not stripped:
            if block_start is not None:
                yield block_start, line_start
                block_start = None
            continue
        if _LIST_LINE.match(line):
            if block_start is not None:
                yield block_start, line_start
                block_start = None
            yield line_start, line_end
            continue
        if block_start is None:
            block_start = line_start
    if block_start is not None:
        yield block_start, len(text)


def _trim(segment: str, start: int, end: int) -> tuple[int, int]:
    while start < end and segment[start].isspace():
        start += 1
    while end > start and segment[end - 1].isspace():
        end -= 1
    return start, end


def find_word(haystack: str, needle: str) -> int:
    """Index of ``needle`` in ``haystack`` as a whole word (case-insensitive), or -1."""
    match = re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", haystack, flags=re.IGNORECASE)
    return match.start() if match else -1


def truncate(text: str, width: int, placeholder: str = "…") -> str:
    """Shorten ``text`` to ``width`` characters, collapsing whitespace first."""
    text = normalize_ws(text)
    if len(text) <= width:
        return text
    return text[: max(0, width - len(placeholder))].rstrip() + placeholder
