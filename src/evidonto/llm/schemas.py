"""Structured output schemas for the proposal prompts.

These pydantic models define the JSON the model must return. They are the only place where
model output is validated; inside the package everything is a plain dataclass.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

RuleKindName = Literal[
    "existence",
    "cardinality",
    "value_in",
    "datatype",
    "relational",
    "comparison",
    "business",
]


class _Out(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class CitationOut(_Out):
    chunk_id: str = Field(description="ID of the evidence chunk the quote comes from.")
    quote: str = Field(description="Words copied exactly from the chunk that justify the element.")


class ClassOut(_Out):
    label: str = Field(description="Singular noun phrase in Title Case, e.g. 'Payment Method'.")
    parent: str | None = Field(default=None, description="Label of the parent class, if any.")
    description: str = Field(default="", description="One-sentence definition from the evidence.")
    citations: list[CitationOut] = Field(default_factory=list)


class PropertyOut(_Out):
    label: str = Field(description="Relation or attribute name, lowercase, e.g. 'belongs to'.")
    domain: str = Field(description="Label of the class the property describes.")
    range: str = Field(
        description="Label of the target class, or a datatype: string, integer, decimal, boolean, date, datetime."
    )
    kind: Literal["object", "datatype"] = "object"
    description: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class IndividualOut(_Out):
    label: str = Field(description="Name of a fixed value, e.g. 'Cancelled'.")
    class_label: str = Field(
        description="Label of the class the value belongs to, e.g. 'Reservation Status'."
    )
    description: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class VocabularyOut(_Out):
    classes: list[ClassOut] = Field(default_factory=list)
    properties: list[PropertyOut] = Field(default_factory=list)
    individuals: list[IndividualOut] = Field(default_factory=list)


class RuleOut(_Out):
    label: str = Field(description="Short name for the rule.")
    statement: str = Field(description="The rule as one sentence that can fail in exactly one way.")
    rule_kind: RuleKindName
    target_class: str = Field(description="Label of the class whose instances the rule constrains.")
    path: list[str] = Field(
        default_factory=list,
        description="Property labels from the target to the constrained value, in order.",
    )
    params: dict[str, Any] = Field(
        default_factory=dict,
        description="Kind-specific parameters: min/max for cardinality, values for value_in, datatype for datatype.",
    )
    message: str = Field(default="", description="Explanation returned when the rule is violated.")
    citations: list[CitationOut] = Field(default_factory=list)


class RulesOut(_Out):
    rules: list[RuleOut] = Field(default_factory=list)


class CompetencyQuestionOut(_Out):
    question: str
    elements: list[str] = Field(
        default_factory=list, description="Labels of the classes and properties needed to answer."
    )


class CompetencyQuestionsOut(_Out):
    questions: list[CompetencyQuestionOut] = Field(default_factory=list)


def json_schema_for(model: type[BaseModel]) -> dict[str, Any]:
    return model.model_json_schema()
