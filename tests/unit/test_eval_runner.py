import json
from datetime import date
from pathlib import Path

import pytest

from filinglens.core.interfaces import Retrieval
from filinglens.core.schemas import Chunk, ScoredChunk
from filinglens.evals.dataset import GoldEvidence, QARecord
from filinglens.evals.runner import (
    dataset_sha256,
    doc_scope,
    evidence_by_doc,
    markdown_table,
    result_document,
    run_retrieval,
)

W6, C6 = "wmt_10-K_2026", "cost_10-K_2026"


def chunk(chunk_id: str, text: str, doc: str) -> Chunk:
    return Chunk(
        chunk_id=chunk_id,
        text=text,
        company="walmart" if doc.startswith("wmt") else "costco",
        doc_id=doc,
        doc_type="10-K",
        year=2026,
        period_end=date(2026, 1, 31),
        location="Item 7:1",
        section="Item 7",
        paragraph=1,
        source_label=f"{doc}, Item 7, para 1",
    )


CHUNKS = [
    chunk("w1", "Tariffs on imported goods hurt margins.", W6),
    chunk("w2", "Walmart sells groceries.", W6),
    chunk("c1", "Costco paid IEEPA tariffs of about $500.", C6),
    chunk("c2", "Costco sells kirkland products.", C6),
]


class Store:
    def chunks_of(self, filters: dict[str, str | int]) -> list[Chunk]:
        return [c for c in CHUNKS if c.doc_id == filters["doc_id"]]


class Retriever:
    """Returns the chunks of the asked company in a fixed order, recording the calls."""

    def __init__(self, order: dict[str, list[str]]) -> None:
        self.order = order
        self.calls: list[tuple[str, int | None, str, int]] = []

    def retrieve(self, query: str, **kw: object) -> Retrieval:
        company = str(kw["company"])
        self.calls.append((company, kw.get("year"), str(kw["mode"]), int(kw["k"])))  # type: ignore[arg-type]
        ids = self.order[company][: int(kw["k"])]  # type: ignore[call-overload]
        by_id = {c.chunk_id: c for c in CHUNKS}
        return Retrieval([ScoredChunk(chunk=by_id[i], score=1.0) for i in ids], 0.9)


def record(**over: object) -> QARecord:
    base: dict[str, object] = {
        "id": "q101",
        "companies": ["walmart", "costco"],
        "category": "comparison",
        "question": "How do they describe tariffs?",
        "reference_answer": "x",
        "gold_evidence": [
            GoldEvidence(doc_id=W6, section="Item 7", quote="Tariffs on imported goods"),
            GoldEvidence(doc_id=C6, section="Item 7", quote="Costco paid IEEPA tariffs"),
        ],
        "periods": [
            {"company": "walmart", "fiscal_year": 2026, "period_end": "2026-01-31"},
            {"company": "costco", "fiscal_year": 2026, "period_end": "2026-08-30"},
        ],
        "answerable": True,
        "difficulty": "easy",
        "author": "external",
    }
    return QARecord.model_validate({**base, **over})


def test_doc_scope() -> None:
    assert doc_scope("wmt_10-K_2026") == ("walmart", 2026)
    assert doc_scope("aapl_10-K_2025") == ("apple", 2025)


def test_evidence_is_grouped_by_document() -> None:
    groups = evidence_by_doc(record(), Store())  # type: ignore[arg-type]
    assert groups == {W6: [frozenset({"w1"})], C6: [frozenset({"c1"})]}


def test_a_quote_without_a_chunk_is_an_error() -> None:
    bad = record(
        gold_evidence=[GoldEvidence(doc_id=W6, section="Item 7", quote="never written here")]
    )
    with pytest.raises(LookupError, match="q101"):
        evidence_by_doc(bad, Store())  # type: ignore[arg-type]


def test_each_document_is_searched_on_its_own_and_scored_per_group() -> None:
    retriever = Retriever({"walmart": ["w1", "w2"], "costco": ["c2", "c1"]})
    [result] = run_retrieval([record()], retriever, Store(), mode="hybrid", depth=2)  # type: ignore[arg-type]
    assert sorted(retriever.calls) == [
        ("costco", 2026, "hybrid", 2),
        ("walmart", 2026, "hybrid", 2),
    ]
    assert result.groups[W6]["hit@1"] == 1.0
    assert result.groups[C6]["hit@1"] == 0.0
    assert result.scores["hit@1"] == 0.5
    assert result.scores["mrr"] == (1 + 1 / 2) / 2
    assert (result.category, result.author) == ("comparison", "external")


def test_questions_without_evidence_are_skipped() -> None:
    unanswerable = record(
        id="q102", category="unanswerable", answerable=False, gold_evidence=[], periods=[]
    )
    retriever = Retriever({"walmart": [], "costco": []})
    assert run_retrieval([unanswerable], retriever, Store(), mode="vector") == []  # type: ignore[arg-type]
    assert retriever.calls == []


def test_result_document_has_versions_metrics_and_questions(tmp_path: Path) -> None:
    from filinglens.config import Settings

    retriever = Retriever({"walmart": ["w1"], "costco": ["c1"]})
    results = run_retrieval([record()], retriever, Store(), mode="vector", depth=1)  # type: ignore[arg-type]
    data = tmp_path / "qa.jsonl"
    data.write_text("{}\n", encoding="utf-8")
    from filinglens.evals.runner import run_config

    settings = Settings(_env_file=None, sec_user_agent="Test Person test@example.com")  # type: ignore[call-arg]
    document = result_document(
        results, dataset=data, split="dev", config=run_config(settings, "vector", 1), tag="t"
    )
    json.dumps(document)  # serialisable
    assert document["dataset"]["sha256"] == dataset_sha256(data)
    assert document["config"]["embed_revision"] == settings.embed_model_revision
    assert document["config"]["rerank_revision"] == settings.rerank_model_revision
    assert document["metrics"]["overall"]["all"]["n"] == 1
    assert document["metrics"]["category"]["comparison"]["hit@1"] == 1.0
    assert document["questions"][0]["groups"][W6]["mrr"] == 1.0
    assert "| comparison | 1 |" in markdown_table(document)
    low, high = document["metrics"]["intervals"]["overall"]["hit@5"]
    assert 0.0 <= low <= 1.0 <= high + 1e-9  # one question that hit: a wide Wilson interval
    assert "95% intervals" in markdown_table(document)
