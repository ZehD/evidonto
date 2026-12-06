from __future__ import annotations

import csv

from evidonto.report.quality import build_quality_report
from evidonto.report.traceability import TraceRow, build_matrix, write_csv, write_html
from evidonto.review import decisions
from evidonto.validate import run_rule_tests
from evidonto.workspace import Workspace


def test_matrix_has_one_row_per_rule_citation(built_project: Workspace) -> None:
    rows = build_matrix(built_project)
    rules = built_project.store.list_proposals(kind="rule", status="accepted")
    assert len(rows) == sum(max(1, len(r.citations)) for r in rules)
    assert {r.element_kind for r in rows} == {"rule"}
    row = next(r for r in rows if "4-checked" in r.element_id)
    assert row.source == "sources/baggage-and-fares.md"
    assert row.quote == "A passenger can have at most four checked bags."
    assert row.location.startswith("lines ")
    assert row.shape.startswith("shape:")
    assert row.rule_kind == "cardinality"


def test_test_columns_before_and_after_validation(built_project: Workspace) -> None:
    rows = build_matrix(built_project)
    assert {r.test_pass for r in rows} == {"not run"}
    run_rule_tests(built_project)
    rows = build_matrix(built_project)
    compiled = [r for r in rows if r.shape]
    assert {r.test_pass for r in compiled} <= {"ok", "skipped"}
    uncompiled = [r for r in rows if not r.shape]
    assert uncompiled
    assert {r.test_pass for r in uncompiled} == {"skipped"}


def test_vocabulary_rows(built_project: Workspace) -> None:
    rows = build_matrix(built_project, include_vocabulary=True)
    kinds = {r.element_kind for r in rows}
    assert kinds == {"class", "property", "individual", "rule"}
    # rules first
    assert rows[0].element_kind == "rule"


def test_csv(built_project: Workspace) -> None:
    path = write_csv(build_matrix(built_project), built_project.output_dir / "trace.csv")
    with path.open(encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == TraceRow.headers()
        assert len(list(reader)) == len(build_matrix(built_project))


def test_html(built_project: Workspace) -> None:
    path = write_html(
        build_matrix(built_project), built_project.output_dir / "trace.html", project="airline"
    )
    html = path.read_text(encoding="utf-8")
    assert html.startswith("<!doctype html>") or html.startswith("<!DOCTYPE html>")
    assert "Traceability matrix" in html
    assert "A passenger can have at most four checked bags." in html


def test_html_escapes_quotes(built_project: Workspace) -> None:
    rows = build_matrix(built_project)
    rows[0].quote = "<script>alert(1)</script>"
    html = write_html(rows, built_project.output_dir / "x.html", project="p").read_text(
        encoding="utf-8"
    )
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_quality_report(built_project: Workspace) -> None:
    report = build_quality_report(built_project)
    assert report.built
    assert report.pending_review == 0
    assert report.proposals["rule"]["accepted"] > 0
    assert report.rules_not_compiled
    assert report.rule_tests == {}
    run_rule_tests(built_project)
    report = build_quality_report(built_project)
    assert report.rule_tests["failed"] == 0
    assert report.shapes_valid is True
    markdown = report.to_markdown()
    assert markdown.startswith("# Quality report: airline")
    assert "Rules not compiled" in markdown


def test_quality_report_counts_pending(proposed_project: Workspace) -> None:
    report = build_quality_report(proposed_project)
    assert not report.built
    assert report.pending_review == len(proposed_project.store.list_proposals())
    decisions.accept_all(proposed_project.store)
    assert build_quality_report(proposed_project).pending_review == 0
