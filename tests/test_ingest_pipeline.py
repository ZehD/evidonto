from __future__ import annotations

import pytest

from evidonto.errors import UnsupportedSourceError
from evidonto.ingest import ingest_file, ingest_sources
from evidonto.models import SourceKind
from evidonto.workspace import Workspace


def test_ingest_the_example(fresh_project: Workspace) -> None:
    results = ingest_sources(fresh_project)
    assert len(results) == 4
    assert all(r.ok for r in results)
    kinds = {r.path.rsplit("/", 1)[-1]: r.source.kind for r in results if r.source}
    assert kinds["booking-faq.html"] is SourceKind.WEB
    assert kinds["interview-operations-lead.vtt"] is SourceKind.INTERVIEW
    assert kinds["baggage-and-fares.md"] is SourceKind.DOCUMENT
    stats = fresh_project.store.stats()
    assert stats["sources"] == 4
    assert stats["chunks"] == sum(len(r.chunks) for r in results)


def test_unchanged_files_are_skipped(ingested_project: Workspace) -> None:
    results = ingest_sources(ingested_project)
    assert all(r.skipped for r in results)


def test_force_reingests(ingested_project: Workspace) -> None:
    before = ingested_project.store.count_chunks()
    results = ingest_sources(ingested_project, force=True)
    assert not any(r.skipped for r in results)
    assert ingested_project.store.count_chunks() == before


def test_changed_file_is_reingested(ingested_project: Workspace) -> None:
    path = ingested_project.root / "sources" / "baggage-and-fares.md"
    path.write_text(
        path.read_text(encoding="utf-8") + "\n## Pets\n\nPets travel in the cabin.\n",
        encoding="utf-8",
    )
    results = {r.path: r for r in ingest_sources(ingested_project)}
    assert not results["sources/baggage-and-fares.md"].skipped
    assert results["sources/booking-faq.html"].skipped
    chunks = ingested_project.store.list_chunks(results["sources/baggage-and-fares.md"].source.id)  # type: ignore[union-attr]
    assert any("Pets travel" in c.text for c in chunks)


def test_unsupported_file_raises(empty_project: Workspace) -> None:
    path = empty_project.root / "sources" / "data.xyz"
    path.write_text("?", encoding="utf-8")
    with pytest.raises(UnsupportedSourceError):
        ingest_file(empty_project, path)


def test_failures_are_collected_when_keep_going(empty_project: Workspace) -> None:
    path = empty_project.root / "sources" / "data.xyz"
    path.write_text("?", encoding="utf-8")
    (result,) = ingest_sources(empty_project, [path])
    assert result.error
    assert not result.ok
    with pytest.raises(UnsupportedSourceError):
        ingest_sources(empty_project, [path], keep_going=False)


def test_redaction_when_enabled(empty_project: Workspace) -> None:
    empty_project.settings.redaction.enabled = True
    path = empty_project.root / "sources" / "notes.txt"
    path.write_text("Contact the lead at lead@acme.example for exceptions.", encoding="utf-8")
    result = ingest_file(empty_project, path)
    assert result.redactions == 1
    assert "[EMAIL]" in result.chunks[0].text
    stored = empty_project.store.list_chunks(result.source.id)  # type: ignore[union-attr]
    assert "lead@acme.example" not in stored[0].text


def test_source_metadata(ingested_project: Workspace) -> None:
    faq = next(s for s in ingested_project.store.list_sources() if s.path.endswith(".html"))
    assert faq.title
    assert faq.media_type == "text/html"
    assert len(faq.sha256) == 64
