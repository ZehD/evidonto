"""Prompt templates for vocabulary, rule and competency-question proposals.

The prompts follow the method in the README: nouns become classes, relations become
properties, states become individuals, and every rule is atomic (it fails in exactly one way).
Every element must cite the chunk it comes from with a verbatim quote.
"""

from __future__ import annotations

from collections.abc import Iterable

from evidonto.llm.base import ChatMessage

SYSTEM_PROMPT = """\
You are an ontology engineer. You read evidence from an organization (policies, manuals,
interview transcripts, web pages) and propose a domain ontology in OWL/RDFS and atomic
business rules that can be checked with SHACL.

Ground rules:
- Use only what the evidence states. Do not add general world knowledge.
- Every element you propose must cite the chunk it comes from, with a quote copied word for
  word from that chunk. Elements without a quote will be discarded.
- Prefer a small, precise vocabulary. Reuse labels from the known vocabulary when they mean
  the same thing instead of inventing synonyms.
- Answer with JSON only, following the schema you are given.
"""

VOCABULARY_INSTRUCTIONS = """\
Propose vocabulary for the domain "{project}" from the evidence chunk below.

- Classes: kinds of things (nouns). Singular, Title Case ("Payment Method"). Give a parent
  when the text says one kind is a type of another ("a travel certificate is a payment method").
- Properties: relations between classes ("belongs to": Reservation -> Customer) or attributes
  with a datatype ("booking date": Reservation -> date). Lowercase labels.
- Individuals: fixed named values such as states, tiers or categories ("Cancelled" is a
  "Reservation Status"). Use them when the text lists the allowed values of something.

Known vocabulary (reuse these labels when they apply):
{known}

Evidence chunk {chunk_id} (from {source}, {location}):
\"\"\"
{text}
\"\"\"
"""

RULES_INSTRUCTIONS = """\
Extract atomic business rules for the domain "{project}" from the evidence chunk below.

An atomic rule fails in exactly one way. Split sentences that state several conditions.
Classify each rule with one rule_kind:
- existence: an element must have a value ("a reservation must have a payment method").
  params: {{}}
- cardinality: number of values ("at most five passengers"). params: {{"min": int, "max": int}}
- value_in: allowed states or values ("can only be cancelled when its status is active").
  params: {{"values": [individual labels]}}
- datatype: the value must have a datatype. params: {{"datatype": "date"}}
- relational: two values must match or differ ("must belong to the customer who books").
- comparison: compares a value with a constant or another value ("within 24 hours").
  params: {{"operator": "<=", "value": number, "unit": "hours"}}
- business: any other rule.

target_class is the class whose instances are checked. When the rule is about an action
(cancel, modify, refund), use a class for the request, such as "Cancellation", linked to the
affected entity by a property like "target reservation". path lists property labels from the
target class to the constrained value.

Known vocabulary:
{known}

Evidence chunk {chunk_id} (from {source}, {location}):
\"\"\"
{text}
\"\"\"
"""

CQ_INSTRUCTIONS = """\
Write competency questions for the domain "{project}": questions the ontology must be able to
answer for the people and the AI agents that will use it. Each question lists the labels of
the classes and properties needed to answer it. Prefer questions about rules and states
("Which reservations can still be cancelled?") over trivia.

Vocabulary:
{known}

Write at most {limit} questions.
"""


def format_known(
    classes: Iterable[str] = (),
    properties: Iterable[str] = (),
    individuals: Iterable[str] = (),
    limit: int = 80,
) -> str:
    lines: list[str] = []
    classes = sorted(set(classes))
    if classes:
        lines.append("Classes: " + ", ".join(classes[:limit]))
    properties = sorted(set(properties))
    if properties:
        lines.append("Properties: " + "; ".join(properties[:limit]))
    individuals = sorted(set(individuals))
    if individuals:
        lines.append("Individuals: " + ", ".join(individuals[:limit]))
    return "\n".join(lines) if lines else "(none yet)"


def vocabulary_messages(
    *, project: str, chunk_id: str, source: str, location: str, text: str, known: str
) -> list[ChatMessage]:
    return [
        ChatMessage.system(SYSTEM_PROMPT),
        ChatMessage.user(
            VOCABULARY_INSTRUCTIONS.format(
                project=project,
                chunk_id=chunk_id,
                source=source,
                location=location,
                text=text,
                known=known,
            )
        ),
    ]


def rules_messages(
    *, project: str, chunk_id: str, source: str, location: str, text: str, known: str
) -> list[ChatMessage]:
    return [
        ChatMessage.system(SYSTEM_PROMPT),
        ChatMessage.user(
            RULES_INSTRUCTIONS.format(
                project=project,
                chunk_id=chunk_id,
                source=source,
                location=location,
                text=text,
                known=known,
            )
        ),
    ]


def cq_messages(*, project: str, known: str, limit: int = 15) -> list[ChatMessage]:
    return [
        ChatMessage.system(SYSTEM_PROMPT),
        ChatMessage.user(CQ_INSTRUCTIONS.format(project=project, known=known, limit=limit)),
    ]
