"""Thin wrapper around pySHACL that returns plain Python objects.

Validation is closed-world: inference stays off unless the project explicitly asks for it.
With RDFS inference on, a range axiom such as ``targetReservation rdfs:range Reservation``
turns any value into a reservation, and a call that points at a reservation that does not
exist passes validation.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pyshacl
from pyshacl.errors import ReportableRuntimeError
from rdflib import Graph
from rdflib.collection import Collection
from rdflib.term import BNode, Node, URIRef

from evidonto.log import get_logger
from evidonto.namespaces import RDF, SH

log = get_logger(__name__)


@dataclass
class ValidationIssue:
    focus_node: str
    message: str
    severity: str
    path: str | None = None
    value: str | None = None
    source_shape: str | None = None
    constraint: str | None = None


@dataclass
class ValidationOutcome:
    conforms: bool
    issues: list[ValidationIssue] = field(default_factory=list)
    text: str = ""
    report: Graph | None = None

    @property
    def violations(self) -> list[ValidationIssue]:
        return [i for i in self.issues if i.severity == "Violation"]


def validate_graph(
    data: Graph,
    shapes: Graph,
    ontology: Graph | None = None,
    *,
    inference: str = "none",
    meta_shacl: bool = False,
) -> ValidationOutcome:
    conforms, report, text = pyshacl.validate(
        data,
        shacl_graph=shapes,
        ont_graph=ontology,
        inference=inference,
        abort_on_first=False,
        allow_warnings=True,
        meta_shacl=meta_shacl,
    )
    return ValidationOutcome(
        conforms=bool(conforms), issues=parse_report(report), text=text, report=report
    )


def check_shapes(shapes: Graph) -> tuple[bool, str]:
    """Validate the shapes graph itself against the SHACL-SHACL meta-shapes."""
    try:
        pyshacl.validate(Graph(), shacl_graph=shapes, meta_shacl=True, allow_warnings=True)
    except ReportableRuntimeError as exc:
        return False, str(exc)
    return True, ""


def parse_report(report: Graph) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    for result in report.subjects(RDF.type, SH.ValidationResult):
        severity = report.value(result, SH.resultSeverity)
        path = report.value(result, SH.resultPath)
        value = report.value(result, SH.value)
        shape = report.value(result, SH.sourceShape)
        constraint = report.value(result, SH.sourceConstraintComponent)
        messages = [str(m) for m in report.objects(result, SH.resultMessage)]
        issues.append(
            ValidationIssue(
                focus_node=str(report.value(result, SH.focusNode)),
                message="; ".join(messages) or "constraint violated",
                severity=_local(severity) if severity is not None else "Violation",
                path=path_to_text(report, path) if path is not None else None,
                value=str(value) if value is not None else None,
                source_shape=str(shape) if isinstance(shape, URIRef) else None,
                constraint=_local(constraint) if constraint is not None else None,
            )
        )
    issues.sort(key=lambda i: (i.source_shape or "", i.focus_node))
    return issues


def path_to_text(graph: Graph, node: Node) -> str:
    if isinstance(node, BNode):
        items = list(Collection(graph, node)) if graph.value(node, RDF.first) is not None else []
        if items:
            return " / ".join(_local(item) for item in items)
        return "(complex path)"
    return _local(node)


def _local(node: Node) -> str:
    text = str(node)
    for sep in ("#", "/", ":"):
        if sep in text:
            text = text.rsplit(sep, 1)[-1]
    return text
