"""Competency questions (Grüninger and Fox, 1995): what the ontology must be able to answer.

Questions are generated from the accepted vocabulary with templates, or asked of a model.
Each question names the elements it needs, which is what :mod:`evidonto.cq.sparql` turns into
an executable check.
"""

from __future__ import annotations

from evidonto.ids import cq_id
from evidonto.llm.base import LLMProvider
from evidonto.llm.prompts import cq_messages
from evidonto.llm.schemas import CompetencyQuestionsOut, json_schema_for
from evidonto.llm.structured import parse_model
from evidonto.models import (
    ClassProposal,
    CompetencyQuestion,
    IndividualProposal,
    PropertyProposal,
    PropertyType,
)
from evidonto.propose.backends import ProposalContext


def _article(word: str) -> str:
    return "an" if word[:1].lower() in "aeiou" else "a"


def generate_from_vocabulary(
    classes: list[ClassProposal],
    properties: list[PropertyProposal],
    individuals: list[IndividualProposal],
) -> list[CompetencyQuestion]:
    """Template questions: one per relation, attribute and enumerated class."""
    questions: list[CompetencyQuestion] = []
    for prop in properties:
        if not prop.domain or not prop.range:
            continue
        domain = prop.domain
        if prop.property_type == PropertyType.OBJECT:
            text = f"Which {prop.range} is related to {_article(domain)} {domain} through '{prop.label}'?"
            elements = [domain, prop.label, prop.range]
        else:
            text = f"What is the {prop.label} of {_article(domain)} {domain}?"
            elements = [domain, prop.label]
        questions.append(CompetencyQuestion(id=cq_id(text), question=text, elements=elements))

    by_class: dict[str, list[str]] = {}
    for individual in individuals:
        by_class.setdefault(individual.class_label, []).append(individual.label)
    for class_label, values in sorted(by_class.items()):
        text = f"What are the possible values of {class_label}?"
        questions.append(
            CompetencyQuestion(
                id=cq_id(text), question=text, elements=[class_label, *sorted(values)]
            )
        )

    for cls in classes:
        if cls.parent:
            text = f"Is every {cls.label} also {_article(cls.parent)} {cls.parent}?"
            questions.append(
                CompetencyQuestion(id=cq_id(text), question=text, elements=[cls.label, cls.parent])
            )
    return questions


def generate_with_llm(
    provider: LLMProvider, context: ProposalContext, *, limit: int = 15
) -> list[CompetencyQuestion]:
    messages = cq_messages(project=context.project, known=context.known_text(), limit=limit)
    completion = provider.complete(
        messages, json_schema=json_schema_for(CompetencyQuestionsOut), schema_name="questions"
    )
    out = parse_model(completion.text, CompetencyQuestionsOut)
    return [
        CompetencyQuestion(
            id=cq_id(item.question),
            question=item.question.strip(),
            elements=item.elements,
            origin="llm",
        )
        for item in out.questions[:limit]
    ]
