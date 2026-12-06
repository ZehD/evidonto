"""Schema export for GraphRAG-style knowledge graph builders.

Writes the entity types (classes) and relationship types (object properties, with their
domain and range) of the ontology as JSON, the shape most graph builders accept as an
extraction schema. Prompt templates and builder-specific settings are not generated yet.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from rdflib import Graph, URIRef

from evidonto.namespaces import OWL, RDF, RDFS
from evidonto.workspace import Workspace


def _label(graph: Graph, node: URIRef) -> str:
    label = graph.value(node, RDFS.label)
    if label is not None:
        return str(label)
    return str(node).rsplit("#", 1)[-1].rsplit("/", 1)[-1]


def build_schema(ontology: Graph) -> dict[str, Any]:
    entities = []
    for cls in sorted(set(ontology.subjects(RDF.type, OWL.Class))):
        if not isinstance(cls, URIRef):
            continue
        parent = ontology.value(cls, RDFS.subClassOf)
        entities.append(
            {
                "name": _label(ontology, cls),
                "iri": str(cls),
                "description": str(ontology.value(cls, RDFS.comment) or ""),
                "parent": _label(ontology, parent) if isinstance(parent, URIRef) else None,
                "values": sorted(
                    _label(ontology, ind)
                    for ind in ontology.subjects(RDF.type, cls)
                    if (ind, RDF.type, OWL.NamedIndividual) in ontology
                ),
            }
        )
    relationships = []
    for prop in sorted(set(ontology.subjects(RDF.type, OWL.ObjectProperty))):
        domain = ontology.value(prop, RDFS.domain)
        range_ = ontology.value(prop, RDFS.range)
        relationships.append(
            {
                "name": _label(ontology, prop),
                "iri": str(prop),
                "source": _label(ontology, domain) if isinstance(domain, URIRef) else None,
                "target": _label(ontology, range_) if isinstance(range_, URIRef) else None,
            }
        )
    attributes = []
    for prop in sorted(set(ontology.subjects(RDF.type, OWL.DatatypeProperty))):
        domain = ontology.value(prop, RDFS.domain)
        range_ = ontology.value(prop, RDFS.range)
        attributes.append(
            {
                "name": _label(ontology, prop),
                "iri": str(prop),
                "entity": _label(ontology, domain) if isinstance(domain, URIRef) else None,
                "datatype": str(range_).rsplit("#", 1)[-1] if range_ is not None else "string",
            }
        )
    return {"entity_types": entities, "relationship_types": relationships, "attributes": attributes}


def export_schema(workspace: Workspace, ontology: Graph, output: Path | None = None) -> Path:
    path = output or workspace.output_dir / "graphrag-schema.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(build_schema(ontology), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return path
