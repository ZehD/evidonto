"""Source ingestion: parse files, split them into chunks of evidence and store them.

>>> from evidonto import Workspace
>>> from evidonto.ingest import ingest_sources
>>> results = ingest_sources(Workspace.discover())  # doctest: +SKIP
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from evidonto.errors import UnsupportedSourceError
from evidonto.ids import sha256_bytes, source_id
from evidonto.ingest.base import Block, ParsedDocument, Parser
from evidonto.ingest.chunker import ChunkingOptions, chunk_document
from evidonto.ingest.docling_parser import DoclingParser
from evidonto.ingest.html import HtmlParser
from evidonto.ingest.markdown import MarkdownParser
from evidonto.ingest.redact import redact_chunk
from evidonto.ingest.text import TextParser
from evidonto.ingest.transcript import TranscriptParser
from evidonto.log import get_logger
from evidonto.models import Chunk, Source
from evidonto.workspace import Workspace

log = get_logger(__name__)

__all__ = [
    "Block",
    "IngestResult",
    "ParsedDocument",
    "Parser",
    "ingest_file",
    "ingest_sources",
    "parser_for",
    "register_parser",
]

_PARSERS: list[Parser] = [
    MarkdownParser(),
    TextParser(),
    HtmlParser(),
    TranscriptParser(),
    DoclingParser(),
]


def register_parser(parser: Parser, *, first: bool = True) -> None:
    """Register an extra parser; by default it takes precedence over the built-in ones."""
    if first:
        _PARSERS.insert(0, parser)
    else:
        _PARSERS.append(parser)


def parser_for(path: Path) -> Parser:
    suffix = path.suffix.lower()
    for parser in _PARSERS:
        if suffix in parser.extensions:
            return parser
    raise UnsupportedSourceError(f"no parser for {path.name} (extension {suffix or 'none'})")


@dataclass
class IngestResult:
    path: str
    source: Source | None = None
    chunks: list[Chunk] = field(default_factory=list)
    skipped: bool = False
    redactions: int = 0
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def ingest_file(workspace: Workspace, path: Path, *, force: bool = False) -> IngestResult:
    """Parse one file and replace its chunks in the store.

    An unchanged file (same SHA-256 as the last ingestion) is skipped unless ``force`` is set.
    """
    store = workspace.store
    settings = workspace.settings
    rel = workspace.relpath(path)
    digest = sha256_bytes(path.read_bytes())
    existing = store.get_source_by_path(rel)
    if existing is not None and existing.sha256 == digest and not force:
        log.info("unchanged: %s", rel)
        return IngestResult(path=rel, source=existing, skipped=True)

    parser = parser_for(path)
    document = parser.parse(path)
    sid = existing.id if existing is not None else source_id(rel)
    source = Source(
        id=sid,
        path=rel,
        kind=document.kind,
        media_type=document.media_type,
        sha256=digest,
        title=document.title,
        url=document.url,
        metadata=document.metadata,
    )
    options = ChunkingOptions(
        max_tokens=settings.chunking.max_tokens,
        overlap_tokens=settings.chunking.overlap_tokens,
        respect_sections=settings.chunking.respect_sections,
    )
    chunks = chunk_document(sid, document, options)

    redactions = 0
    if settings.redaction.enabled:
        redacted: list[Chunk] = []
        for chunk in chunks:
            new_chunk, found = redact_chunk(chunk, settings.redaction.kinds)
            redactions += len(found)
            redacted.append(new_chunk)
        chunks = redacted

    store.upsert_source(source)
    store.replace_chunks(sid, chunks)
    log.info("ingested %s: %d chunks", rel, len(chunks))
    return IngestResult(path=rel, source=source, chunks=chunks, redactions=redactions)


def ingest_sources(
    workspace: Workspace,
    paths: list[Path] | None = None,
    *,
    force: bool = False,
    keep_going: bool = True,
) -> list[IngestResult]:
    """Ingest the given paths, or every configured source when ``paths`` is empty."""
    results: list[IngestResult] = []
    for path in workspace.source_files(paths):
        try:
            results.append(ingest_file(workspace, path, force=force))
        except Exception as exc:
            if not keep_going:
                raise
            log.warning("failed to ingest %s: %s", path, exc)
            results.append(IngestResult(path=workspace.relpath(path), error=str(exc)))
    return results
