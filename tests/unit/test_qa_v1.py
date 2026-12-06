"""Schema and shape tests of the frozen qa_v1 dataset (no filings needed)."""

import hashlib
from collections import Counter
from pathlib import Path

import pytest

from filinglens.evals.dataset import TARGET_COUNTS, QARecord, load_dataset

QA_V1 = Path(__file__).resolve().parents[2] / "evals" / "datasets" / "qa_v1.jsonl"
# qa_v1 is frozen: a change to this file fails the test. Fixes and new questions go to qa_v2.
QA_V1_SHA256 = "f3bd068248b781f6f250ccdb609f4c8115c67cd563d4ad37ee5c8f90a13fe98d"


@pytest.fixture(scope="module")
def records() -> list[QARecord]:
    return load_dataset(QA_V1)


def test_qa_v1_is_frozen() -> None:
    content = QA_V1.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(content).hexdigest() == QA_V1_SHA256


def test_100_records_with_unique_ids(records: list[QARecord]) -> None:
    assert len(records) == 100
    assert len({r.id for r in records}) == 100


def test_category_counts_match_the_plan(records: list[QARecord]) -> None:
    counts = Counter(r.category for r in records)
    assert dict(counts) == TARGET_COUNTS
    assert list(TARGET_COUNTS.values()) == [25, 20, 20, 10, 15, 10]


def test_comparisons_have_both_companies_in_periods(records: list[QARecord]) -> None:
    for r in (r for r in records if r.category == "comparison"):
        assert len(r.companies) == 2, r.id
        assert {p.company for p in r.periods} >= set(r.companies), r.id


def test_yoy_records_have_two_fiscal_years(records: list[QARecord]) -> None:
    yoy = [r for r in records if "yoy" in r.tags]
    assert yoy
    for r in yoy:
        for company in r.companies:
            years = {p.fiscal_year for p in r.periods if p.company == company}
            assert len(years) == 2, f"{r.id}: {company} has fiscal years {sorted(years)}"


def test_unanswerable_records_have_no_evidence(records: list[QARecord]) -> None:
    unanswerable = [r for r in records if r.category == "unanswerable"]
    assert len(unanswerable) == 15
    assert all(not r.gold_evidence and not r.answerable for r in unanswerable)
    assert all(r.gold_evidence for r in records if r.answerable)


def test_every_quote_is_a_sentence_of_at_most_120_characters(records: list[QARecord]) -> None:
    quotes = [e.quote for r in records for e in r.gold_evidence]
    assert len(quotes) == 198
    assert max(len(q) for q in quotes) <= 120


def test_every_answer_with_evidence_has_at_most_six_quotes(records: list[QARecord]) -> None:
    assert max(len(r.gold_evidence) for r in records) <= 6


def test_test_split_is_20_records_stratified_by_category(records: list[QARecord]) -> None:
    test = [r for r in records if r.split == "test"]
    assert len(test) == 20
    assert dict(Counter(r.category for r in test)) == {
        "factual": 5,
        "numeric": 4,
        "multi_hop": 4,
        "comparison": 2,
        "unanswerable": 3,
        "adversarial": 2,
    }


def test_authors_are_recorded(records: list[QARecord]) -> None:
    assert dict(Counter(r.author for r in records)) == {"owner": 5, "external": 95}
