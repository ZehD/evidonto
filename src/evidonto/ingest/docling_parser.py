"""PDF and DOCX through Docling (optional extra: ``pip install 'evidonto[docling]'``).

Docling gives each text item its page number, which the span keeps so PDF evidence is cited
by page. Tables and pictures are skipped for now; table cells often carry rules (fee tables,
allowance matrices), so this is the first thing to improve here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from evidonto.errors import MissingDependencyError, ParseError
from evidonto.ingest.base import Block, ParsedDocument
from evidonto.log import get_logger
from evidonto.models import SourceKind, Span

log = get_logger(__name__)

_SKIPPED_LABELS = {"page_header", "page_footer", "picture", "table", "formula"}
_HEADING_LABELS = {"title", "section_header"}

_MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


class DoclingParser:
    extensions = (".pdf", ".docx")
    media_type = "application/pdf"

    def __init__(self) -> None:
        self._converter: Any = None

    def _get_converter(self) -> Any:
        if self._converter is None:
            try:
                from docling.document_converter import DocumentConverter
            except ImportError as exc:  # pragma: no cover - depends on the environment
                raise MissingDependencyError("docling", extra="docling") from exc
            self._converter = DocumentConverter()
        return self._converter

    def parse(self, path: Path) -> ParsedDocument:
        converter = self._get_converter()
        try:
            result = converter.convert(str(path))
        except Exception as exc:  # docling raises several unrelated exception types
            raise ParseError(f"{path}: {exc}") from exc
        document = result.document

        blocks: list[Block] = []
        parts: list[str] = []
        offset = 0
        section: tuple[str, ...] = ()
        title: str | None = None
        for item, _level in document.iterate_items():
            text = getattr(item, "text", None)
            if not text or not text.strip():
                continue
            label = getattr(
                getattr(item, "label", None), "value", str(getattr(item, "label", "text"))
            )
            if label in _SKIPPED_LABELS:
                continue
            prov = item.prov[0] if getattr(item, "prov", None) else None
            page = getattr(prov, "page_no", None)
            text = text.strip()
            if label in _HEADING_LABELS:
                section = (text,)
                if label == "title" and title is None:
                    title = text
            if parts:
                offset += 2
            start = offset
            parts.append(text)
            offset += len(text)
            blocks.append(
                Block(
                    text=text,
                    span=Span(start=start, end=offset, page=page, section=section),
                    kind="heading" if label in _HEADING_LABELS else _kind(label),
                )
            )
        log.debug("docling extracted %d blocks from %s", len(blocks), path)
        return ParsedDocument(
            text="\n\n".join(parts),
            blocks=blocks,
            title=title or path.stem.replace("-", " ").capitalize(),
            kind=SourceKind.DOCUMENT,
            media_type=_MEDIA_TYPES.get(path.suffix.lower(), self.media_type),
            metadata={"pages": _page_count(document)},
        )


def _kind(label: str) -> str:
    return {"list_item": "list_item", "caption": "paragraph", "footnote": "paragraph"}.get(
        label, "paragraph"
    )


def _page_count(document: Any) -> int | None:
    pages = getattr(document, "pages", None)
    try:
        return len(pages) if pages is not None else None
    except TypeError:
        return None
