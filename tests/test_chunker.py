from __future__ import annotations

from evidonto.ingest.chunker import ChunkingOptions, chunk_document
from evidonto.ingest.markdown import MarkdownParser
from evidonto.ingest.redact import redact, redact_chunk
from evidonto.ingest.transcript import TranscriptParser
from evidonto.models import Chunk, Span

POLICY = """# Reservations

Each reservation belongs to exactly one customer. A reservation includes at least one passenger.

## Cancellations

A reservation can be cancelled within 24 hours of booking.

Basic economy reservations cannot be modified.

## Payments

Each reservation must have a payment method.
"""


def _chunks(max_tokens: int = 350, **kwargs: object) -> list[Chunk]:
    doc = MarkdownParser().parse_text(POLICY)
    return chunk_document("src-p", doc, ChunkingOptions(max_tokens=max_tokens, **kwargs))  # type: ignore[arg-type]


def test_chunks_respect_sections() -> None:
    chunks = _chunks()
    assert [c.span.section for c in chunks] == [
        ("Reservations",),
        ("Reservations", "Cancellations"),
        ("Reservations", "Payments"),
    ]


def test_chunk_ids_are_ordinal() -> None:
    chunks = _chunks()
    assert [c.id for c in chunks] == ["src-p.c000", "src-p.c001", "src-p.c002"]
    assert [c.ordinal for c in chunks] == [0, 1, 2]


def test_chunk_spans_cover_their_blocks() -> None:
    chunks = _chunks()
    second = chunks[1]
    assert second.span.line_start == 5
    assert second.span.line_end == 9
    assert "cancelled within 24 hours" in POLICY[second.span.start : second.span.end]


def test_small_budget_splits_sections() -> None:
    chunks = _chunks(max_tokens=12)
    assert len(chunks) > 3
    assert all(c.token_count <= 30 for c in chunks)


def test_ignoring_sections_packs_blocks_together() -> None:
    chunks = _chunks(respect_sections=False)
    assert len(chunks) == 1
    assert chunks[0].span.line_start == 1


def test_transcript_chunks_keep_times() -> None:
    vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\n<v Ana>Hello.\n\n00:00:04.000 --> 00:00:06.000\n<v Bo>Hi.\n"
    doc = TranscriptParser().parse_text(vtt)
    (chunk,) = chunk_document("src-t", doc)
    assert chunk.span.time_start == 1.0
    assert chunk.span.time_end == 6.0


def test_span_describe() -> None:
    assert (
        Span(0, 10, line_start=3, line_end=5, section=("A", "B")).describe() == "lines 3-5, § A > B"
    )
    assert "00:01" in Span(0, 1, time_start=61.0, time_end=65.0).describe()


def test_redact_patterns() -> None:
    text, found = redact(
        "Mail ana@example.com or call +1 (555) 123-4567, card 4111 1111 1111 1111."
    )
    assert text == "Mail [EMAIL] or call [PHONE], card [CARD]."
    assert [r.kind for r in found] == ["email", "phone", "card"]


def test_redact_only_selected_kinds() -> None:
    text, found = redact("Mail ana@example.com", kinds=["phone"])
    assert text == "Mail ana@example.com"
    assert found == []


def test_redact_chunk_keeps_identity() -> None:
    chunk = Chunk(
        id="s.c000",
        source_id="s",
        ordinal=0,
        text="write to bo@example.org",
        span=Span(0, 23),
        token_count=4,
        sha256="0" * 64,
    )
    redacted, found = redact_chunk(chunk)
    assert redacted.id == chunk.id
    assert redacted.text == "write to [EMAIL]"
    assert len(found) == 1
