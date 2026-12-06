from __future__ import annotations

import pytest

from evidonto import textutil as t


def test_normalize_ws_collapses_runs() -> None:
    assert t.normalize_ws("  a \n\t b  ") == "a b"


def test_strip_accents() -> None:
    assert t.strip_accents("Ação café") == "Acao cafe"


def test_strip_markdown_inline_keeps_text() -> None:
    assert (
        t.strip_markdown_inline("**Customer**: a `person` [link](http://x)")
        == "Customer: a person link"
    )


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("reservations", "reservation"),
        ("classes", "class"),
        ("policies", "policy"),
        ("boxes", "box"),
        ("flights", "flight"),
        ("status", "status"),
        ("statuses", "status"),
        ("bonuses", "bonus"),
        ("bus", "bus"),
        ("baggage", "baggage"),
    ],
)
def test_singularize(word: str, expected: str) -> None:
    assert t.singularize(word) == expected


def test_singularize_phrase_only_touches_the_head_noun() -> None:
    assert t.singularize_phrase("checked bags") == "checked bag"


@pytest.mark.parametrize("label", ["Checked Bag", "  checked-bags ", "CHECKED BAGS", "checked_bag"])
def test_normalize_label_is_stable(label: str) -> None:
    assert t.normalize_label(label) == "checked bag"


def test_title_case() -> None:
    assert t.title_case("cabin class") == "Cabin Class"


@pytest.mark.parametrize(
    ("token", "expected"), [("four", 4), ("4", 4), ("twenty", 20), ("one", 1), ("x", None)]
)
def test_parse_number(token: str, expected: int | None) -> None:
    assert t.parse_number(token) == expected


def test_estimate_tokens_is_proportional_to_words() -> None:
    assert t.estimate_tokens("one two three four five six seven eight nine ten") == 13
    assert t.estimate_tokens("") == 0


def test_split_sentences_handles_abbreviations() -> None:
    text = "No. A basic economy fare cannot be changed. See p. 4 for details. Dr. Smith agreed! Is it ok? Yes."
    assert t.split_sentences(text) == [
        "No.",
        "A basic economy fare cannot be changed.",
        "See p. 4 for details.",
        "Dr. Smith agreed!",
        "Is it ok?",
        "Yes.",
    ]


def test_split_sentences_keeps_eg_inside_the_sentence() -> None:
    assert t.split_sentences("Reservations, e.g. business ones, can be cancelled. Done.") == [
        "Reservations, e.g. business ones, can be cancelled.",
        "Done.",
    ]


def test_iter_sentences_offsets_point_into_the_text() -> None:
    text = "First one. Second one."
    spans = list(t.iter_sentences(text))
    assert [text[a:b] for a, b in spans] == ["First one.", "Second one."]


def test_find_word_matches_whole_words_only() -> None:
    assert t.find_word("the cabin class is", "class") == 10
    assert t.find_word("classes", "class") == -1


def test_truncate() -> None:
    assert t.truncate("abcdefghij", 5) == "abcd…"
    assert t.truncate("abc", 5) == "abc"
