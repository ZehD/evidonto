"""Merge duplicate proposals coming from different chunks.

Two proposals are duplicates when they have the same kind and the same normalized label.
The first one wins; later ones contribute their citations and fill fields the first left
empty. Synonyms ("booking" vs "reservation") are not detected: that is a review decision.
"""

from __future__ import annotations

from collections.abc import Iterable

from evidonto.models import (
    ClassProposal,
    IndividualProposal,
    PropertyProposal,
    Proposal,
    RuleProposal,
)
from evidonto.textutil import normalize_label


def merge_key(proposal: Proposal) -> tuple[str, str]:
    return proposal.kind.value, normalize_label(proposal.label)


def merge_proposals(proposals: Iterable[Proposal]) -> list[Proposal]:
    merged: dict[tuple[str, str], Proposal] = {}
    for proposal in proposals:
        key = merge_key(proposal)
        current = merged.get(key)
        if current is None:
            merged[key] = proposal
            continue
        if current is proposal:
            continue
        _merge_into(current, proposal)
    return list(merged.values())


def _merge_into(current: Proposal, other: Proposal) -> None:
    current.add_citations(other.citations)
    if len(other.description) > len(current.description):
        current.description = other.description
    if other.confidence is not None and (
        current.confidence is None or other.confidence > current.confidence
    ):
        current.confidence = other.confidence
    if isinstance(current, ClassProposal) and isinstance(other, ClassProposal):
        current.parent = current.parent or other.parent
    elif isinstance(current, PropertyProposal) and isinstance(other, PropertyProposal):
        current.domain = current.domain or other.domain
        current.range = current.range or other.range
    elif isinstance(current, IndividualProposal) and isinstance(other, IndividualProposal):
        current.class_label = current.class_label or other.class_label
    elif isinstance(current, RuleProposal) and isinstance(other, RuleProposal):
        current.path = current.path or other.path
        for name, value in other.params.items():
            current.params.setdefault(name, value)
