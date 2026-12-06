"""Project commands: init, ingest, evidence, status."""

from __future__ import annotations

from pathlib import Path

import click

from evidonto.cli.common import AppContext, handle_errors, output_format_option, pass_app
from evidonto.cli.console import echo_json, echo_table, heading, plural, success, warn
from evidonto.ingest import ingest_sources
from evidonto.models import ProposalKind
from evidonto.textutil import truncate
from evidonto.workspace import Workspace


@click.command("init")
@click.argument(
    "directory", required=False, default=".", type=click.Path(file_okay=False, path_type=Path)
)
@click.option("--name", help="Project name (default: the folder name).")
@click.option("--base-iri", help="Namespace of the ontology, e.g. https://example.org/airline#")
@click.option("--prefix", default="ex", show_default=True, help="Turtle prefix for the namespace.")
@click.option("--force", is_flag=True, help="Overwrite an existing evidonto.toml.")
@handle_errors
def init_command(
    directory: Path, name: str | None, base_iri: str | None, prefix: str, force: bool
) -> None:
    """Create a new evidonto project in DIRECTORY."""
    workspace = Workspace.init(directory, name=name, base_iri=base_iri, prefix=prefix, force=force)
    project = workspace.settings.project
    success(f"created project {project.name!r} in {workspace.root}")
    click.echo(f"  namespace: {project.base_iri}")
    click.echo("")
    click.echo("Next steps:")
    click.echo("  1. put documents, transcripts or saved web pages in sources/")
    click.echo("  2. evidonto ingest")
    click.echo("  3. evidonto propose")
    click.echo("  4. evidonto review interactive   (or: evidonto review accept --all)")
    click.echo("  5. evidonto build && evidonto validate")
    workspace.close()


@click.command("ingest")
@click.argument("paths", nargs=-1, type=click.Path(exists=True, path_type=Path))
@click.option("--force", is_flag=True, help="Re-ingest files even when they have not changed.")
@pass_app
@handle_errors
def ingest_command(app: AppContext, paths: tuple[Path, ...], force: bool) -> None:
    """Parse sources and store them as chunks of evidence.

    Without PATHS, ingests every file under the folders listed in [sources] paths.
    """
    workspace = app.workspace
    results = ingest_sources(workspace, list(paths) or None, force=force)
    if not results:
        warn("no source files found; add files to sources/ or pass paths")
        return
    rows = []
    for result in results:
        if result.error:
            state = click.style("error", fg="red")
            detail = truncate(result.error, 60)
        elif result.skipped:
            state, detail = "unchanged", ""
        else:
            state = click.style("ingested", fg="green")
            detail = plural(len(result.chunks), "chunk")
            if result.redactions:
                detail += f", {plural(result.redactions, 'redaction')}"
        kind = result.source.kind.value if result.source else ""
        rows.append((result.path, kind, state, detail))
    echo_table(rows, ["source", "kind", "status", "detail"])
    failed = sum(1 for r in results if r.error)
    if failed:
        raise click.ClickException(f"{plural(failed, 'source')} failed to ingest")


@click.group("evidence")
def evidence_group() -> None:
    """Inspect ingested sources and chunks."""


@evidence_group.command("sources")
@output_format_option("table", "json")
@pass_app
@handle_errors
def evidence_sources(app: AppContext, fmt: str) -> None:
    """List ingested sources."""
    store = app.workspace.store
    sources = store.list_sources()
    if fmt == "json":
        echo_json(
            [
                {
                    "id": s.id,
                    "path": s.path,
                    "kind": s.kind.value,
                    "title": s.title,
                    "chunks": store.count_chunks(s.id),
                    "sha256": s.sha256,
                }
                for s in sources
            ]
        )
        return
    echo_table(
        [(s.id, s.path, s.kind.value, store.count_chunks(s.id), s.title or "") for s in sources],
        ["id", "path", "kind", "chunks", "title"],
        empty="No sources yet. Run `evidonto ingest`.",
    )


@evidence_group.command("chunks")
@click.option("--source", "source_id", help="Only chunks of this source ID.")
@pass_app
@handle_errors
def evidence_chunks(app: AppContext, source_id: str | None) -> None:
    """List chunks with their location."""
    chunks = app.workspace.store.list_chunks(source_id)
    echo_table(
        [(c.id, c.token_count, c.span.describe(), truncate(c.text, 50)) for c in chunks],
        ["id", "tokens", "location", "text"],
        empty="No chunks.",
    )


@evidence_group.command("show")
@click.argument("chunk_id")
@pass_app
@handle_errors
def evidence_show(app: AppContext, chunk_id: str) -> None:
    """Print one chunk in full."""
    store = app.workspace.store
    chunk = store.get_chunk(chunk_id)
    source = store.get_source(chunk.source_id)
    heading(chunk.id)
    click.echo(f"source:   {source.path}")
    click.echo(f"location: {chunk.span.describe()}")
    click.echo(f"tokens:   {chunk.token_count}")
    click.echo("")
    click.echo(chunk.text)


@click.command("status")
@output_format_option("table", "json")
@pass_app
@handle_errors
def status_command(app: AppContext, fmt: str) -> None:
    """Summary of the project: evidence, proposals, reviews and the last build."""
    workspace = app.workspace
    stats = workspace.store.stats()
    last_build = workspace.store.last_run("build")
    if fmt == "json":
        stats["last_build"] = last_build.finished_at if last_build else None
        echo_json(stats)
        return
    project = workspace.settings.project
    heading(f"{project.name}  ({project.base_iri})")
    click.echo(f"root:      {workspace.root}")
    click.echo(
        f"backend:   {workspace.settings.llm.provider}"
        + (
            f" / {workspace.settings.llm.model}"
            if workspace.settings.llm.provider != "heuristic"
            else ""
        )
    )
    click.echo(
        f"evidence:  {plural(stats['sources'], 'source')}, {plural(stats['chunks'], 'chunk')}"
    )
    click.echo("")
    rows = []
    for kind in ProposalKind:
        counts = stats["proposals"].get(kind.value, {})
        rows.append(
            (
                kind.value,
                counts.get("pending", 0),
                counts.get("accepted", 0),
                counts.get("rejected", 0),
            )
        )
    echo_table(rows, ["proposals", "pending", "accepted", "rejected"])
    click.echo("")
    click.echo(f"reviews:   {stats['reviews']}")
    click.echo(f"questions: {stats['competency_questions']}")
    if last_build and last_build.finished_at:
        counts = last_build.stats.get("counts", {})
        click.echo(
            f"last build: {last_build.finished_at:%Y-%m-%d %H:%M} UTC, "
            f"{counts.get('shapes', 0)} shapes, {counts.get('rules_skipped', 0)} rules not compiled"
        )
    else:
        click.echo("last build: never")
