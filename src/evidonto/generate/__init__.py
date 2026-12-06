"""Generation of the ontology (OWL/RDFS), rules (SHACL) and provenance (PROV-O)."""

from evidonto.generate.builder import BuildResult, build_project, load_build
from evidonto.generate.ontology import TermIndex, build_ontology_graph, build_term_index
from evidonto.generate.shapes import ShapesResult, build_shapes_graph

__all__ = [
    "BuildResult",
    "ShapesResult",
    "TermIndex",
    "build_ontology_graph",
    "build_project",
    "build_shapes_graph",
    "build_term_index",
    "load_build",
]
