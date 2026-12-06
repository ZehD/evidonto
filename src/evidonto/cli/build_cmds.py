"""Build-side commands: build, validate, cq, report, export, bench."""

from __future__ import annotations

import json
from pathlib import Path

import click
from rdflib import Graph

from evidonto.cli.common import AppContext, handle_errors, output_format_option, pass_app
from evidonto.cli.console import echo_json, echo_table, heading, plural, status, success, warn
from evidonto.cq.generate import generate_from_vocabulary, generate_with_llm
from evidonto.cq.sparql import run_cqs
from evidonto.export.graphrag import export_schema
from evidonto.export.jsonld import export_context
from evidonto.export.toolcall import export_validator
from evidonto.generate import build_project, load_build
from evidonto.generate.builder import select
from evidonto.ids import cq_id
from evidonto.llm import create_provider
from evidonto.models import CompetencyQuestion
from evidonto.propose.backends import ProposalContext
from evidonto.report.html import render
from evidonto.report.quality import build_quality_report
from evidonto.report.traceability import build_matrix, write_csv, write_html
from evidonto.textutil import truncate
from evidonto.validate import run_rule_tests, validate_data


@click.command("build")
@click.option(
    "--include-pending", is_flag=True, default=None, help="Also build proposals not reviewed yet."
)
@pass_app
@handle_errors
def build_command(app: AppContext, include_pending: bool | None) -> None:
    """Generate the ontology, the SHACL shapes and the provenance graph."""
    workspace = app.workspace
    result = build_project(workspace, include_pending=include_pending)
    counts = result.counts
    success(
        f"built {plural(counts['classes'], 'class', 'classes')}, {plural(counts['properties'], 'property', 'properties')}, "
        f"{plural(counts['individuals'], 'individual')}, {plural(counts['shapes'], 'shape')}"
    )
    for path in (result.ontology_path, result.shapes_path, result.provenance_path):
        click.echo(f"  {path.relative_to(workspace.root)}")
    if result.skipped_rules:
        warn(f"{plural(len(result.skipped_rules), 'rule')} not compiled to SHACL:")
        for rule_id, reason in sorted(result.skipped_rules.items()):
            click.echo(f"    {rule_id}: {reason}", err=True)
    for message in result.warnings:
        warn(message)


@click.command("validate")
@click.option(
    "--data",
    "data_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Validate this RDF file against the built shapes instead of running the rule tests.",
)
@click.option("--rule", "rule_ids", multiple=True, help="Only test this rule (repeatable).")
@click.option("--no-meta", is_flag=True, help="Skip the SHACL-SHACL check of the shapes graph.")
@output_format_option("table", "json")
@pass_app
@handle_errors
def validate_command(
    app: AppContext, data_path: Path | None, rule_ids: tuple[str, ...], no_meta: bool, fmt: str
) -> None:
    """Test every rule against a passing and a violating fixture.

    With --data, validates a data graph against all shapes of the last build.
    """
    workspace = app.workspace
    if data_path is not None:
        outcome = validate_data(workspace, data_path)
        if fmt == "json":
            echo_json({"conforms": outcome.conforms, "issues": [vars(i) for i in outcome.issues]})
        else:
            if outcome.conforms:
                success(f"{data_path} conforms")
            else:
                echo_table(
                    [
                        (
                            i.severity,
                            truncate(i.focus_node, 40),
                            i.path or "",
                            truncate(i.message, 60),
                        )
                        for i in outcome.issues
                    ],
                    ["severity", "focus node", "path", "message"],
                )
        if not outcome.conforms:
            raise SystemExit(1)
        return

    suite = run_rule_tests(
        workspace, rule_ids=list(rule_ids) or None, check_meta=False if no_meta else None
    )
    if fmt == "json":
        echo_json(suite.to_dict())
    else:
        if suite.shapes_valid is False:
            warn(f"shapes graph is not valid SHACL: {truncate(suite.shapes_message, 200)}")
        echo_table(
            [(r.rule_id, r.case, status(r.status), truncate(r.reason, 70)) for r in suite.results],
            ["rule", "case", "result", "detail"],
            empty="No rules to test. Accept some rule proposals and run `evidonto build`.",
        )
        click.echo("")
        summary = f"{suite.passed} passed, {suite.failed} failed, {suite.skipped} skipped"
        (success if suite.ok else warn)(summary)
    if not suite.ok:
        raise SystemExit(1)


# ---------------------------------------------------------------------- competency questions


@click.group("cq")
def cq_group() -> None:
    """Competency questions the ontology must answer."""


@cq_group.command("generate")
@click.option(
    "--llm", "use_llm", is_flag=True, help="Ask the configured LLM instead of using templates."
)
@click.option(
    "--limit", default=15, show_default=True, help="With --llm, maximum number of questions."
)
@pass_app
@handle_errors
def cq_generate(app: AppContext, use_llm: bool, limit: int) -> None:
    """Generate questions from the accepted vocabulary."""
    workspace = app.workspace
    selection = select(workspace)
    if use_llm:
        settings = workspace.settings
        provider = create_provider(settings.llm, root=workspace.root)
        context = ProposalContext.from_proposals(
            selection.vocabulary(),
            project=settings.project.name,
            language=settings.project.language,
        )
        questions = generate_with_llm(provider, context, limit=limit)
    else:
        questions = generate_from_vocabulary(
            selection.classes, selection.properties, selection.individuals
        )
    existing = {cq.id for cq in workspace.store.list_cqs()}
    added = 0
    for question in questions:
        if question.id not in existing:
            workspace.store.upsert_cq(question)
            added += 1
    success(f"added {plural(added, 'question')} ({len(questions) - added} already known)")


@cq_group.command("add")
@click.argument("question")
@click.option(
    "--element",
    "elements",
    multiple=True,
    help="Label of a class or property the answer needs (repeatable).",
)
@click.option(
    "--sparql",
    "sparql_file",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="File with a hand-written ASK query.",
)
@pass_app
@handle_errors
def cq_add(
    app: AppContext, question: str, elements: tuple[str, ...], sparql_file: Path | None
) -> None:
    """Add a question by hand."""
    if not elements and sparql_file is None:
        raise click.UsageError("give at least one --element or a --sparql file")
    sparql = sparql_file.read_text(encoding="utf-8") if sparql_file else None
    cq = CompetencyQuestion(
        id=cq_id(question),
        question=question,
        elements=list(elements),
        sparql=sparql,
        origin="manual",
    )
    app.workspace.store.upsert_cq(cq)
    success(f"added {cq.id}")


@cq_group.command("list")
@pass_app
@handle_errors
def cq_list(app: AppContext) -> None:
    """List questions with their last result."""
    questions = app.workspace.store.list_cqs()

    def result(cq: CompetencyQuestion) -> str:
        if cq.last_result is None:
            return status("not run")
        return status("ok" if cq.last_result else "fail")

    echo_table(
        [(cq.id, cq.origin, result(cq), truncate(cq.question, 70)) for cq in questions],
        ["id", "origin", "result", "question"],
        empty="No competency questions. Run `evidonto cq generate`.",
    )


@cq_group.command("remove")
@click.argument("question_id")
@pass_app
@handle_errors
def cq_remove(app: AppContext, question_id: str) -> None:
    """Delete a question."""
    app.workspace.store.delete_cq(question_id)
    success(f"removed {question_id}")


@cq_group.command("run")
@click.option("--show-sparql", is_flag=True, help="Print the query of each failing question.")
@pass_app
@handle_errors
def cq_run(app: AppContext, show_sparql: bool) -> None:
    """Check every question against the last build."""
    results = run_cqs(app.workspace)
    if not results:
        click.echo("No competency questions. Run `evidonto cq generate`.")
        return
    echo_table(
        [
            (
                r.question.id,
                status("ok" if r.passed else "fail"),
                truncate(r.question.question, 60),
                ", ".join(r.missing) or (truncate(r.error, 40) if r.error else ""),
            )
            for r in results
        ],
        ["id", "result", "question", "missing"],
    )
    passed = sum(1 for r in results if r.passed)
    click.echo("")
    (success if passed == len(results) else warn)(f"{passed}/{len(results)} questions answered")
    if show_sparql:
        for r in results:
            if not r.passed:
                heading(f"\n{r.question.id}")
                click.echo(r.sparql)


# ---------------------------------------------------------------------- reports


@click.group("report")
def report_group() -> None:
    """Traceability matrix and quality report."""


@report_group.command("trace")
@click.option(
    "--format", "fmt", type=click.Choice(["csv", "html"]), default="html", show_default=True
)
@click.option(
    "--vocabulary",
    is_flag=True,
    help="Include classes, properties and individuals, not only rules.",
)
@click.option(
    "--output", "-o", type=click.Path(dir_okay=False, path_type=Path), help="Output file."
)
@pass_app
@handle_errors
def report_trace(app: AppContext, fmt: str, vocabulary: bool, output: Path | None) -> None:
    """Write the traceability matrix: source -> rule -> shape -> test."""
    workspace = app.workspace
    rows = build_matrix(workspace, include_vocabulary=vocabulary)
    if not rows:
        warn("the matrix is empty: no accepted proposals with evidence")
    path = output or workspace.output_dir / f"traceability.{fmt}"
    if fmt == "csv":
        write_csv(rows, path)
    else:
        write_html(rows, path, project=workspace.settings.project.name)
    success(f"wrote {plural(len(rows), 'row')} to {path}")


@report_group.command("quality")
@click.option(
    "--format", "fmt", type=click.Choice(["md", "json", "html"]), default="md", show_default=True
)
@click.option(
    "--output",
    "-o",
    type=click.Path(dir_okay=False, path_type=Path),
    help="Write to a file instead of stdout.",
)
@pass_app
@handle_errors
def report_quality(app: AppContext, fmt: str, output: Path | None) -> None:
    """Summarize evidence coverage, review progress and test results."""
    report = build_quality_report(app.workspace)
    if fmt == "json":
        text = json.dumps(report.to_dict(), indent=2, ensure_ascii=False)
    elif fmt == "html":
        text = render("quality.html.j2", project=report.project, report=report)
    else:
        text = report.to_markdown()
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text + "\n", encoding="utf-8")
        success(f"wrote {output}")
    else:
        click.echo(text)


# ---------------------------------------------------------------------- exports


@click.group("export")
def export_group() -> None:
    """Export the built ontology for other tools."""


@export_group.command("jsonld")
@click.option("--output", "-o", type=click.Path(dir_okay=False, path_type=Path))
@pass_app
@handle_errors
def export_jsonld(app: AppContext, output: Path | None) -> None:
    """JSON-LD @context that maps JSON keys to ontology terms."""
    ontology, _ = load_build(app.workspace)
    path = export_context(app.workspace, ontology, output)
    success(f"wrote {path}")


@export_group.command("graphrag")
@click.option("--output", "-o", type=click.Path(dir_okay=False, path_type=Path))
@pass_app
@handle_errors
def export_graphrag(app: AppContext, output: Path | None) -> None:
    """Entity and relation types for GraphRAG-style extraction."""
    ontology, _ = load_build(app.workspace)
    path = export_schema(app.workspace, ontology, output)
    success(f"wrote {path}")


@export_group.command("toolcall")
@click.option(
    "--tools",
    "tools_path",
    required=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Tool definitions in the OpenAI function-calling format.",
)
@click.option("--output-dir", type=click.Path(file_okay=False, path_type=Path))
@pass_app
@handle_errors
def export_toolcall(app: AppContext, tools_path: Path, output_dir: Path | None) -> None:
    """Pre-execution validator for agent tool calls (planned for v0.5)."""
    path = export_validator(app.workspace, tools_path, output_dir)
    success(f"wrote {path}")


# ---------------------------------------------------------------------- benchmark


@click.group("bench")
def bench_group() -> None:
    """Compare the built ontology with a reference."""


@bench_group.command("compare")
@click.argument("reference", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--show",
    type=click.Choice(["none", "missing", "extra", "all"]),
    default="missing",
    show_default=True,
)
@output_format_option("table", "json")
@pass_app
@handle_errors
def bench_compare(app: AppContext, reference: Path, show: str, fmt: str) -> None:
    """Precision, recall and F1 of the built terms against REFERENCE (matched by label)."""
    from evidonto.bench.compare import compare

    ontology, _ = load_build(app.workspace)
    ref = Graph()
    ref.parse(reference)
    result = compare(ontology, ref)
    if fmt == "json":
        echo_json(result.to_dict())
        return
    rows = []
    for kind, score in [*result.scores.items(), ("overall", result.overall())]:
        rows.append(
            (
                kind,
                score.true_positives,
                score.false_positives,
                score.false_negatives,
                f"{score.precision:.2f}",
                f"{score.recall:.2f}",
                f"{score.f1:.2f}",
            )
        )
    echo_table(rows, ["terms", "tp", "fp", "fn", "precision", "recall", "f1"])
    if show in ("missing", "all"):
        for kind, labels in result.missing.items():
            if labels:
                click.echo(f"\nmissing {kind}: " + ", ".join(labels))
    if show in ("extra", "all"):
        for kind, labels in result.extra.items():
            if labels:
                click.echo(f"\nextra {kind}: " + ", ".join(labels))


__all__ = [
    "bench_group",
    "build_command",
    "cq_group",
    "export_group",
    "report_group",
    "validate_command",
]
