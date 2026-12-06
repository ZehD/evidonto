"""JSON-LD ``@context`` derived from the built ontology.

The context lets applications write plain JSON (``{"bookingDate": "2026-05-01"}``) that maps
onto the ontology's IRIs and datatypes, which is how tool calls and database rows are turned
into RDF before validation.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from rdflib import Graph, URIRef

from evidonto.namespaces import OWL, RDF, RDFS, XSD
from evidonto.workspace import Workspace


def _local(iri: URIRef, base: str) -> str | None:
    text = str(iri)
    return text[len(base) :] if text.startswith(base) else None


def build_context(ontology: Graph, *, prefix: str, base_iri: str) -> dict[str, Any]:
    context: dict[str, Any] = {prefix: base_iri, "xsd": str(XSD)}
    for cls in sorted(set(ontology.subjects(RDF.type, OWL.Class))):
        local = _local(cls, base_iri)
        if local:
            context[local] = f"{prefix}:{local}"
    for prop in sorted(set(ontology.subjects(RDF.type, OWL.ObjectProperty))):
        local = _local(prop, base_iri)
        if local:
            context[local] = {"@id": f"{prefix}:{local}", "@type": "@id"}
    for prop in sorted(set(ontology.subjects(RDF.type, OWL.DatatypeProperty))):
        local = _local(prop, base_iri)
        if not local:
            continue
        entry: dict[str, str] = {"@id": f"{prefix}:{local}"}
        datatype = ontology.value(prop, RDFS.range)
        if isinstance(datatype, URIRef) and str(datatype).startswith(str(XSD)):
            entry["@type"] = f"xsd:{str(datatype)[len(str(XSD)) :]}"
        context[local] = entry
    for individual in sorted(set(ontology.subjects(RDF.type, OWL.NamedIndividual))):
        local = _local(individual, base_iri)
        if local and local not in context:
            context[local] = f"{prefix}:{local}"
    return {"@context": context}


def export_context(workspace: Workspace, ontology: Graph, output: Path | None = None) -> Path:
    project = workspace.settings.project
    path = output or workspace.output_dir / "context.jsonld"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = build_context(ontology, prefix=project.prefix, base_iri=project.base_iri)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path
