"""PROV-O provenance: where every ontology element and shape comes from.

The provenance graph links each element (class, property, individual, node shape) to the
evidence chunks it cites (``prov:wasDerivedFrom``), each chunk to its source file, and each
element to the proposal run that produced it (``prov:wasGeneratedBy``). The quote itself is
kept in an ``evo:Citation`` node so the traceability matrix can be rebuilt from this file.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from rdflib import BNode, Graph, Literal, URIRef

from evidonto.config import ProjectSettings
from evidonto.models import Chunk, Proposal, Run, Source
from evidonto.namespaces import (
    AGENT,
    DCTERMS,
    EVIDENCE,
    EVO,
    PROV,
    RDF,
    RDFS,
    RUN,
    XSD,
    bind_common,
)


def chunk_iri(chunk_id: str) -> URIRef:
    return EVIDENCE[chunk_id]


def source_iri(source_id: str) -> URIRef:
    return EVIDENCE[source_id]


def build_provenance_graph(
    project: ProjectSettings,
    *,
    elements: Iterable[tuple[Proposal, URIRef]],
    chunks: dict[str, Chunk],
    sources: dict[str, Source],
    runs: dict[str, Run],
    build_run: Run,
    generated_at: datetime,
) -> Graph:
    graph = bind_common(Graph(), project.prefix, project.base_iri)
    graph.bind("evidence", EVIDENCE)
    graph.bind("run", RUN)

    build = RUN[build_run.id]
    graph.add((build, RDF.type, PROV.Activity))
    graph.add((build, RDFS.label, Literal("evidonto build")))
    graph.add((build, PROV.endedAtTime, Literal(generated_at.isoformat(), datatype=XSD.dateTime)))

    used_sources: set[str] = set()
    used_runs: set[str] = set()
    for proposal, element in elements:
        graph.add((element, PROV.wasGeneratedBy, build))
        if proposal.run_id:
            graph.add((element, PROV.wasGeneratedBy, RUN[proposal.run_id]))
            used_runs.add(proposal.run_id)
        graph.add((element, EVO.proposal, Literal(proposal.id)))
        for citation in proposal.citations:
            chunk = chunks.get(citation.chunk_id)
            evidence = chunk_iri(citation.chunk_id)
            graph.add((element, PROV.wasDerivedFrom, evidence))
            node = BNode()
            graph.add((element, EVO.citation, node))
            graph.add((node, RDF.type, EVO.Citation))
            graph.add((node, EVO.chunk, evidence))
            graph.add((node, EVO.quote, Literal(citation.quote)))
            if chunk is None:
                continue
            graph.add((evidence, RDF.type, PROV.Entity))
            graph.add((evidence, RDF.type, EVO.EvidenceChunk))
            graph.add((evidence, EVO.location, Literal(chunk.span.describe())))
            graph.add((evidence, PROV.wasDerivedFrom, source_iri(chunk.source_id)))
            if chunk.span.line_start is not None:
                graph.add((evidence, EVO.lineStart, Literal(chunk.span.line_start)))
            if chunk.span.line_end is not None:
                graph.add((evidence, EVO.lineEnd, Literal(chunk.span.line_end)))
            if chunk.span.page is not None:
                graph.add((evidence, EVO.page, Literal(chunk.span.page)))
            if chunk.span.time_start is not None:
                graph.add(
                    (evidence, EVO.timeStart, Literal(chunk.span.time_start, datatype=XSD.decimal))
                )
            used_sources.add(chunk.source_id)

    for source_id in sorted(used_sources):
        source = sources.get(source_id)
        if source is None:
            continue
        iri = source_iri(source_id)
        graph.add((iri, RDF.type, PROV.Entity))
        graph.add((iri, RDF.type, EVO.Source))
        graph.add((iri, EVO.path, Literal(source.path)))
        graph.add((iri, EVO.sha256, Literal(source.sha256)))
        graph.add((iri, EVO.sourceKind, Literal(source.kind.value)))
        if source.title:
            graph.add((iri, DCTERMS.title, Literal(source.title)))
        if source.url:
            graph.add((iri, PROV.atLocation, URIRef(source.url)))

    for run_id in sorted(used_runs):
        run = runs.get(run_id)
        activity = RUN[run_id]
        graph.add((activity, RDF.type, PROV.Activity))
        if run is None:
            continue
        graph.add(
            (
                activity,
                PROV.startedAtTime,
                Literal(run.started_at.isoformat(), datatype=XSD.dateTime),
            )
        )
        if run.finished_at:
            graph.add(
                (
                    activity,
                    PROV.endedAtTime,
                    Literal(run.finished_at.isoformat(), datatype=XSD.dateTime),
                )
            )
        agent = AGENT[f"{run.backend or 'unknown'}/{run.model or 'none'}"]
        graph.add((activity, PROV.wasAssociatedWith, agent))
        graph.add((agent, RDF.type, PROV.SoftwareAgent))
        graph.add((agent, RDFS.label, Literal(f"{run.backend} {run.model or ''}".strip())))

    # Review decisions (who accepted each element, and when) are kept in the workspace
    # database for now and are not exported to PROV-O yet.
    return graph
