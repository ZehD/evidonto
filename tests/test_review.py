from __future__ import annotations

import pytest

from evidonto.errors import EvidontoError, NotFoundError
from evidonto.models import (
    ClassProposal,
    Decision,
    ProposalKind,
    ProposalStatus,
    RuleKind,
    RuleProposal,
)
from evidonto.review import decisions
from evidonto.review.session import run_session
from evidonto.store import Store


@pytest.fixture
def store() -> Store:
    s = Store.memory()
    s.add_proposals(
        [
            ClassProposal(id="cls-reservation-aaa111", label="Reservation", confidence=0.9),
            ClassProposal(id="cls-request-bbb222", label="Request", confidence=0.4),
            RuleProposal(
                id="rule-reservation-with-at-most-5-ccc333",
                label="Reservation with at most 5 passengers",
                rule_kind=RuleKind.CARDINALITY,
                target="Reservation",
                path=["has passenger"],
                params={"max": 5},
                confidence=0.8,
            ),
        ]
    )
    yield s  # type: ignore[misc]
    s.close()


def test_resolve_by_prefix(store: Store) -> None:
    assert decisions.resolve(store, "cls-reservation").id == "cls-reservation-aaa111"
    assert (
        decisions.resolve(store, "rule-reservation-with-at-most-5-ccc333").kind is ProposalKind.RULE
    )


def test_ambiguous_prefix(store: Store) -> None:
    with pytest.raises(EvidontoError, match="matches 2 proposals"):
        decisions.resolve(store, "cls-re")


def test_unknown_id(store: Store) -> None:
    with pytest.raises(NotFoundError):
        decisions.resolve(store, "cls-nothing")


def test_accept_reject_reset(store: Store) -> None:
    decisions.accept(store, ["cls-reservation"], note="clear")
    decisions.reject(store, ["cls-request"], note="too generic")
    assert store.get_proposal("cls-reservation-aaa111").status is ProposalStatus.ACCEPTED
    assert store.get_proposal("cls-request-bbb222").status is ProposalStatus.REJECTED
    decisions.reset(store, ["cls-request"])
    assert store.get_proposal("cls-request-bbb222").status is ProposalStatus.PENDING
    history = store.list_reviews()
    assert [r.decision for r in history] == [Decision.ACCEPT, Decision.REJECT, Decision.RESET]
    assert history[0].reviewer == "tester"
    assert history[1].note == "too generic"


def test_accept_all_with_threshold(store: Store) -> None:
    accepted = decisions.accept_all(store, min_confidence=0.8)
    assert sorted(p.id for p in accepted) == [
        "cls-reservation-aaa111",
        "rule-reservation-with-at-most-5-ccc333",
    ]
    assert store.get_proposal("cls-request-bbb222").status is ProposalStatus.PENDING


def test_accept_all_of_one_kind(store: Store) -> None:
    accepted = decisions.accept_all(store, kind=ProposalKind.RULE)
    assert [p.kind for p in accepted] == [ProposalKind.RULE]


def test_parse_assignments() -> None:
    changes = decisions.parse_assignments(
        [
            "label=Booking",
            "params.max=6",
            "params.values=Active, Flown",
            "path=target reservation/status",
        ]
    )
    assert changes["label"] == "Booking"
    assert changes["params"] == {"max": 6, "values": ["Active", "Flown"]}
    assert changes["path"] == "target reservation/status"


def test_edit_splits_paths(store: Store) -> None:
    changes = decisions.parse_assignments(["path=has passenger / has checked bag"])
    updated = decisions.edit(store, "rule-reservation-with", changes)
    assert isinstance(updated, RuleProposal)
    assert updated.path == ["has passenger", "has checked bag"]


def test_parse_assignments_rejects_garbage() -> None:
    with pytest.raises(EvidontoError):
        decisions.parse_assignments(["no-equals-sign"])


def test_edit_records_before_and_after(store: Store) -> None:
    changes = decisions.parse_assignments(["params.max=6"])
    updated = decisions.edit(store, "rule-reservation-with", changes, note="policy changed")
    assert isinstance(updated, RuleProposal)
    assert updated.params == {"max": 6}
    assert updated.status is ProposalStatus.ACCEPTED
    (record,) = store.list_reviews(updated.id)
    assert record.decision is Decision.EDIT
    assert record.before["params"] == {"max": 5}
    assert record.after["params"] == {"max": 6}


def test_edit_coerces_enums(store: Store) -> None:
    updated = decisions.edit(
        store, "rule-reservation-with", {"rule_kind": "existence"}, accept_after=False
    )
    assert isinstance(updated, RuleProposal)
    assert updated.rule_kind is RuleKind.EXISTENCE
    assert updated.status is ProposalStatus.PENDING


def test_edit_rejects_unknown_fields(store: Store) -> None:
    with pytest.raises(EvidontoError, match="cannot edit"):
        decisions.edit(store, "cls-reservation", {"params": {}})


def test_interactive_session(store: Store) -> None:
    answers = iter(["a", "r", "wrong level", "s"])
    output: list[str] = []
    result = run_session(store, prompt=lambda text, default: next(answers), echo=output.append)
    assert result.accepted == ["cls-request-bbb222"]
    assert result.rejected == ["cls-reservation-aaa111"]
    assert result.skipped == ["rule-reservation-with-at-most-5-ccc333"]
    assert not result.quit_early
    assert store.list_reviews("cls-reservation-aaa111")[0].note == "wrong level"
    assert any("Reservation" in line for line in output)


def test_interactive_session_quit(store: Store) -> None:
    answers = iter(["q"])
    result = run_session(
        store,
        kind=ProposalKind.CLASS,
        prompt=lambda text, default: next(answers),
        echo=lambda s: None,
    )
    assert result.quit_early
    assert result.accepted == []
