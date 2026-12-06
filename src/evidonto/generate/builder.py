"""``evidonto build``: write the ontology, shapes and provenance files."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from rdflib import Graph, URIRef

from evidonto.errors import BuildNotFoundError
from evidonto.generate.ontology import TermIndex, build_ontology_graph, build_term_index
from evidonto.generate.provenance import build_provenance_graph
from evidonto.generate.shapes import ShapesResult, build_shapes_graph
from evidonto.generate.writer import read_turtle, write_turtle
from evidonto.log import get_logger
from evidonto.models import (
    ClassProposal,
    IndividualProposal,
    PropertyProposal,
    Proposal,
    ProposalStatus,
    RuleProposal,
    utcnow,
)
from evidonto.workspace import Workspace

log = get_logger(__name__)


@dataclass
class Selection:
    """The proposals that go into a build, split by kind."""

    classes: list[ClassProposal] = field(default_factory=list)
    properties: list[PropertyProposal] = field(default_factory=list)
    individuals: list[IndividualProposal] = field(default_factory=list)
    rules: list[RuleProposal] = field(default_factory=list)

    def vocabulary(self) -> list[Proposal]:
        return [*self.classes, *self.properties, *self.individuals]

    def all(self) -> list[Proposal]:
        return [*self.vocabulary(), *self.rules]


@dataclass
class BuildResult:
    run_id: str
    output_dir: Path
    ontology_path: Path
    shapes_path: Path
    provenance_path: Path
    counts: dict[str, int]
    skipped_rules: dict[str, str]
    warnings: list[str]
    ontology: Graph
    shapes: Graph
    index: TermIndex


def select(workspace: Workspace, *, include_pending: bool | None = None) -> Selection:
    if include_pending is None:
        include_pending = workspace.settings.build.include_pending
    statuses = [ProposalStatus.ACCEPTED]
    if include_pending:
        statuses.append(ProposalStatus.PENDING)
    selection = Selection()
    for proposal in workspace.store.list_proposals(status=statuses):
        if isinstance(proposal, ClassProposal):
            selection.classes.append(proposal)
        elif isinstance(proposal, PropertyProposal):
            selection.properties.append(proposal)
        elif isinstance(proposal, IndividualProposal):
            selection.individuals.append(proposal)
        elif isinstance(proposal, RuleProposal):
            selection.rules.append(proposal)
    return selection


def index_for(workspace: Workspace, selection: Selection) -> TermIndex:
    return build_term_index(
        workspace.settings.project.base_iri,
        selection.classes,
        selection.properties,
        selection.individuals,
    )


def build_project(workspace: Workspace, *, include_pending: bool | None = None) -> BuildResult:
    settings = workspace.settings
    store = workspace.store
    selection = select(workspace, include_pending=include_pending)
    if not selection.all():
        log.warning("nothing to build: no accepted proposals (see `evidonto review`)")

    run = store.start_run("build", params={"include_pending": bool(include_pending)})
    generated_at = utcnow()
    index = index_for(workspace, selection)
    ontology = build_ontology_graph(
        settings.project,
        index,
        selection.classes,
        selection.properties,
        selection.individuals,
        created=generated_at,
    )
    shapes: ShapesResult = build_shapes_graph(settings.project, index, selection.rules)

    elements: list[tuple[Proposal, URIRef]] = [
        (p, index.element_for(p)) for p in selection.vocabulary()
    ]
    for rule in selection.rules:
        shape = shapes.shape_for(rule.id)
        if shape is not None:
            elements.append((rule, shape))
    chunk_ids = {c.chunk_id for p, _ in elements for c in p.citations}
    chunks = store.get_chunks(chunk_ids)
    provenance = build_provenance_graph(
        settings.project,
        elements=elements,
        chunks=chunks,
        sources={s.id: s for s in store.list_sources()},
        runs={r.id: r for r in store.list_runs("propose")},
        build_run=run,
        generated_at=generated_at,
    )

    out = workspace.output_dir
    cfg = settings.build
    name = settings.project.name
    ontology_path = write_turtle(
        ontology,
        out / cfg.ontology_file,
        kind="ontology (OWL/RDFS)",
        project=name,
        generated_at=generated_at,
    )
    shapes_path = write_turtle(
        shapes.graph,
        out / cfg.shapes_file,
        kind="rules (SHACL)",
        project=name,
        generated_at=generated_at,
    )
    provenance_path = write_turtle(
        provenance,
        out / cfg.provenance_file,
        kind="provenance (PROV-O)",
        project=name,
        generated_at=generated_at,
    )

    warnings = _warnings(selection, index)
    counts = {
        "classes": len(selection.classes),
        "properties": len(selection.properties),
        "individuals": len(selection.individuals),
        "rules": len(selection.rules),
        "shapes": len(shapes.compiled),
        "rules_skipped": len(shapes.skipped),
        "ontology_triples": len(ontology),
        "shapes_triples": len(shapes.graph),
        "provenance_triples": len(provenance),
    }
    store.finish_run(
        run.id, {"counts": counts, "skipped_rules": shapes.skipped, "warnings": warnings}
    )
    return BuildResult(
        run_id=run.id,
        output_dir=out,
        ontology_path=ontology_path,
        shapes_path=shapes_path,
        provenance_path=provenance_path,
        counts=counts,
        skipped_rules=shapes.skipped,
        warnings=warnings,
        ontology=ontology,
        shapes=shapes.graph,
        index=index,
    )


def _warnings(selection: Selection, index: TermIndex) -> list[str]:
    warnings = []
    for proposal in selection.all():
        if not proposal.citations:
            warnings.append(f"{proposal.id} has no evidence")
    for prop in selection.properties:
        if prop.domain is None or prop.range is None:
            warnings.append(f"{prop.id} has no domain or range")
    return warnings


def load_build(workspace: Workspace) -> tuple[Graph, Graph]:
    """Read the ontology and shapes graphs of the last build."""
    cfg = workspace.settings.build
    ontology_path = workspace.output_dir / cfg.ontology_file
    shapes_path = workspace.output_dir / cfg.shapes_file
    if not ontology_path.exists() or not shapes_path.exists():
        raise BuildNotFoundError(
            f"no build found in {workspace.output_dir}; run `evidonto build` first"
        )
    return read_turtle(ontology_path), read_turtle(shapes_path)
