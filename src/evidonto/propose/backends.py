"""Common types for proposal backends."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from evidonto.llm.prompts import format_known
from evidonto.models import (
    Chunk,
    ClassProposal,
    IndividualProposal,
    PropertyProposal,
    Proposal,
    RuleProposal,
    Source,
)
from evidonto.textutil import normalize_label


@dataclass
class VocabularyDraft:
    classes: list[ClassProposal] = field(default_factory=list)
    properties: list[PropertyProposal] = field(default_factory=list)
    individuals: list[IndividualProposal] = field(default_factory=list)

    def all(self) -> list[Proposal]:
        return [*self.classes, *self.properties, *self.individuals]

    def __len__(self) -> int:
        return len(self.classes) + len(self.properties) + len(self.individuals)


@dataclass
class ProposalContext:
    """Vocabulary known so far, shared with the backend so labels stay consistent.

    Lookups use normalized labels, so "Payment methods" finds "Payment Method".
    """

    project: str = "untitled"
    language: str = "en"
    classes: dict[str, ClassProposal] = field(default_factory=dict)
    properties: dict[str, PropertyProposal] = field(default_factory=dict)
    individuals: dict[str, IndividualProposal] = field(default_factory=dict)

    @classmethod
    def from_proposals(
        cls, proposals: Iterable[Proposal], *, project: str = "untitled", language: str = "en"
    ) -> ProposalContext:
        context = cls(project=project, language=language)
        context.add(proposals)
        return context

    def add(self, proposals: Iterable[Proposal] | VocabularyDraft) -> None:
        items = proposals.all() if isinstance(proposals, VocabularyDraft) else proposals
        for proposal in items:
            key = normalize_label(proposal.label)
            if isinstance(proposal, ClassProposal):
                self.classes.setdefault(key, proposal)
            elif isinstance(proposal, PropertyProposal):
                self.properties.setdefault(key, proposal)
            elif isinstance(proposal, IndividualProposal):
                self.individuals.setdefault(key, proposal)

    # -- lookups

    def find_class(self, label: str) -> ClassProposal | None:
        return self.classes.get(normalize_label(label))

    def find_individual(self, label: str) -> IndividualProposal | None:
        return self.individuals.get(normalize_label(label))

    def find_property(self, label: str) -> PropertyProposal | None:
        return self.properties.get(normalize_label(label))

    def class_labels(self) -> list[str]:
        return [c.label for c in self.classes.values()]

    def individuals_of(self, class_label: str) -> list[IndividualProposal]:
        key = normalize_label(class_label)
        return [i for i in self.individuals.values() if normalize_label(i.class_label) == key]

    def is_state_class(self, class_label: str) -> bool:
        """A class whose instances are listed as individuals (statuses, tiers, categories)."""
        return bool(self.individuals_of(class_label))

    def properties_from(self, class_label: str) -> list[PropertyProposal]:
        keys = {normalize_label(class_label)}
        cls = self.find_class(class_label)
        while cls is not None and cls.parent and normalize_label(cls.parent) not in keys:
            keys.add(normalize_label(cls.parent))
            cls = self.find_class(cls.parent)
        return [
            p for p in self.properties.values() if p.domain and normalize_label(p.domain) in keys
        ]

    # -- prompt context

    def known_text(self) -> str:
        properties = [f"{p.label} ({p.domain} -> {p.range})" for p in self.properties.values()]
        individuals = [f"{i.label} ({i.class_label})" for i in self.individuals.values()]
        return format_known(self.class_labels(), properties, individuals)


@runtime_checkable
class ProposalBackend(Protocol):
    """Produces vocabulary and rule proposals from one chunk of evidence."""

    name: str

    @property
    def model(self) -> str | None: ...

    def propose_vocabulary(
        self, chunk: Chunk, source: Source, context: ProposalContext
    ) -> VocabularyDraft: ...

    def propose_rules(
        self, chunk: Chunk, source: Source, context: ProposalContext
    ) -> list[RuleProposal]: ...
