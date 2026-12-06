"""Run the citation guard over the 30 draft questions on real parsed filings.

reference_answer plays the explanation and the gold_evidence quotes play the citations. Every
reject must be explained (a number that is derived, not quoted) or fixed. Local only: it needs
the filings in data/raw.
"""

import json
from pathlib import Path

import pytest

from filinglens.core.guards import number_tokens, verify_text
from filinglens.core.schemas import Chunk
from filinglens.ingestion.chunker import chunk_filing
from filinglens.ingestion.html_parser import parse_10k_html

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"
DATASET = ROOT / "evals" / "datasets" / "qa_draft.jsonl"

pytestmark = [
    pytest.mark.local,
    pytest.mark.skipif(not RAW.is_dir() or not any(RAW.glob("*.html")), reason="data/raw is empty"),
]

# Rejects of the first run over the 30 draft questions (increment 2.10), all explained:
#
# DERIVED: the reference answer states the number differently from the filing, so the guard
# is right to reject it. q008 writes "$5.0 billion" and "$10.0 billion" where the filing table
# says 5,000 and 10,000 (millions): a unit conversion, which the guard never accepts.
KNOWN_DERIVED: dict[str, set[str]] = {"q008": {"5.0", "10.0"}}

# UNQUOTED: the number is in the filing (checked below), but not in the chunk of the gold quote.
# gold_evidence is the minimal evidence for retrieval metrics, while the reference answer may use
# more of the filing. A real answer cites the chunk that holds the number, and then it passes.
KNOWN_UNQUOTED: dict[str, set[str]] = {
    "q003": {"15.0", "2054"},
    "q005": {"100", "3"},
    "q010": {"500"},
    "q018": {"82"},
    "q019": {"2023", "2027", "3.3"},
    "q020": {"0.7"},
    "q022": {"184"},
    "q028": {"5103", "5501"},
    "q029": {"29825", "713163"},
}


def _records() -> list[dict[str, object]]:
    return [json.loads(x) for x in DATASET.read_text(encoding="utf-8").splitlines()]


@pytest.fixture(scope="module")
def chunks() -> dict[str, list[Chunk]]:
    docs = {e["doc_id"] for r in _records() for e in r["gold_evidence"]}  # type: ignore[attr-defined]
    return {
        d: chunk_filing(
            parse_10k_html((RAW / f"{d}.html").read_text(encoding="utf-8")),
            company=d.split("_")[0],
            doc_id=d,
        )
        for d in docs
    }


@pytest.fixture(scope="module")
def parsed_docs() -> dict[str, str]:
    docs = {e["doc_id"] for r in _records() for e in r["gold_evidence"]}  # type: ignore[attr-defined]
    return {d: parse_10k_html((RAW / f"{d}.html").read_text(encoding="utf-8")).text for d in docs}


def _check(record: dict[str, object], chunks: dict[str, list[Chunk]]):  # type: ignore[no-untyped-def]
    from dataclasses import dataclass

    @dataclass(frozen=True)
    class Cite:
        chunk_id: str
        quote: str

    evidence: dict[str, Chunk] = {}
    cites = []
    for e in record["gold_evidence"]:  # type: ignore[attr-defined]
        quote = " ".join(e["quote"].split())
        found = [
            c
            for c in chunks[e["doc_id"]]
            if c.section == e["section"] and quote in " ".join(c.text.split())
        ]
        assert found, f"{record['id']}: no chunk contains the quote"
        evidence[found[0].chunk_id] = found[0]
        cites.append(Cite(found[0].chunk_id, e["quote"]))
        # the answer may combine quotes of several chunks: all gold chunks are evidence
        for c in found[1:]:
            evidence[c.chunk_id] = c
    return verify_text(str(record["reference_answer"]), cites, evidence)


def test_every_gold_quote_passes_check_1_and_2(chunks: dict[str, list[Chunk]]) -> None:
    for record in _records():
        if not record["gold_evidence"]:
            continue
        result = _check(record, chunks)
        assert not result.dropped, f"{record['id']}: {result.dropped}"


def test_every_reject_is_explained(
    chunks: dict[str, list[Chunk]], capsys: pytest.CaptureFixture[str]
) -> None:
    """Every number of a reference answer that the gold chunks do not contain is explained."""
    rejected: dict[str, set[str]] = {}
    for record in _records():
        if record["gold_evidence"]:
            rejected[str(record["id"])] = set(_check(record, chunks).unsupported_numbers)
    with capsys.disabled():
        print("\nREJECTS:", json.dumps({k: sorted(v) for k, v in rejected.items() if v}))
    explained = {
        rid: KNOWN_DERIVED.get(rid, set()) | KNOWN_UNQUOTED.get(rid, set()) for rid in rejected
    }
    assert {r: n - explained[r] for r, n in rejected.items() if n - explained[r]} == {}
    # an explanation that is no longer needed is stale
    for rid, numbers in {**KNOWN_DERIVED, **KNOWN_UNQUOTED}.items():
        assert numbers <= rejected[rid], f"{rid}: {numbers - rejected[rid]} no longer rejected"


def test_unquoted_numbers_really_are_in_the_filing(parsed_docs: dict[str, str]) -> None:
    by_id = {str(r["id"]): r for r in _records()}
    for rid, numbers in KNOWN_UNQUOTED.items():
        docs = {e["doc_id"] for e in by_id[rid]["gold_evidence"]}  # type: ignore[attr-defined]
        present = {n for d in docs for n in number_tokens(parsed_docs[d])}
        assert numbers <= present, f"{rid}: {numbers - present} is in no cited filing"
