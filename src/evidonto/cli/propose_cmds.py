"""Proposal and review commands: propose, proposals, review."""

from __future__ import annotations

import click

from evidonto.cli.common import AppContext, handle_errors, output_format_option, pass_app
from evidonto.cli.console import echo_json, echo_table, heading, plural, status, success, warn
from evidonto.models import Chunk, ProposalKind, ProposalStatus
from evidonto.propose import ProposeOptions, build_backend, run_propose
from evidonto.review import decisions
from evidonto.review.session import describe, run_session
from evidonto.textutil import truncate

KIND_CHOICE = click.Choice([k.value for k in ProposalKind])
STATUS_CHOICE = click.Choice([s.value for s in ProposalStatus])


@click.command("propose")
@click.option(
    "--only", type=click.Choice(["all", "vocabulary", "rules"]), default="all", show_default=True
)
@click.option(
    "--source", "sources", multiple=True, help="Only chunks of this source ID (repeatable)."
)
@click.option("--limit", type=int, help="Process at most this many chunks.")
@click.option("--provider", help="Override [llm] provider for this run.")
@click.option("--model", help="Override [llm] model for this run.")
@click.option("--dry-run", is_flag=True, help="Show what would be proposed without storing it.")
@pass_app
@handle_errors
def propose_command(
    app: AppContext,
    only: str,
    sources: tuple[str, ...],
    limit: int | None,
    provider: str | None,
    model: str | None,
    dry_run: bool,
) -> None:
    """Propose vocabulary and atomic rules from the ingested evidence."""
    workspace = app.workspace
    if provider:
        workspace.settings.llm.provider = provider
    if model:
        workspace.settings.llm.model = model
    backend = build_backend(workspace.settings, root=workspace.root)

    def progress(phase: str, index: int, total: int, chunk: Chunk) -> None:
        if app.verbosity:
            click.echo(f"  {phase:<10} {index + 1}/{total}  {chunk.id}", err=True)

    label = backend.name + (f" ({backend.model})" if backend.model else "")
    click.echo(f"Proposing with {label}...")
    report = run_propose(
        workspace,
        ProposeOptions(only=only, source_ids=list(sources), limit=limit, dry_run=dry_run),  # type: ignore[arg-type]
        backend=backend,
        progress=progress,
    )
    if report.chunks == 0:
        warn("no evidence to work from; run `evidonto ingest` first")
        return
    new = ", ".join(f"{plural(n, kind)}" for kind, n in sorted(report.new.items())) or "nothing new"
    prefix = "would add" if dry_run else "added"
    success(f"{prefix} {new} from {plural(report.chunks, 'chunk')}")
    if report.existing:
        click.echo(f"  {plural(report.existing, 'proposal')} already known (new evidence merged)")
    if report.usage is not None and report.usage.total_tokens:
        click.echo(
            f"  tokens: {report.usage.prompt_tokens} in, {report.usage.completion_tokens} out"
        )
    for err in report.errors:
        warn(err)
    if dry_run:
        for proposal in report.proposals:
            click.echo(f"  {proposal.kind.value:<10} {proposal.summary()}")


@click.group("proposals")
def proposals_group() -> None:
    """Browse proposals."""


@proposals_group.command("list")
@click.option("--kind", type=KIND_CHOICE)
@click.option("--status", "status_", type=STATUS_CHOICE)
@output_format_option("table", "json")
@pass_app
@handle_errors
def proposals_list(app: AppContext, kind: str | None, status_: str | None, fmt: str) -> None:
    """List proposals, optionally filtered by kind and status."""
    proposals = app.workspace.store.list_proposals(kind=kind, status=status_)
    if fmt == "json":
        echo_json(
            [
                {
                    "id": p.id,
                    "kind": p.kind.value,
                    "label": p.label,
                    "status": p.status.value,
                    "confidence": p.confidence,
                    "citations": len(p.citations),
                    **p.payload(),
                }
                for p in proposals
            ]
        )
        return
    echo_table(
        [
            (
                p.id,
                p.kind.value,
                status(p.status.value),
                truncate(p.summary(), 50),
                len(p.citations),
            )
            for p in proposals
        ],
        ["id", "kind", "status", "summary", "evidence"],
        empty="No proposals. Run `evidonto propose`.",
    )


@proposals_group.command("show")
@click.argument("proposal_id")
@pass_app
@handle_errors
def proposals_show(app: AppContext, proposal_id: str) -> None:
    """Show a proposal with the evidence it cites and its review history."""
    store = app.workspace.store
    proposal = decisions.resolve(store, proposal_id)
    chunks = store.get_chunks(c.chunk_id for c in proposal.citations)
    click.echo(describe(proposal, chunks))
    click.echo(f"  status: {status(proposal.status.value)}")
    history = store.list_reviews(proposal.id)
    if history:
        click.echo("  history:")
        for record in history:
            note = f" ({record.note})" if record.note else ""
            click.echo(
                f"    {record.decided_at:%Y-%m-%d %H:%M}  {record.decision.value:<7} by {record.reviewer}{note}"
            )


@click.group("review")
def review_group() -> None:
    """Accept, reject or edit proposals."""


@review_group.command("accept")
@click.argument("proposal_ids", nargs=-1)
@click.option("--all", "accept_everything", is_flag=True, help="Accept every pending proposal.")
@click.option("--kind", type=KIND_CHOICE, help="With --all, only this kind.")
@click.option(
    "--min-confidence", type=float, help="With --all, only proposals at or above this confidence."
)
@click.option("--note", default="", help="Note stored with the decision.")
@pass_app
@handle_errors
def review_accept(
    app: AppContext,
    proposal_ids: tuple[str, ...],
    accept_everything: bool,
    kind: str | None,
    min_confidence: float | None,
    note: str,
) -> None:
    """Accept proposals by ID (or ID prefix)."""
    store = app.workspace.store
    if accept_everything:
        accepted = decisions.accept_all(
            store,
            kind=ProposalKind(kind) if kind else None,
            min_confidence=min_confidence,
            note=note,
        )
    elif proposal_ids:
        accepted = decisions.accept(store, proposal_ids, note=note)
    else:
        raise click.UsageError("give proposal IDs or --all")
    success(f"accepted {plural(len(accepted), 'proposal')}")


@review_group.command("reject")
@click.argument("proposal_ids", nargs=-1, required=True)
@click.option("--note", default="", help="Why the proposal is rejected.")
@pass_app
@handle_errors
def review_reject(app: AppContext, proposal_ids: tuple[str, ...], note: str) -> None:
    """Reject proposals by ID (or ID prefix)."""
    rejected = decisions.reject(app.workspace.store, proposal_ids, note=note)
    success(f"rejected {plural(len(rejected), 'proposal')}")


@review_group.command("reset")
@click.argument("proposal_ids", nargs=-1, required=True)
@pass_app
@handle_errors
def review_reset(app: AppContext, proposal_ids: tuple[str, ...]) -> None:
    """Put proposals back to pending."""
    changed = decisions.reset(app.workspace.store, proposal_ids)
    success(f"reset {plural(len(changed), 'proposal')} to pending")


@review_group.command("edit")
@click.argument("proposal_id")
@click.argument("assignments", nargs=-1, required=True)
@click.option("--note", default="")
@click.option("--keep-status", is_flag=True, help="Do not accept the proposal after editing it.")
@pass_app
@handle_errors
def review_edit(
    app: AppContext, proposal_id: str, assignments: tuple[str, ...], note: str, keep_status: bool
) -> None:
    """Edit fields of a proposal: FIELD=VALUE ...

    \b
    Examples:
      evidonto review edit cls-booking label=Reservation
      evidonto review edit rule-reservation-with-1-5 params.max=6
      evidonto review edit rule-cancellation path="target reservation/status"
    """
    changes = decisions.parse_assignments(assignments)
    updated = decisions.edit(
        app.workspace.store, proposal_id, changes, note=note, accept_after=not keep_status
    )
    success(f"updated {updated.id} ({updated.status.value})")


@review_group.command("interactive")
@click.option("--kind", type=KIND_CHOICE, help="Only review this kind.")
@pass_app
@handle_errors
def review_interactive(app: AppContext, kind: str | None) -> None:
    """Review pending proposals one by one."""
    result = run_session(app.workspace.store, kind=ProposalKind(kind) if kind else None)
    click.echo("")
    success(
        f"{len(result.accepted)} accepted, {len(result.rejected)} rejected, {len(result.skipped)} skipped"
        + (" (stopped early)" if result.quit_early else "")
    )


@review_group.command("log")
@click.argument("proposal_id", required=False)
@pass_app
@handle_errors
def review_log(app: AppContext, proposal_id: str | None) -> None:
    """Show review decisions, newest last."""
    store = app.workspace.store
    if proposal_id:
        proposal_id = decisions.resolve(store, proposal_id).id
    records = store.list_reviews(proposal_id)
    if not records:
        click.echo("No review decisions yet.")
        return
    heading(f"{plural(len(records), 'decision')}")
    echo_table(
        [
            (
                r.decided_at.strftime("%Y-%m-%d %H:%M"),
                r.decision.value,
                r.proposal_id,
                r.reviewer,
                r.note,
            )
            for r in records
        ],
        ["when", "decision", "proposal", "reviewer", "note"],
    )
