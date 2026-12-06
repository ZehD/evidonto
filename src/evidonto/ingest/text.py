"""Plain text parser: one block per paragraph."""

from __future__ import annotations

from pathlib import Path

from evidonto.ingest.base import Block, LineIndex, ParsedDocument, read_text
from evidonto.models import SourceKind, Span


class TextParser:
    extensions = (".txt", ".text")
    media_type = "text/plain"

    def parse(self, path: Path) -> ParsedDocument:
        text = read_text(path)
        doc = self.parse_text(text)
        doc.title = doc.title or path.stem.replace("-", " ").replace("_", " ").capitalize()
        return doc

    def parse_text(self, text: str) -> ParsedDocument:
        index = LineIndex(text)
        blocks: list[Block] = []
        start: int | None = None
        offset = 0
        for line in text.split("\n"):
            line_start = offset
            offset += len(line) + 1
            if line.strip():
                if start is None:
                    start = line_start
                continue
            if start is not None:
                blocks.append(_block(text, start, line_start - 1, index))
                start = None
        if start is not None:
            blocks.append(_block(text, start, len(text), index))
        title = blocks[0].text.splitlines()[0][:120] if blocks else None
        return ParsedDocument(
            text=text,
            blocks=blocks,
            title=title,
            kind=SourceKind.DOCUMENT,
            media_type=self.media_type,
        )


def _block(text: str, start: int, end: int, index: LineIndex) -> Block:
    raw = text[start:end]
    stripped = raw.rstrip()
    end = start + len(stripped)
    return Block(
        text=stripped.strip(),
        span=Span(
            start=start,
            end=end,
            line_start=index.line_of(start),
            line_end=index.line_of(max(start, end - 1)),
        ),
    )
