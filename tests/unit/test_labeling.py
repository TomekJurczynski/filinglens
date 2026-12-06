import json
from datetime import date
from pathlib import Path

import pytest

from filinglens.core.interfaces import Retrieval
from filinglens.core.schemas import Chunk, ScoredChunk
from filinglens.evals.dataset import GoldEvidence, QARecord
from filinglens.evals.gold import gold_chunk_ids, resolve_record, unresolved
from filinglens.evals.labeling import (
    candidates,
    evidence_for,
    label_session,
    quote_options,
    save_evidence,
)

TEXT = (
    "The Company faces supply chain risks. Single source suppliers are located in Asia, "
    "which exposes it to tariffs and trade restrictions imposed by governments.\n"
    "Operating income | $ | 29,825 | $ | 29,348 |"
)


def chunk(chunk_id: str, text: str = TEXT, *, section: str = "Item 1A", doc: str = "d1") -> Chunk:
    return Chunk(
        chunk_id=chunk_id,
        text=text,
        company="apple",
        doc_id=doc,
        doc_type="10-K",
        year=2025,
        period_end=date(2025, 9, 27),
        location=f"{section}:1",
        section=section,
        paragraph=1,
        source_label=f"{doc}, {section}, para 1",
    )


def test_quote_options_are_literal_and_short() -> None:
    options = quote_options(TEXT)
    assert "The Company faces supply chain risks." in options
    assert "Operating income | $ | 29,825 | $ | 29,348 |" in options
    long_sentence = next(o for o in options if o.startswith("Single source"))
    assert len(long_sentence) <= 120
    assert all(o in TEXT for o in options)


def test_evidence_for_checks_length_and_membership() -> None:
    c = chunk("a")
    assert evidence_for(c, "The Company faces supply chain risks.").doc_id == "d1"
    with pytest.raises(ValueError, match="not in the chunk"):
        evidence_for(c, "A sentence that is not there at all.")
    with pytest.raises(ValueError, match="characters"):
        evidence_for(c, "short")
    with pytest.raises(ValueError, match="characters"):
        evidence_for(c, TEXT)


def test_gold_chunk_ids_returns_all_chunks_containing_the_quote() -> None:
    quote = GoldEvidence(doc_id="d1", section="Item 1A", quote="supply chain risks.")
    chunks = [
        chunk("a"),
        chunk("b", "More. The Company faces supply chain risks. Then more text."),
        chunk("c", "unrelated text about something else entirely"),
        chunk("d", TEXT, section="Item 7"),
        chunk("e", TEXT, doc="d2"),
    ]
    # the same document only; section is a hint, so the Item 7 chunk counts too
    assert gold_chunk_ids(quote, chunks) == ["a", "b", "d"]


def test_whitespace_is_normalised_when_matching() -> None:
    quote = GoldEvidence(doc_id="d1", section="Item 1A", quote="supply chain risks. Single")
    assert gold_chunk_ids(quote, [chunk("a", "supply chain\n risks.  Single source")]) == ["a"]


def record(evidence: GoldEvidence) -> QARecord:
    return QARecord(
        id="q101",
        companies=["apple"],
        category="factual",
        question="What are the risks?",
        reference_answer="x",
        gold_evidence=[evidence],
        answerable=True,
        difficulty="easy",
    )


def test_a_quote_no_chunk_contains_is_an_error_not_a_skip() -> None:
    missing = GoldEvidence(doc_id="d1", section="Item 1A", quote="a quote nobody ever wrote")
    with pytest.raises(LookupError, match="q101"):
        resolve_record(record(missing), [chunk("a")])
    assert unresolved([record(missing)], {"d1": [chunk("a")]})[0].startswith(
        "q101: quote not found"
    )
    assert unresolved([record(missing)], {})[0] == "q101: unknown document d1"


class StubRetriever:
    def retrieve(self, query: str, **kwargs: object) -> Retrieval:
        company = str(kwargs["company"])
        return Retrieval(
            [
                ScoredChunk(chunk=chunk(f"{company}-{i}"), score=1.0)
                for i in range(int(kwargs["k"]))
            ],
            0.9,
        )


def test_candidates_share_k_between_companies() -> None:
    found = candidates(StubRetriever(), "q?", ["apple", "costco"], k=6)  # type: ignore[arg-type]
    assert [c.chunk_id for c in found] == [
        "apple-0", "apple-1", "apple-2", "costco-0", "costco-1", "costco-2",
    ]  # fmt: skip


def scripted(*answers: str) -> tuple[list[str], list[str], object]:
    queue = list(answers)
    said: list[str] = []
    return queue, said, lambda _prompt: queue.pop(0)


def test_label_session_collects_quotes_and_reports_gold_chunks() -> None:
    pool = [chunk("a"), chunk("b", "Other text that mentions something different entirely here.")]
    queue, said, ask = scripted("1", "1", "1", "Operating income | $ | 29,825 | $ | 29,348 |", "")
    result = label_session(pool, pool, ask, said.append)  # type: ignore[arg-type]
    assert [e.quote for e in result] == [
        "The Company faces supply chain risks.",
        "Operating income | $ | 29,825 | $ | 29,348 |",
    ]
    assert any("gold chunks: a" in line for line in said)
    assert queue == []


def test_label_session_rejects_bad_input_and_goes_on() -> None:
    pool = [chunk("a")]
    _queue, said, ask = scripted("9", "x", "1", "not in the chunk anywhere at all", "1", "", "")
    result = label_session(pool, pool, ask, said.append)  # type: ignore[arg-type]
    assert result == []
    assert "Not a candidate number." in said
    assert any(line.startswith("Rejected:") for line in said)


def test_save_evidence_updates_only_the_chosen_record(tmp_path: Path) -> None:
    path = tmp_path / "qa.jsonl"
    rows = [
        {"id": "q101", "gold_evidence": [], "x": "ü"},
        {"id": "q102", "gold_evidence": [], "x": 1},
    ]
    path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8"
    )
    new = GoldEvidence(
        doc_id="d1", section="Item 1A", quote="The Company faces supply chain risks."
    )
    save_evidence(path, "q101", [new])
    lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    assert lines[0]["gold_evidence"][0]["quote"] == new.quote
    assert lines[0]["x"] == "ü"
    assert lines[1] == rows[1]
    with pytest.raises(KeyError):
        save_evidence(path, "q999", [new])
