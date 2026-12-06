"""Turn competency questions into SPARQL checks over the built ontology.

A question passes when the ontology contains the elements it needs, connected the way the
question implies: for ``[Reservation, belongs to, Customer]`` the property must exist with
that domain and range. Instance-level questions ("Which reservations can still be
cancelled?") need example data and are not checked yet.
"""

from __future__ import annotations

from dataclasses import dataclass

from rdflib import Graph, URIRef

from evidonto.generate.builder import index_for, load_build, select
from evidonto.generate.ontology import TermIndex
from evidonto.models import CompetencyQuestion
from evidonto.textutil import normalize_label
from evidonto.workspace import Workspace

PREFIXES = """\
PREFIX owl: <http://www.w3.org/2002/07/owl#>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
"""


@dataclass
class CQResult:
    question: CompetencyQuestion
    passed: bool
    sparql: str
    missing: list[str]
    error: str | None = None


def _resolve(label: str, index: TermIndex) -> tuple[str, URIRef] | None:
    key = normalize_label(label)
    if key in index.classes:
        return "class", index.classes[key]
    if key in index.properties:
        return "property", index.properties[key]
    if key in index.individuals:
        return "individual", index.individuals[key]
    return None


def compile_cq(cq: CompetencyQuestion, index: TermIndex) -> tuple[str, list[str]]:
    """Return the ASK query for ``cq`` and the labels that do not resolve to any term."""
    patterns: list[str] = []
    missing: list[str] = []
    resolved: list[tuple[str, str, URIRef]] = []
    for label in cq.elements:
        found = _resolve(label, index)
        if found is None:
            missing.append(label)
            continue
        kind, iri = found
        resolved.append((label, kind, iri))
        if kind == "class":
            patterns.append(f"<{iri}> a owl:Class .")
        elif kind == "property":
            patterns.append(f"<{iri}> a ?type{len(patterns)} .")
        else:
            patterns.append(f"<{iri}> a owl:NamedIndividual .")

    # class -> property -> class: the property must connect them
    for i in range(len(resolved) - 2):
        (_, k1, a), (_, k2, p), (_, k3, b) = resolved[i : i + 3]
        if (k1, k2, k3) == ("class", "property", "class"):
            patterns.append(f"<{p}> rdfs:domain <{a}> ; rdfs:range <{b}> .")
    # class -> datatype property: the property must describe the class
    for i in range(len(resolved) - 1):
        (_, k1, a), (_, k2, p) = resolved[i : i + 2]
        if (k1, k2) == ("class", "property") and (
            i + 2 >= len(resolved) or resolved[i + 2][1] != "class"
        ):
            patterns.append(f"<{p}> rdfs:domain <{a}> .")

    for label in missing:
        # keeps the query well-formed and guarantees it fails
        escaped = label.replace('"', '\\"')
        patterns.append(f'?missing rdfs:label "{escaped}" ; a owl:Nothing .')
    body = "\n  ".join(patterns) if patterns else "FILTER(false)"
    return f"{PREFIXES}ASK {{\n  {body}\n}}", missing


def run_cqs(
    workspace: Workspace, questions: list[CompetencyQuestion] | None = None, *, record: bool = True
) -> list[CQResult]:
    ontology, _ = load_build(workspace)
    index = index_for(workspace, select(workspace))
    questions = questions if questions is not None else workspace.store.list_cqs()
    results: list[CQResult] = []
    for cq in questions:
        query = cq.sparql
        missing: list[str] = []
        if not query:
            query, missing = compile_cq(cq, index)
        try:
            passed = bool(ontology.query(query).askAnswer)
            error = None
        except Exception as exc:  # malformed hand-written SPARQL
            passed, error = False, str(exc)
        results.append(
            CQResult(question=cq, passed=passed, sparql=query, missing=missing, error=error)
        )
        if record:
            workspace.store.record_cq_result(cq.id, passed, None if cq.sparql else query)
    return results


def ask(graph: Graph, query: str) -> bool:
    return bool(graph.query(query).askAnswer)
