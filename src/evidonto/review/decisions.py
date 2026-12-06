"""Review decisions: accept, reject, edit or reset proposals.

Every decision is stored in the ``reviews`` table with the reviewer's name and, for edits,
the proposal before and after the change.
"""

from __future__ import annotations

import dataclasses
import getpass
import os
from collections.abc import Iterable
from typing import Any

from evidonto.errors import EvidontoError, NotFoundError
from evidonto.models import (
    Decision,
    PropertyType,
    Proposal,
    ProposalKind,
    ProposalStatus,
    ReviewRecord,
    RuleKind,
    Severity,
)
from evidonto.store import Store

#: Fields a reviewer may change with ``evidonto review edit``.
EDITABLE_FIELDS: dict[ProposalKind, set[str]] = {
    ProposalKind.CLASS: {"label", "description", "parent"},
    ProposalKind.PROPERTY: {
        "label",
        "description",
        "domain",
        "range",
        "property_type",
        "functional",
    },
    ProposalKind.INDIVIDUAL: {"label", "description", "class_label"},
    ProposalKind.RULE: {
        "label",
        "description",
        "statement",
        "rule_kind",
        "target",
        "path",
        "params",
        "message",
        "severity",
    },
}

_ENUMS = {"property_type": PropertyType, "rule_kind": RuleKind, "severity": Severity}


def reviewer_name() -> str:
    """Name recorded with each decision: ``EVIDONTO_REVIEWER`` or the OS user."""
    return os.environ.get("EVIDONTO_REVIEWER") or getpass.getuser()


def resolve(store: Store, identifier: str) -> Proposal:
    """Find a proposal by full ID or by an unambiguous ID prefix."""
    try:
        return store.get_proposal(identifier)
    except NotFoundError:
        matches = store.find_proposals(identifier)
        if len(matches) == 1:
            return matches[0]
        if not matches:
            raise
        raise EvidontoError(
            f"{identifier!r} matches {len(matches)} proposals; use a longer ID"
        ) from None


def snapshot(proposal: Proposal) -> dict[str, Any]:
    return {
        "label": proposal.label,
        "description": proposal.description,
        "status": proposal.status.value,
        **proposal.payload(),
    }


def _decide(
    store: Store,
    identifiers: Iterable[str],
    status: ProposalStatus,
    decision: Decision,
    *,
    reviewer: str | None,
    note: str,
) -> list[Proposal]:
    reviewer = reviewer or reviewer_name()
    changed = []
    for identifier in identifiers:
        proposal = resolve(store, identifier)
        before = snapshot(proposal)
        store.set_status(proposal.id, status)
        proposal.status = status
        store.add_review(
            ReviewRecord(
                proposal_id=proposal.id,
                decision=decision,
                reviewer=reviewer,
                note=note,
                before=before,
                after=snapshot(proposal),
            )
        )
        changed.append(proposal)
    return changed


def accept(
    store: Store, identifiers: Iterable[str], *, reviewer: str | None = None, note: str = ""
) -> list[Proposal]:
    return _decide(
        store, identifiers, ProposalStatus.ACCEPTED, Decision.ACCEPT, reviewer=reviewer, note=note
    )


def reject(
    store: Store, identifiers: Iterable[str], *, reviewer: str | None = None, note: str = ""
) -> list[Proposal]:
    return _decide(
        store, identifiers, ProposalStatus.REJECTED, Decision.REJECT, reviewer=reviewer, note=note
    )


def reset(
    store: Store, identifiers: Iterable[str], *, reviewer: str | None = None, note: str = ""
) -> list[Proposal]:
    return _decide(
        store, identifiers, ProposalStatus.PENDING, Decision.RESET, reviewer=reviewer, note=note
    )


def accept_all(
    store: Store,
    *,
    kind: ProposalKind | None = None,
    min_confidence: float | None = None,
    reviewer: str | None = None,
    note: str = "",
) -> list[Proposal]:
    """Accept every pending proposal (optionally of one kind or above a confidence)."""
    pending = store.list_proposals(kind=kind, status=ProposalStatus.PENDING)
    if min_confidence is not None:
        pending = [p for p in pending if (p.confidence or 0.0) >= min_confidence]
    return accept(store, [p.id for p in pending], reviewer=reviewer, note=note or "bulk accept")


def edit(
    store: Store,
    identifier: str,
    changes: dict[str, Any],
    *,
    reviewer: str | None = None,
    note: str = "",
    accept_after: bool = True,
) -> Proposal:
    """Change fields of a proposal and record the edit; the proposal is accepted by default."""
    proposal = resolve(store, identifier)
    allowed = EDITABLE_FIELDS[proposal.kind]
    unknown = set(changes) - allowed
    if unknown:
        raise EvidontoError(
            f"cannot edit {', '.join(sorted(unknown))} on a {proposal.kind} proposal "
            f"(editable: {', '.join(sorted(allowed))})"
        )
    before = snapshot(proposal)
    values = {name: _coerce(name, value) for name, value in changes.items()}
    updated = dataclasses.replace(proposal, **values)
    if accept_after:
        updated.status = ProposalStatus.ACCEPTED
    store.update_proposal(updated)
    store.add_review(
        ReviewRecord(
            proposal_id=updated.id,
            decision=Decision.EDIT,
            reviewer=reviewer or reviewer_name(),
            note=note,
            before=before,
            after=snapshot(updated),
        )
    )
    return updated


def _coerce(name: str, value: Any) -> Any:
    enum = _ENUMS.get(name)
    if enum is not None and isinstance(value, str):
        return enum(value)
    if name == "functional" and isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes"}
    if name == "path" and isinstance(value, str):
        return [part.strip() for part in value.split("/") if part.strip()]
    if name == "parent" and isinstance(value, str) and not value.strip():
        return None
    return value


def parse_assignments(items: Iterable[str]) -> dict[str, Any]:
    """Parse ``field=value`` pairs from the command line.

    ``params.max=4`` sets one key of the ``params`` dictionary; values that look like
    integers become integers and comma-separated ``values`` become lists.
    """
    changes: dict[str, Any] = {}
    for item in items:
        if "=" not in item:
            raise EvidontoError(f"expected field=value, got {item!r}")
        name, value = item.split("=", 1)
        name = name.strip()
        if name.startswith("params."):
            key = name.split(".", 1)[1]
            params = changes.setdefault("params", {})
            params[key] = _param_value(key, value.strip())
        else:
            changes[name] = value.strip()
    return changes


def _param_value(key: str, value: str) -> Any:
    if key == "values":
        return [v.strip() for v in value.split(",") if v.strip()]
    if value.lstrip("-").isdigit():
        return int(value)
    return value
