"""Group parsed blocks into chunks that fit a token budget.

Chunks are the unit of evidence: proposals cite chunks, and the model sees one chunk per
request. A chunk never mixes two top-level sections when ``respect_sections`` is on, because
rules often only make sense under their heading ("Cancellations", "Changes").
"""

from __future__ import annotations

from dataclasses import dataclass

from evidonto.ids import chunk_id, sha256_text
from evidonto.ingest.base import Block, ParsedDocument
from evidonto.models import Chunk, Span
from evidonto.textutil import estimate_tokens, iter_sentences


@dataclass
class ChunkingOptions:
    max_tokens: int = 350
    overlap_tokens: int = 0
    respect_sections: bool = True


def chunk_document(
    source_id: str, document: ParsedDocument, options: ChunkingOptions | None = None
) -> list[Chunk]:
    options = options or ChunkingOptions()
    groups: list[list[Block]] = []
    current: list[Block] = []
    current_tokens = 0

    for block in _split_oversized(document.blocks, options.max_tokens):
        tokens = estimate_tokens(block.text)
        starts_section = block.is_heading and options.respect_sections
        if current and (starts_section or current_tokens + tokens > options.max_tokens):
            groups.append(current)
            current = _overlap(current, options.overlap_tokens) if not starts_section else []
            current_tokens = sum(estimate_tokens(b.text) for b in current)
        current.append(block)
        current_tokens += tokens
    if current:
        groups.append(current)

    chunks: list[Chunk] = []
    for group in groups:
        if all(block.is_heading for block in group):
            continue  # a heading followed directly by another heading carries no evidence
        text = "\n\n".join(block.text for block in group)
        ordinal = len(chunks)
        chunks.append(
            Chunk(
                id=chunk_id(source_id, ordinal),
                source_id=source_id,
                ordinal=ordinal,
                text=text,
                span=_merge_spans(group),
                token_count=estimate_tokens(text),
                sha256=sha256_text(text),
            )
        )
    return chunks


def _overlap(previous: list[Block], budget: int) -> list[Block]:
    """Carry the last block of the previous chunk when it fits in the overlap budget."""
    if budget <= 0 or not previous:
        return []
    last = previous[-1]
    if last.is_heading or estimate_tokens(last.text) > budget:
        return []
    return [last]


def _split_oversized(blocks: list[Block], max_tokens: int) -> list[Block]:
    """Split blocks larger than the budget at sentence boundaries."""
    result: list[Block] = []
    for block in blocks:
        if estimate_tokens(block.text) <= max_tokens:
            result.append(block)
            continue
        piece_start: int | None = None
        piece_end = 0
        piece_tokens = 0
        for start, end in iter_sentences(block.text):
            tokens = estimate_tokens(block.text[start:end])
            if piece_start is not None and piece_tokens + tokens > max_tokens:
                result.append(_sub_block(block, piece_start, piece_end))
                piece_start, piece_tokens = None, 0
            if piece_start is None:
                piece_start = start
            piece_end = end
            piece_tokens += tokens
        if piece_start is not None:
            result.append(_sub_block(block, piece_start, piece_end))
    return result


def _sub_block(block: Block, start: int, end: int) -> Block:
    # Offsets inside the block text map to the source only approximately when the parser
    # normalised the text (HTML, transcripts); line numbers stay those of the whole block.
    span = Span(
        start=block.span.start + start,
        end=min(block.span.end, block.span.start + end),
        line_start=block.span.line_start,
        line_end=block.span.line_end,
        page=block.span.page,
        time_start=block.span.time_start,
        time_end=block.span.time_end,
        speaker=block.span.speaker,
        section=block.span.section,
        locator=block.span.locator,
    )
    return Block(text=block.text[start:end], span=span, kind=block.kind)


def _merge_spans(blocks: list[Block]) -> Span:
    first, last = blocks[0].span, blocks[-1].span
    speakers = {b.span.speaker for b in blocks if b.span.speaker}
    times_start = [b.span.time_start for b in blocks if b.span.time_start is not None]
    times_end = [b.span.time_end for b in blocks if b.span.time_end is not None]
    pages = [b.span.page for b in blocks if b.span.page is not None]
    content = next((b for b in blocks if not b.is_heading), blocks[0])
    return Span(
        start=first.start,
        end=last.end,
        line_start=first.line_start,
        line_end=last.line_end,
        page=pages[0] if pages else None,
        time_start=min(times_start) if times_start else None,
        time_end=max(times_end) if times_end else None,
        speaker=speakers.pop() if len(speakers) == 1 else None,
        section=content.span.section,
        locator=first.locator,
    )
