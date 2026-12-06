import json
from pathlib import Path

import pytest

from filinglens.evals.dataset import DatasetError, QARecord, category_counts, load_dataset

DRAFT = Path(__file__).resolve().parents[2] / "evals" / "datasets" / "qa_draft.jsonl"
EVIDENCE = {"doc_id": "aapl_10-K_2025", "section": "Item 7", "quote": "Total net sales were up."}


def record(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "id": "q101",
        "companies": ["apple"],
        "category": "factual",
        "tags": [],
        "question": "What happened to net sales?",
        "reference_answer": "They were up.",
        "gold_evidence": [EVIDENCE],
        "periods": [],
        "answerable": True,
        "difficulty": "easy",
    }
    return {**base, **overrides}


def write(tmp_path: Path, *records: dict[str, object]) -> Path:
    path = tmp_path / "qa.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    return path


def test_the_draft_dataset_is_valid() -> None:
    records = load_dataset(DRAFT)
    assert len(records) == 30
    assert sum(len(r.gold_evidence) for r in records) == 81
    assert {r.author for r in records} == {"owner", "external"}


def test_author_defaults_to_owner() -> None:
    assert QARecord.model_validate(record()).author == "owner"


def test_valid_records_load_in_order(tmp_path: Path) -> None:
    loaded = load_dataset(write(tmp_path, record(id="q101"), record(id="q102")))
    assert [r.id for r in loaded] == ["q101", "q102"]


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"id": "x1"}, "id"),
        ({"category": "trivia"}, "category"),
        ({"difficulty": "impossible"}, "difficulty"),
        ({"author": "someone"}, "author"),
        ({"extra_field": 1}, "extra_field"),
        ({"gold_evidence": []}, "needs gold_evidence"),
        ({"answerable": False, "category": "unanswerable"}, "empty gold_evidence"),
        ({"answerable": True, "category": "unanswerable"}, "requires answerable = false"),
        ({"gold_evidence": [{**EVIDENCE, "quote": "x" * 121}]}, "quote"),
        ({"gold_evidence": [{**EVIDENCE, "quote": "short"}]}, "quote"),
        ({"gold_evidence": [{**EVIDENCE, "doc": "x"}]}, "gold_evidence"),
        ({"category": "comparison", "companies": ["apple", "costco"]}, "comparison needs"),
    ],
)
def test_invalid_records_are_rejected_with_the_line(
    tmp_path: Path, overrides: dict[str, object], message: str
) -> None:
    path = write(tmp_path, record(id="q100"), record(**overrides))
    with pytest.raises(DatasetError, match=r"line 2") as caught:
        load_dataset(path)
    assert message in str(caught.value)


def test_a_comparison_needs_a_period_for_every_company(tmp_path: Path) -> None:
    ok = record(
        category="comparison",
        companies=["apple", "costco"],
        periods=[
            {"company": "apple", "fiscal_year": 2025, "period_end": "2025-09-27"},
            {"company": "costco", "fiscal_year": 2025, "period_end": "2025-08-31"},
        ],
    )
    assert load_dataset(write(tmp_path, ok))[0].category == "comparison"


def test_unanswerable_without_evidence_is_valid(tmp_path: Path) -> None:
    ok = record(category="unanswerable", answerable=False, gold_evidence=[])
    assert load_dataset(write(tmp_path, ok))[0].answerable is False


def test_duplicate_ids_and_bad_json_are_reported(tmp_path: Path) -> None:
    with pytest.raises(DatasetError, match="duplicated ids"):
        load_dataset(write(tmp_path, record(), record()))
    bad = tmp_path / "bad.jsonl"
    bad.write_text("{not json\n", encoding="utf-8")
    with pytest.raises(DatasetError, match="line 1"):
        load_dataset(bad)


def test_category_counts_against_the_targets() -> None:
    counts = category_counts(load_dataset(DRAFT))
    assert counts["factual"] == (8, 25)
    assert counts["unanswerable"] == (4, 15)
    assert sum(target for _, target in counts.values()) == 100
