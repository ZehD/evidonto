"""Compare a built ontology with a hand-built reference ontology.

Terms are matched by normalized label (``rdfs:label``, or the local name split into words when
there is no label), separately for classes, properties and individuals. Precision says how
much of what was built is in the reference; recall says how much of the reference was found.

Matching by label is strict: "booking" and "reservation" do not match, and neither does a
property with the right name but the wrong domain. Treat the numbers as a lower bound.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from rdflib import Graph, URIRef

from evidonto.ids import split_local_name
from evidonto.namespaces import OWL, RDF, RDFS
from evidonto.textutil import normalize_label

TERM_TYPES = {
    "classes": (OWL.Class, RDFS.Class),
    "properties": (OWL.ObjectProperty, OWL.DatatypeProperty, RDF.Property),
    "individuals": (OWL.NamedIndividual,),
}


@dataclass
class Score:
    true_positives: int = 0
    false_positives: int = 0
    false_negatives: int = 0

    @property
    def precision(self) -> float:
        found = self.true_positives + self.false_positives
        return self.true_positives / found if found else 0.0

    @property
    def recall(self) -> float:
        expected = self.true_positives + self.false_negatives
        return self.true_positives / expected if expected else 0.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0

    def to_dict(self) -> dict[str, float | int]:
        return {
            **asdict(self),
            "precision": round(self.precision, 3),
            "recall": round(self.recall, 3),
            "f1": round(self.f1, 3),
        }


@dataclass
class Comparison:
    scores: dict[str, Score] = field(default_factory=dict)
    matched: dict[str, list[str]] = field(default_factory=dict)
    missing: dict[str, list[str]] = field(default_factory=dict)
    extra: dict[str, list[str]] = field(default_factory=dict)

    def overall(self) -> Score:
        total = Score()
        for score in self.scores.values():
            total.true_positives += score.true_positives
            total.false_positives += score.false_positives
            total.false_negatives += score.false_negatives
        return total

    def to_dict(self) -> dict:
        return {
            "scores": {kind: score.to_dict() for kind, score in self.scores.items()},
            "overall": self.overall().to_dict(),
            "matched": self.matched,
            "missing": self.missing,
            "extra": self.extra,
        }


def term_label(graph: Graph, term: URIRef) -> str:
    label = graph.value(term, RDFS.label)
    if label is not None:
        return str(label)
    local = str(term).rsplit("#", 1)[-1].rsplit("/", 1)[-1]
    return split_local_name(local)


def terms(graph: Graph) -> dict[str, dict[str, str]]:
    """``{kind: {normalized label: display label}}`` for the terms declared in ``graph``."""
    found: dict[str, dict[str, str]] = {kind: {} for kind in TERM_TYPES}
    for kind, types in TERM_TYPES.items():
        for rdf_type in types:
            for term in graph.subjects(RDF.type, rdf_type):
                if not isinstance(term, URIRef):
                    continue
                if str(term).startswith((str(OWL), str(RDFS), str(RDF))):
                    continue
                label = term_label(graph, term)
                found[kind].setdefault(normalize_label(label), label)
    return found


def compare(built: Graph, reference: Graph) -> Comparison:
    built_terms = terms(built)
    reference_terms = terms(reference)
    result = Comparison()
    for kind in TERM_TYPES:
        got = built_terms[kind]
        expected = reference_terms[kind]
        common = sorted(set(got) & set(expected))
        result.scores[kind] = Score(
            true_positives=len(common),
            false_positives=len(set(got) - set(expected)),
            false_negatives=len(set(expected) - set(got)),
        )
        result.matched[kind] = [expected[key] for key in common]
        result.missing[kind] = sorted(expected[key] for key in set(expected) - set(got))
        result.extra[kind] = sorted(got[key] for key in set(got) - set(expected))
    return result
