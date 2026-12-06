from __future__ import annotations

import json
from pathlib import Path

import pytest
from rdflib import Graph

from evidonto.bench.compare import Score, compare, terms
from evidonto.errors import EvidontoError
from evidonto.export.graphrag import build_schema, export_schema
from evidonto.export.jsonld import build_context, export_context
from evidonto.export.toolcall import export_validator, load_tool_registry
from evidonto.generate import load_build
from evidonto.workspace import Workspace

ROOT = Path(__file__).resolve().parent.parent
REFERENCE = ROOT / "examples" / "airline" / "reference" / "reference-ontology.ttl"


class TestJsonLd:
    def test_context_terms(self, built_project: Workspace) -> None:
        ontology, _ = load_build(built_project)
        context = build_context(ontology, prefix="air", base_iri="https://example.org/airline#")[
            "@context"
        ]
        assert context["air"] == "https://example.org/airline#"
        assert context["Reservation"] == "air:Reservation"
        assert context["belongsTo"] == {"@id": "air:belongsTo", "@type": "@id"}
        assert context["bookingDate"] == {"@id": "air:bookingDate", "@type": "xsd:date"}

    def test_context_expands_data(self, built_project: Workspace) -> None:
        ontology, _ = load_build(built_project)
        path = export_context(built_project, ontology)
        assert path == built_project.output_dir / "context.jsonld"
        context = json.loads(path.read_text(encoding="utf-8"))
        doc = {
            **context,
            "@id": "https://acme.example/r/R42",
            "@type": "Reservation",
            "belongsTo": "https://acme.example/c/C7",
        }
        graph = Graph().parse(data=json.dumps(doc), format="json-ld")
        assert len(graph) == 2


class TestGraphRag:
    def test_schema(self, built_project: Workspace) -> None:
        ontology, _ = load_build(built_project)
        schema = build_schema(ontology)
        entities = {e["name"]: e for e in schema["entity_types"]}
        assert "Reservation" in entities
        assert entities["Customer"]["parent"] == "Person"
        assert set(entities["Reservation Status"]["values"]) == {"Active", "Cancelled", "Flown"}
        relations = {r["name"]: r for r in schema["relationship_types"]}
        assert relations["belongs to"]["source"] == "Reservation"
        assert relations["belongs to"]["target"] == "Customer"
        attributes = {a["name"] for a in schema["attributes"]}
        assert "booking date" in attributes

    def test_export_file(self, built_project: Workspace, tmp_path: Path) -> None:
        ontology, _ = load_build(built_project)
        path = export_schema(built_project, ontology, tmp_path / "schema.json")
        assert json.loads(path.read_text(encoding="utf-8"))["entity_types"]


class TestToolCall:
    def test_registry_with_mapping(self, tmp_path: Path) -> None:
        path = tmp_path / "tools.json"
        path.write_text(
            json.dumps(
                {
                    "tools": [
                        {
                            "type": "function",
                            "function": {
                                "name": "cancel_reservation",
                                "description": "Cancel a reservation.",
                                "parameters": {
                                    "type": "object",
                                    "properties": {"reservation_id": {"type": "string"}},
                                },
                            },
                            "x-evidonto": {
                                "request_class": "Cancellation",
                                "arguments": {"reservation_id": "target reservation"},
                            },
                        },
                        {"type": "function", "function": {"name": "get_user"}},
                    ]
                }
            ),
            encoding="utf-8",
        )
        cancel, get_user = load_tool_registry(path)
        assert cancel.request_class == "Cancellation"
        assert cancel.arguments == {"reservation_id": "target reservation"}
        assert get_user.request_class is None

    def test_tool_without_name(self, tmp_path: Path) -> None:
        path = tmp_path / "tools.json"
        path.write_text(
            '[{"type": "function", "function": {"description": "?"}}]', encoding="utf-8"
        )
        with pytest.raises(EvidontoError, match="without a name"):
            load_tool_registry(path)

    def test_validator_export_is_not_there_yet(
        self, built_project: Workspace, tmp_path: Path
    ) -> None:
        tools = tmp_path / "tools.json"
        tools.write_text("[]", encoding="utf-8")
        with pytest.raises(NotImplementedError, match=r"v0\.5"):
            export_validator(built_project, tools)


class TestBench:
    def test_score_math(self) -> None:
        score = Score(true_positives=8, false_positives=2, false_negatives=8)
        assert score.precision == pytest.approx(0.8)
        assert score.recall == pytest.approx(0.5)
        assert score.f1 == pytest.approx(2 * 0.8 * 0.5 / 1.3)
        assert Score().precision == 0.0

    def test_terms_by_kind(self) -> None:
        reference = Graph().parse(REFERENCE)
        found = terms(reference)
        assert "reservation" in found["classes"]
        assert "belongs to" in found["properties"]
        assert "basic economy" in found["individuals"]

    def test_identical_graphs(self) -> None:
        reference = Graph().parse(REFERENCE)
        result = compare(reference, reference)
        assert result.overall().f1 == 1.0
        assert all(not missing for missing in result.missing.values())

    def test_example_against_reference(self, built_project: Workspace) -> None:
        ontology, _ = load_build(built_project)
        result = compare(ontology, Graph().parse(REFERENCE))
        overall = result.overall()
        assert overall.precision > 0.7
        assert overall.recall > 0.6
        assert "Flight Status" in result.missing["classes"]
        data = result.to_dict()
        assert set(data["scores"]) == {"classes", "properties", "individuals"}
