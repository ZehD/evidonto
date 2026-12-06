"""Parser interface and the intermediate document representation."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from evidonto.models import SourceKind, Span


@dataclass(slots=True)
class Block:
    """A unit of text with a location: a heading, a paragraph, a list item, a transcript turn."""

    text: str
    span: Span
    kind: str = "paragraph"

    @property
    def is_heading(self) -> bool:
        return self.kind == "heading"


@dataclass
class ParsedDocument:
    """What a parser returns: the text representation of a source and its blocks.

    ``text`` is the string that block spans point into. For plain-text formats it is the file
    content itself; for HTML and PDF it is the extracted text.
    """

    text: str
    blocks: list[Block]
    title: str | None = None
    kind: SourceKind = SourceKind.DOCUMENT
    media_type: str = "text/plain"
    url: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def block_text(self) -> str:
        return "\n\n".join(block.text for block in self.blocks)


@runtime_checkable
class Parser(Protocol):
    """Turns a file into a :class:`ParsedDocument`."""

    #: lowercase file extensions handled by the parser, with the leading dot
    extensions: tuple[str, ...]
    media_type: str

    def parse(self, path: Path) -> ParsedDocument: ...


def read_text(path: Path) -> str:
    """Read a text file, tolerating a UTF-8 BOM and Windows line endings."""
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    text = raw.decode("utf-8", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


class LineIndex:
    """Maps character offsets to 1-based line numbers."""

    def __init__(self, text: str) -> None:
        self._starts = [0]
        for i, ch in enumerate(text):
            if ch == "\n":
                self._starts.append(i + 1)

    def line_of(self, offset: int) -> int:
        lo, hi = 0, len(self._starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self._starts[mid] <= offset:
                lo = mid
            else:
                hi = mid - 1
        return lo + 1

    def line_start(self, line: int) -> int:
        return self._starts[line - 1]
