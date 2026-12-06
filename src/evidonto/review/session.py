"""Interactive review in the terminal.

The session walks through pending proposals one at a time, shows the evidence each one cites
and asks for a decision. Editing from the session is not available yet; use
``evidonto review edit`` for that.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import click

from evidonto.models import Chunk, Proposal, ProposalKind, ProposalStatus
from evidonto.review import decisions
from evidonto.store import Store
from evidonto.textutil import truncate

KIND_ORDER = [ProposalKind.CLASS, ProposalKind.PROPERTY, ProposalKind.INDIVIDUAL, ProposalKind.RULE]

PromptFn = Callable[[str, str], str]


@dataclass
class SessionResult:
    accepted: list[str] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    quit_early: bool = False


def describe(proposal: Proposal, chunks: dict[str, Chunk], *, width: int = 100) -> str:
    lines = [
        click.style(f"{proposal.kind.value.upper()}  {proposal.label}", bold=True),
        f"  id: {proposal.id}",
        f"  {proposal.summary()}",
    ]
    if proposal.description:
        lines.append(f"  description: {truncate(proposal.description, width)}")
    if proposal.confidence is not None:
        lines.append(f"  confidence: {proposal.confidence:.2f}")
    for name, value in proposal.payload().items():
        if value in (None, "", [], {}):
            continue
        lines.append(f"  {name}: {value}")
    if not proposal.citations:
        lines.append(click.style("  no evidence cited", fg="yellow"))
    for citation in proposal.citations:
        chunk = chunks.get(citation.chunk_id)
        where = chunk.span.describe() if chunk else "chunk not found"
        lines.append(f"  ▸ {citation.chunk_id} ({where})")
        lines.append(f"    “{truncate(citation.quote, width)}”")
    return "\n".join(lines)


def run_session(
    store: Store,
    *,
    kind: ProposalKind | None = None,
    reviewer: str | None = None,
    prompt: PromptFn | None = None,
    echo: Callable[[str], None] = click.echo,
) -> SessionResult:
    prompt = prompt or (
        lambda text, default: click.prompt(text, default=default, show_default=False)
    )
    pending = store.list_proposals(kind=kind, status=ProposalStatus.PENDING)
    pending.sort(key=lambda p: (KIND_ORDER.index(p.kind), p.label.lower()))
    chunks = store.get_chunks(c.chunk_id for p in pending for c in p.citations)
    result = SessionResult()
    for index, proposal in enumerate(pending, start=1):
        echo("")
        echo(f"[{index}/{len(pending)}]")
        echo(describe(proposal, chunks))
        while True:
            answer = prompt("[a]ccept, [r]eject, [s]kip, [e]dit, [q]uit", "s").strip().lower()[:1]
            if answer in {"a", "r", "s", "q"}:
                break
            if answer == "e":
                echo(
                    "Editing is not available in the interactive session yet; "
                    f"use `evidonto review edit {proposal.id} field=value`."
                )
                continue
            echo("Please answer a, r, s, e or q.")
        if answer == "q":
            result.quit_early = True
            break
        if answer == "a":
            decisions.accept(store, [proposal.id], reviewer=reviewer)
            result.accepted.append(proposal.id)
        elif answer == "r":
            note = prompt("Reason (optional)", "").strip()
            decisions.reject(store, [proposal.id], reviewer=reviewer, note=note)
            result.rejected.append(proposal.id)
        else:
            result.skipped.append(proposal.id)
    return result
