"""The traceability matrix: source excerpt → atomic rule → SHACL shape → test case.

One row per (rule, citation) pair. A rule with two citations appears twice, once for each
excerpt that justifies it; a rule without citations appears once with an empty source, which
the quality report flags.
"""

from __future__ import annotations

import csv
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from evidonto.generate.builder import select
from evidonto.generate.shapes import shapes_by_rule
from evidonto.generate.writer import read_turtle
from evidonto.models import Chunk, Proposal, RuleProposal, Source
from evidonto.report.html import render
from evidonto.validate.runner import TestSuiteResult, load_results
from evidonto.workspace import Workspace


@dataclass
class TraceRow:
    source: str
    location: str
    quote: str
    chunk_id: str
    element_kind: str
    element_id: str
    element_label: str
    statement: str
    rule_kind: str
    shape: str
    test_pass: str
    test_violate: str

    @classmethod
    def headers(cls) -> list[str]:
        return [f.name for f in fields(cls)]


def _test_status(suite: TestSuiteResult | None, rule_id: str, case: str) -> str:
    if suite is None:
        return "not run"
    results = suite.for_rule(rule_id)
    if not results:
        return "not run"
    for result in results:
        if result.skipped:
            return "skipped"
        if result.case == case:
            return result.status
    return "n/a"


def _rows_for(
    proposal: Proposal,
    *,
    chunks: dict[str, Chunk],
    sources: dict[str, Source],
    shape: str,
    suite: TestSuiteResult | None,
) -> list[TraceRow]:
    is_rule = isinstance(proposal, RuleProposal)
    statement = proposal.statement if is_rule else proposal.summary()
    rule_kind = proposal.rule_kind.value if is_rule else ""
    test_pass = _test_status(suite, proposal.id, "pass") if is_rule else ""
    test_violate = _test_status(suite, proposal.id, "violate") if is_rule else ""
    citations = proposal.citations or [None]
    rows = []
    for citation in citations:
        chunk = chunks.get(citation.chunk_id) if citation else None
        source = sources.get(chunk.source_id) if chunk else None
        rows.append(
            TraceRow(
                source=source.path if source else "",
                location=chunk.span.describe() if chunk else "",
                quote=citation.quote if citation else "",
                chunk_id=citation.chunk_id if citation else "",
                element_kind=proposal.kind.value,
                element_id=proposal.id,
                element_label=proposal.label,
                statement=statement,
                rule_kind=rule_kind,
                shape=shape,
                test_pass=test_pass,
                test_violate=test_violate,
            )
        )
    return rows


def build_matrix(workspace: Workspace, *, include_vocabulary: bool = False) -> list[TraceRow]:
    store = workspace.store
    selection = select(workspace)
    shapes_path = workspace.output_dir / workspace.settings.build.shapes_file
    shapes = shapes_by_rule(read_turtle(shapes_path)) if shapes_path.exists() else {}
    suite = load_results(workspace)
    proposals: list[Proposal] = list(selection.rules)
    if include_vocabulary:
        proposals = [*selection.vocabulary(), *proposals]
    chunks = store.get_chunks(c.chunk_id for p in proposals for c in p.citations)
    sources = {s.id: s for s in store.list_sources()}
    rows: list[TraceRow] = []
    for proposal in proposals:
        shape = shapes.get(proposal.id)
        rows.extend(
            _rows_for(
                proposal,
                chunks=chunks,
                sources=sources,
                shape=_short_iri(str(shape)) if shape else "",
                suite=suite,
            )
        )
    rows.sort(key=lambda r: (r.element_kind != "rule", r.source, r.chunk_id, r.element_label))
    return rows


def _short_iri(iri: str) -> str:
    return "shape:" + iri.rsplit("#", 1)[-1] if "#" in iri else iri


def write_csv(rows: list[TraceRow], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=TraceRow.headers())
        writer.writeheader()
        for row in rows:
            writer.writerow(asdict(row))
    return path


def write_html(rows: list[TraceRow], path: Path, *, project: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    html = render("matrix.html.j2", project=project, rows=rows, headers=TraceRow.headers())
    path.write_text(html, encoding="utf-8")
    return path
