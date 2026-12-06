from __future__ import annotations

import re
from datetime import UTC, datetime

from evidonto import ids


def test_slugify_transliterates_and_trims() -> None:
    assert ids.slugify("Hello, World! Ação") == "hello-world-acao"
    assert len(ids.slugify("word " * 50)) <= 40


def test_short_hash_is_deterministic() -> None:
    assert ids.short_hash("a", "b") == ids.short_hash("a", "b")
    assert ids.short_hash("a", "b") != ids.short_hash("ab")
    assert len(ids.short_hash("x", length=6)) == 6


def test_source_id_depends_on_the_path() -> None:
    sid = ids.source_id("sources/Policy File.md")
    assert re.fullmatch(r"src-policy-file-[0-9a-f]{6}", sid)
    assert sid != ids.source_id("other/Policy File.md")


def test_chunk_id_is_ordinal_based() -> None:
    assert ids.chunk_id("src-x", 3) == "src-x.c003"


def test_proposal_id_prefix_and_stability() -> None:
    assert ids.proposal_id("class", "Checked Bag").startswith("cls-checked-bag-")
    assert ids.proposal_id("property", "belongs to").startswith("prop-belongs-to-")
    assert ids.proposal_id("individual", "Gold").startswith("ind-gold-")
    assert ids.proposal_id("rule", "X").startswith("rule-x-")
    # same normalized label, same id
    assert ids.proposal_id("class", "Checked Bags") == ids.proposal_id("class", "checked bag")


def test_run_id_carries_kind_and_time() -> None:
    when = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    rid = ids.run_id("build", when)
    assert rid.startswith("build-20260102T030405-")


def test_cq_id() -> None:
    assert ids.cq_id("What is the weight of a Checked Bag?").startswith("cq-what-is-the-weight")


def test_local_names() -> None:
    assert ids.pascal_case("checked bag") == "CheckedBag"
    assert ids.camel_case("target reservation") == "targetReservation"
    assert ids.class_local_name("cabin class") == "CabinClass"
    assert ids.property_local_name("has checked bag") == "hasCheckedBag"
    assert ids.individual_local_name("basic economy") == "BasicEconomy"


def test_split_local_name_round_trips() -> None:
    assert ids.split_local_name("hasCheckedBag") == "has checked bag"
    assert ids.split_local_name(ids.class_local_name("payment method")) == "payment method"
