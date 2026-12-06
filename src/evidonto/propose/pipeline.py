"""Run a backend over the stored evidence and record the proposals.

The run has two passes. The vocabulary pass visits every chunk and accumulates classes,
properties and individuals; the rules pass then visits every chunk again with the complete
vocabulary as context, so rules can refer to terms defined in other documents.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Literal

from evidonto.config import Settings
from evidonto.errors import StructuredOutputError
from evidonto.llm import create_provider
from evidonto.llm.base import Usage
from evidonto.log import get_logger
from evidonto.models import Chunk, Proposal, ProposalStatus
from evidonto.propose.backends import ProposalBackend, ProposalContext
from evidonto.propose.heuristic import HeuristicBackend
from evidonto.propose.llm_backend import LLMBackend
from evidonto.propose.merge import merge_proposals
from evidonto.workspace import Workspace

log = get_logger(__name__)

Pass = Literal["all", "vocabulary", "rules"]
ProgressCallback = Callable[[str, int, int, Chunk], None]


@dataclass
class ProposeOptions:
    only: Pass = "all"
    source_ids: list[str] = field(default_factory=list)
    limit: int | None = None
    dry_run: bool = False


@dataclass
class ProposeReport:
    run_id: str | None
    backend: str
    model: str | None
    chunks: int
    new: Counter[str] = field(default_factory=Counter)
    existing: int = 0
    errors: list[str] = field(default_factory=list)
    usage: Usage | None = None
    proposals: list[Proposal] = field(default_factory=list)

    @property
    def total_new(self) -> int:
        return sum(self.new.values())


def build_backend(settings: Settings, *, root=None) -> ProposalBackend:
    if settings.llm.provider.strip().lower() == "heuristic":
        return HeuristicBackend()
    provider = create_provider(settings.llm, root=root)
    return LLMBackend(
        provider, temperature=settings.llm.temperature, max_tokens=settings.llm.max_output_tokens
    )


def run_propose(
    workspace: Workspace,
    options: ProposeOptions | None = None,
    *,
    backend: ProposalBackend | None = None,
    progress: ProgressCallback | None = None,
) -> ProposeReport:
    options = options or ProposeOptions()
    store = workspace.store
    backend = backend or build_backend(workspace.settings, root=workspace.root)

    chunks = store.list_chunks()
    if options.source_ids:
        wanted = set(options.source_ids)
        chunks = [c for c in chunks if c.source_id in wanted]
    if options.limit is not None:
        chunks = chunks[: options.limit]
    sources = {s.id: s for s in store.list_sources()}

    existing = store.list_proposals(status=[ProposalStatus.PENDING, ProposalStatus.ACCEPTED])
    context = ProposalContext.from_proposals(
        existing,
        project=workspace.settings.project.name,
        language=workspace.settings.project.language,
    )
    report = ProposeReport(
        run_id=None, backend=backend.name, model=backend.model, chunks=len(chunks)
    )
    if not chunks:
        log.warning("no evidence to propose from; run `evidonto ingest` first")
        return report

    run = None
    if not options.dry_run:
        run = store.start_run(
            "propose", backend=backend.name, model=backend.model, params=asdict(options)
        )
        report.run_id = run.id

    collected: list[Proposal] = []
    if options.only in ("all", "vocabulary"):
        for index, chunk in enumerate(chunks):
            if progress:
                progress("vocabulary", index, len(chunks), chunk)
            try:
                draft = backend.propose_vocabulary(chunk, sources[chunk.source_id], context)
            except StructuredOutputError as exc:
                report.errors.append(f"{chunk.id}: {exc}")
                log.warning("vocabulary for %s skipped: %s", chunk.id, exc)
                continue
            context.add(draft)
            collected.extend(draft.all())

    if options.only in ("all", "rules"):
        for index, chunk in enumerate(chunks):
            if progress:
                progress("rules", index, len(chunks), chunk)
            try:
                rules = backend.propose_rules(chunk, sources[chunk.source_id], context)
            except StructuredOutputError as exc:
                report.errors.append(f"{chunk.id}: {exc}")
                log.warning("rules for %s skipped: %s", chunk.id, exc)
                continue
            collected.extend(rules)

    merged = merge_proposals(collected)
    known_ids = {p.id for p in existing}
    for proposal in merged:
        if proposal.id in known_ids:
            report.existing += 1
        else:
            report.new[proposal.kind.value] += 1
            if run is not None:
                proposal.run_id = run.id
    report.proposals = merged
    report.usage = getattr(backend, "usage", None)

    if run is not None:
        store.add_proposals(merged)
        stats = {
            "chunks": len(chunks),
            "new": dict(report.new),
            "existing": report.existing,
            "errors": len(report.errors),
        }
        if report.usage is not None:
            stats["usage"] = report.usage.to_dict()
        store.finish_run(run.id, stats)
    return report
