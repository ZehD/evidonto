"""Markdown parser that keeps line numbers and the heading path of every block.

This is not a CommonMark implementation. It recognises what policy documents and internal
wikis actually use: ATX headings, paragraphs, bullet and numbered lists, block quotes,
pipe tables, fenced code and a YAML front matter block.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from evidonto.ingest.base import Block, ParsedDocument, read_text
from evidonto.models import SourceKind, Span

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_LIST_ITEM = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s+")
_FENCE = re.compile(r"^\s*(```|~~~)")
_TABLE_ROW = re.compile(r"^\s*\|")
_QUOTE = re.compile(r"^\s*>\s?")
_FRONT_MATTER_KEY = re.compile(r"^(\w[\w-]*)\s*:\s*(.*)$")


@dataclass
class _Line:
    number: int
    start: int
    text: str

    @property
    def end(self) -> int:
        return self.start + len(self.text)


@dataclass
class _Pending:
    kind: str
    lines: list[_Line] = field(default_factory=list)


class MarkdownParser:
    extensions = (".md", ".markdown")
    media_type = "text/markdown"

    def parse(self, path: Path) -> ParsedDocument:
        text = read_text(path)
        doc = self.parse_text(text)
        if not doc.title:
            doc.title = path.stem.replace("-", " ").replace("_", " ").strip().capitalize()
        return doc

    def parse_text(self, text: str) -> ParsedDocument:
        lines = _split_lines(text)
        front_matter, body_start = _front_matter(lines)
        blocks: list[Block] = []
        sections: list[tuple[int, str]] = []
        pending: _Pending | None = None
        in_fence = False
        fence_lines: list[_Line] = []

        def section_path() -> tuple[str, ...]:
            return tuple(title for _, title in sections)

        def flush() -> None:
            nonlocal pending
            if pending and pending.lines:
                blocks.append(_make_block(pending, section_path()))
            pending = None

        for line in lines[body_start:]:
            if in_fence:
                fence_lines.append(line)
                if _FENCE.match(line.text):
                    in_fence = False
                    blocks.append(_make_block(_Pending("code", fence_lines), section_path()))
                    fence_lines = []
                continue
            if _FENCE.match(line.text):
                flush()
                in_fence = True
                fence_lines = [line]
                continue
            if not line.text.strip():
                flush()
                continue
            heading = _HEADING.match(line.text)
            if heading:
                flush()
                level = len(heading.group(1))
                title = heading.group(2).strip()
                while sections and sections[-1][0] >= level:
                    sections.pop()
                sections.append((level, title))
                offset = line.text.index(title) if title else 0
                blocks.append(
                    Block(
                        text=title,
                        span=Span(
                            start=line.start + offset,
                            end=line.start + offset + len(title),
                            line_start=line.number,
                            line_end=line.number,
                            section=section_path(),
                        ),
                        kind="heading",
                    )
                )
                continue
            if _LIST_ITEM.match(line.text):
                flush()
                pending = _Pending("list_item", [line])
                continue
            if _TABLE_ROW.match(line.text):
                if pending is None or pending.kind != "table":
                    flush()
                    pending = _Pending("table")
                pending.lines.append(line)
                continue
            if _QUOTE.match(line.text):
                if pending is None or pending.kind != "quote":
                    flush()
                    pending = _Pending("quote")
                pending.lines.append(line)
                continue
            if (
                pending is not None
                and pending.kind == "list_item"
                and line.text.startswith((" ", "\t"))
            ):
                pending.lines.append(line)  # continuation of the list item
                continue
            if pending is None or pending.kind not in {"paragraph", "list_item"}:
                flush()
                pending = _Pending("paragraph")
            pending.lines.append(line)
        if in_fence and fence_lines:
            blocks.append(_make_block(_Pending("code", fence_lines), section_path()))
        flush()

        title = front_matter.get("title")
        if not title:
            title = next(
                (b.text for b in blocks if b.is_heading and len(b.span.section) == 1), None
            )
        return ParsedDocument(
            text=text,
            blocks=blocks,
            title=title,
            kind=SourceKind.DOCUMENT,
            media_type=self.media_type,
            metadata={k: v for k, v in front_matter.items() if k != "title"},
        )


def _split_lines(text: str) -> list[_Line]:
    lines: list[_Line] = []
    offset = 0
    for number, raw in enumerate(text.split("\n"), start=1):
        lines.append(_Line(number=number, start=offset, text=raw))
        offset += len(raw) + 1
    return lines


def _front_matter(lines: list[_Line]) -> tuple[dict[str, str], int]:
    if not lines or lines[0].text.strip() != "---":
        return {}, 0
    data: dict[str, str] = {}
    for index in range(1, len(lines)):
        text = lines[index].text
        if text.strip() == "---":
            return data, index + 1
        match = _FRONT_MATTER_KEY.match(text)
        if match:
            data[match.group(1)] = match.group(2).strip().strip("\"'")
    return {}, 0  # unterminated: treat as ordinary text


def _make_block(pending: _Pending, section: tuple[str, ...]) -> Block:
    first, last = pending.lines[0], pending.lines[-1]
    body = "\n".join(line.text for line in pending.lines)
    leading = len(body) - len(body.lstrip())
    text = body.strip()
    if pending.kind == "list_item":
        text = _LIST_ITEM.sub("", text, count=1).strip()
    elif pending.kind == "quote":
        text = "\n".join(_QUOTE.sub("", line.text) for line in pending.lines).strip()
    start = first.start + leading
    return Block(
        text=text,
        span=Span(
            start=start,
            end=last.end,
            line_start=first.number,
            line_end=last.number,
            section=section,
        ),
        kind=pending.kind,
    )
