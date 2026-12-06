from __future__ import annotations

from pathlib import Path

import pytest

from evidonto.ingest import parser_for
from evidonto.ingest.html import HtmlParser
from evidonto.ingest.markdown import MarkdownParser
from evidonto.ingest.text import TextParser
from evidonto.ingest.transcript import TranscriptParser, parse_timestamp
from evidonto.models import SourceKind

MARKDOWN = """---
title: Policy
---
# Reservations

Intro paragraph about reservations.

## Cancellations

- A reservation can be cancelled within 24 hours.
- Basic economy cannot be changed.

| Tier | Bags |
|---|---|
| Gold | 3 |

> Quoted note.

```
code block
```
"""


class TestMarkdown:
    def test_front_matter_title(self) -> None:
        doc = MarkdownParser().parse_text(MARKDOWN)
        assert doc.title == "Policy"
        assert doc.media_type == "text/markdown"
        assert doc.kind is SourceKind.DOCUMENT

    def test_block_kinds_in_order(self) -> None:
        doc = MarkdownParser().parse_text(MARKDOWN)
        assert [b.kind for b in doc.blocks] == [
            "heading",
            "paragraph",
            "heading",
            "list_item",
            "list_item",
            "table",
            "quote",
            "code",
        ]

    def test_sections_follow_headings(self) -> None:
        doc = MarkdownParser().parse_text(MARKDOWN)
        item = next(b for b in doc.blocks if b.kind == "list_item")
        assert item.span.section == ("Reservations", "Cancellations")
        assert doc.blocks[1].span.section == ("Reservations",)

    def test_spans_point_into_the_raw_text(self) -> None:
        doc = MarkdownParser().parse_text(MARKDOWN)
        for block in doc.blocks:
            raw = MARKDOWN[block.span.start : block.span.end]
            first_words = block.text.split()[0].strip("`|")
            assert first_words in raw

    def test_line_numbers(self) -> None:
        doc = MarkdownParser().parse_text(MARKDOWN)
        heading = doc.blocks[0]
        assert (heading.span.line_start, heading.span.line_end) == (4, 4)
        table = next(b for b in doc.blocks if b.kind == "table")
        assert (table.span.line_start, table.span.line_end) == (13, 15)

    def test_list_markers_are_removed(self) -> None:
        doc = MarkdownParser().parse_text(MARKDOWN)
        items = [b.text for b in doc.blocks if b.kind == "list_item"]
        assert items == [
            "A reservation can be cancelled within 24 hours.",
            "Basic economy cannot be changed.",
        ]

    def test_title_falls_back_to_first_heading(self) -> None:
        doc = MarkdownParser().parse_text("# Baggage rules\n\nText.\n")
        assert doc.title == "Baggage rules"


class TestText:
    def test_one_block_per_paragraph(self) -> None:
        doc = TextParser().parse_text("First paragraph line one.\nline two.\n\n\nSecond paragraph.")
        assert [b.text for b in doc.blocks] == [
            "First paragraph line one.\nline two.",
            "Second paragraph.",
        ]
        assert [(b.span.line_start, b.span.line_end) for b in doc.blocks] == [(1, 2), (5, 5)]


HTML = """<html><head><title>FAQ | Acme</title><link rel="canonical" href="https://acme.example/faq"></head>
<body><nav><a>Home</a><ul><li>menu</li></ul></nav><main><h1>FAQ</h1><p>Can I cancel? <b>Yes</b>, within 24 hours.</p>
<ul><li>Item one</li><li>Item two</li></ul><script>var x=1;</script></main><footer>Copyright</footer></body></html>"""


class TestHtml:
    def test_metadata(self) -> None:
        doc = HtmlParser().parse_text(HTML)
        assert doc.title == "FAQ | Acme"
        assert doc.kind is SourceKind.WEB
        assert doc.url == "https://acme.example/faq"

    def test_boilerplate_is_dropped(self) -> None:
        doc = HtmlParser().parse_text(HTML)
        texts = [b.text for b in doc.blocks]
        assert texts == ["FAQ", "Can I cancel? Yes, within 24 hours.", "Item one", "Item two"]
        assert "menu" not in doc.text
        assert "var x" not in doc.text
        assert "Copyright" not in doc.text

    def test_spans_point_into_the_extracted_text(self) -> None:
        doc = HtmlParser().parse_text(HTML)
        for block in doc.blocks:
            assert doc.text[block.span.start : block.span.end] == block.text

    def test_unclosed_tag_inside_nav_does_not_hide_the_page(self) -> None:
        doc = HtmlParser().parse_text("<nav><ul><li>Home</nav><p>Body text.</p>")
        assert [b.text for b in doc.blocks] == ["Body text."]


VTT = """WEBVTT

00:00:01.000 --> 00:00:04.000
<v Ana>Hello, I run operations.

00:00:04.500 --> 00:00:07.000
<v Ana>We never cancel flown reservations.

00:00:07.500 --> 00:00:09.000
<v Bruno>Understood.
"""


class TestTranscript:
    def test_turns_merge_consecutive_cues(self) -> None:
        doc = TranscriptParser().parse_text(VTT)
        assert doc.kind is SourceKind.INTERVIEW
        assert [b.text for b in doc.blocks] == [
            "Ana: Hello, I run operations. We never cancel flown reservations.",
            "Bruno: Understood.",
        ]

    def test_turn_timing_and_speaker(self) -> None:
        doc = TranscriptParser().parse_text(VTT)
        first, second = doc.blocks
        assert (first.span.speaker, first.span.time_start, first.span.time_end) == ("Ana", 1.0, 7.0)
        assert (second.span.speaker, second.span.time_start) == ("Bruno", 7.5)

    def test_srt(self) -> None:
        srt = "1\n00:00:01,000 --> 00:00:02,000\nHi there.\n\n2\n00:00:02,500 --> 00:00:04,000\nHello.\n"
        doc = TranscriptParser().parse_text(srt, srt=True)
        assert doc.blocks[0].span.time_start == 1.0
        assert "Hi there." in doc.blocks[0].text

    @pytest.mark.parametrize(
        ("value", "seconds"), [("00:01:02.500", 62.5), ("01:02.5", 62.5), ("1:00:00,250", 3600.25)]
    )
    def test_parse_timestamp(self, value: str, seconds: float) -> None:
        assert parse_timestamp(value) == seconds


@pytest.mark.parametrize(
    ("name", "parser"),
    [
        ("a.md", MarkdownParser),
        ("a.markdown", MarkdownParser),
        ("a.txt", TextParser),
        ("a.html", HtmlParser),
        ("a.htm", HtmlParser),
        ("a.vtt", TranscriptParser),
        ("a.srt", TranscriptParser),
    ],
)
def test_parser_for(name: str, parser: type) -> None:
    assert isinstance(parser_for(Path(name)), parser)
