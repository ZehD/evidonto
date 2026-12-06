"""HTML parser built on the standard library.

It keeps the text of block elements (paragraphs, list items, headings, table cells, FAQ
summaries) and drops navigation, scripts and styles. Each block records a simple locator
(``main>section[2]>p[3]``) and the line of the HTML file where it starts, so a reviewer can
find it again.

Pages with heavy boilerplate are better handled by Trafilatura (planned for the web research
milestone); this parser assumes reasonably clean pages saved by hand.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

from evidonto.ingest.base import Block, ParsedDocument, read_text
from evidonto.models import SourceKind, Span
from evidonto.textutil import normalize_ws

BLOCK_TAGS = {
    "p",
    "li",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "td",
    "th",
    "dt",
    "dd",
    "blockquote",
    "pre",
    "figcaption",
    "caption",
    "summary",
}
SKIP_TAGS = {
    "script",
    "style",
    "noscript",
    "nav",
    "footer",
    "header",
    "aside",
    "form",
    "svg",
    "template",
    "button",
}
VOID_TAGS = {"br", "hr", "img", "input", "meta", "link", "source", "wbr"}
HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}

_CANONICAL = re.compile(r'<link[^>]+rel=["\']canonical["\'][^>]*href=["\']([^"\']+)', re.I)


@dataclass
class _OpenBlock:
    tag: str
    locator: str
    line: int
    parts: list[str] = field(default_factory=list)


@dataclass
class _RawBlock:
    text: str
    tag: str
    locator: str
    line_start: int
    line_end: int
    section: tuple[str, ...]


class _Extractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[_RawBlock] = []
        self.title: str | None = None
        self._stack: list[str] = []
        self._counters: list[dict[str, int]] = [{}]
        self._path: list[str] = []
        self._skip_tag: str | None = None
        self._skip_depth = 0
        self._in_title = False
        self._title_parts: list[str] = []
        self._current: _OpenBlock | None = None
        self._sections: list[tuple[int, str]] = []

    # -- helpers

    def _locator(self, tag: str) -> str:
        counters = self._counters[-1]
        counters[tag] = counters.get(tag, 0) + 1
        segment = f"{tag}[{counters[tag]}]" if counters[tag] > 1 else tag
        return ">".join([*self._path, segment])

    def _flush(self, end_line: int) -> None:
        block = self._current
        self._current = None
        if block is None:
            return
        text = normalize_ws("".join(block.parts))
        if not text:
            return
        level = HEADINGS.get(block.tag)
        if level is not None:
            while self._sections and self._sections[-1][0] >= level:
                self._sections.pop()
            self._sections.append((level, text))
        self.blocks.append(
            _RawBlock(
                text=text,
                tag=block.tag,
                locator=block.locator,
                line_start=block.line,
                line_end=end_line,
                section=tuple(title for _, title in self._sections),
            )
        )

    # -- HTMLParser callbacks

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in VOID_TAGS:
            if tag == "br" and self._current is not None:
                self._current.parts.append(" ")
            return
        if self._skip_tag is not None:
            if tag == self._skip_tag:
                self._skip_depth += 1
            return
        if tag in SKIP_TAGS:
            self._skip_tag, self._skip_depth = tag, 1
            return
        if tag == "title":
            self._in_title = True
        locator = self._locator(tag)
        if tag in BLOCK_TAGS:
            # A block inside a block (a <p> inside an <li>) ends the outer one.
            self._flush(self.getpos()[0])
            self._current = _OpenBlock(tag=tag, locator=locator, line=self.getpos()[0])
        self._stack.append(tag)
        self._path.append(locator.rsplit(">", 1)[-1])
        self._counters.append({})

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID_TAGS:
            return
        if self._skip_tag is not None:
            if tag == self._skip_tag:
                self._skip_depth -= 1
                if self._skip_depth == 0:
                    self._skip_tag = None
            return
        if tag == "title":
            self._in_title = False
            self.title = normalize_ws("".join(self._title_parts)) or None
        if tag not in self._stack:
            return  # stray end tag
        while self._stack:
            open_tag = self._stack.pop()
            self._path.pop()
            self._counters.pop()
            if self._current is not None and open_tag == self._current.tag:
                self._flush(self.getpos()[0])
            if open_tag == tag:
                break

    def handle_data(self, data: str) -> None:
        if self._skip_tag is not None:
            return
        if self._in_title:
            self._title_parts.append(data)
            return
        if self._current is not None:
            self._current.parts.append(data)

    def close(self) -> None:
        super().close()
        self._flush(self.getpos()[0])


class HtmlParser:
    extensions = (".html", ".htm", ".xhtml")
    media_type = "text/html"

    def parse(self, path: Path) -> ParsedDocument:
        doc = self.parse_text(read_text(path))
        doc.title = doc.title or path.stem.replace("-", " ").capitalize()
        return doc

    def parse_text(self, html: str) -> ParsedDocument:
        extractor = _Extractor()
        extractor.feed(html)
        extractor.close()

        blocks: list[Block] = []
        parts: list[str] = []
        offset = 0
        for raw in extractor.blocks:
            if parts:
                offset += 2  # the "\n\n" separator
            start = offset
            parts.append(raw.text)
            offset += len(raw.text)
            kind = "heading" if raw.tag in HEADINGS else _kind_for(raw.tag)
            blocks.append(
                Block(
                    text=raw.text,
                    span=Span(
                        start=start,
                        end=offset,
                        line_start=raw.line_start,
                        line_end=raw.line_end,
                        section=raw.section,
                        locator=raw.locator,
                    ),
                    kind=kind,
                )
            )
        title = extractor.title or next((b.text for b in blocks if b.kind == "heading"), None)
        canonical = _CANONICAL.search(html)
        return ParsedDocument(
            text="\n\n".join(parts),
            blocks=blocks,
            title=title,
            kind=SourceKind.WEB if canonical else SourceKind.DOCUMENT,
            media_type=self.media_type,
            url=canonical.group(1) if canonical else None,
        )


def _kind_for(tag: str) -> str:
    return {
        "li": "list_item",
        "dt": "term",
        "dd": "definition",
        "td": "table",
        "th": "table",
        "blockquote": "quote",
        "pre": "code",
        "summary": "question",
    }.get(tag, "paragraph")
