"""RDF namespaces used across the package."""

from __future__ import annotations

from rdflib import Graph, Namespace, URIRef
from rdflib.namespace import DCTERMS, OWL, PROV, RDF, RDFS, SH, XSD

#: evidonto's own annotation vocabulary (proposal IDs, quotes, locations).
EVO = Namespace("https://w3id.org/evidonto/vocab#")

#: Evidence (sources and chunks) are identified by URNs, so they never collide with domain IRIs.
EVIDENCE = Namespace("urn:evidonto:evidence:")
RUN = Namespace("urn:evidonto:run:")
AGENT = Namespace("urn:evidonto:agent:")
TEST = Namespace("urn:evidonto:test:")

#: Datatype names accepted in proposals, mapped to XSD.
DATATYPES: dict[str, URIRef] = {
    "string": XSD.string,
    "text": XSD.string,
    "str": XSD.string,
    "integer": XSD.integer,
    "int": XSD.integer,
    "count": XSD.nonNegativeInteger,
    "number": XSD.decimal,
    "decimal": XSD.decimal,
    "money": XSD.decimal,
    "amount": XSD.decimal,
    "float": XSD.double,
    "double": XSD.double,
    "boolean": XSD.boolean,
    "bool": XSD.boolean,
    "date": XSD.date,
    "datetime": XSD.dateTime,
    "date-time": XSD.dateTime,
    "time": XSD.time,
    "duration": XSD.duration,
    "uri": XSD.anyURI,
    "url": XSD.anyURI,
}

__all__ = [
    "AGENT",
    "DATATYPES",
    "DCTERMS",
    "EVIDENCE",
    "EVO",
    "OWL",
    "PROV",
    "RDF",
    "RDFS",
    "RUN",
    "SH",
    "TEST",
    "XSD",
    "bind_common",
    "datatype_for",
    "shapes_namespace",
]


def datatype_for(name: str | None) -> URIRef:
    """XSD datatype for a proposal range such as ``"date"``; unknown names map to ``xsd:string``."""
    if not name:
        return XSD.string
    key = name.strip().lower()
    if key.startswith("xsd:"):
        return XSD[key[4:]]
    return DATATYPES.get(key, XSD.string)


def shapes_namespace(base_iri: str) -> Namespace:
    """Namespace for the SHACL shapes of a project, derived from its base IRI."""
    stem = base_iri.rstrip("#/")
    return Namespace(f"{stem}/shapes#")


def bind_common(graph: Graph, prefix: str, base_iri: str) -> Graph:
    """Bind the usual prefixes plus the project prefix on ``graph``."""
    graph.bind(prefix, Namespace(base_iri))
    graph.bind("owl", OWL)
    graph.bind("rdf", RDF)
    graph.bind("rdfs", RDFS)
    graph.bind("xsd", XSD)
    graph.bind("sh", SH)
    graph.bind("prov", PROV)
    graph.bind("dcterms", DCTERMS)
    graph.bind("evo", EVO)
    return graph
