"""Check every gold_evidence quote of the qa_v1 dataset against the parser output.

Local only: it needs the filings in data/raw, which are not in the repository, so the whole
module is skipped in CI and on any machine without them.
"""

import json
import re
from pathlib import Path

import pytest

from filinglens.ingestion.chunker import chunk_filing
from filinglens.ingestion.html_parser import ParsedFiling, parse_10k_html

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"
DATASET = ROOT / "evals" / "datasets" / "qa_v1.jsonl"

pytestmark = [
    pytest.mark.local,
    pytest.mark.skipif(not RAW.is_dir() or not any(RAW.glob("*.html")), reason="data/raw is empty"),
]

MAX_QUOTE_CHARS = 120


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _evidence() -> list[tuple[str, str, str, str]]:
    rows = []
    for line in DATASET.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        for e in record["gold_evidence"]:
            rows.append((record["id"], e["doc_id"], e["section"], e["quote"]))
    return rows


@pytest.fixture(scope="module")
def parsed() -> dict[str, ParsedFiling]:
    docs = {doc_id for _, doc_id, _, _ in _evidence()}
    return {d: parse_10k_html((RAW / f"{d}.html").read_text(encoding="utf-8")) for d in docs}


def test_dataset_has_198_evidence_entries() -> None:
    assert len(_evidence()) == 198


@pytest.mark.parametrize(
    ("question", "doc_id", "section", "quote"),
    _evidence() if DATASET.exists() else [],
    ids=lambda v: v if isinstance(v, str) and len(v) < 12 else "",
)
def test_quote_is_in_the_declared_section(
    parsed: dict[str, ParsedFiling], question: str, doc_id: str, section: str, quote: str
) -> None:
    assert len(quote) <= MAX_QUOTE_CHARS
    found = parsed[doc_id].section(section)
    assert found is not None, f"{doc_id} has no {section}"
    assert _normalize(quote) in _normalize(found.text), f"{question}: quote not in {section}"


@pytest.mark.parametrize("config", [(600, 120), (900, 120), (1200, 120)])
def test_every_quote_is_whole_inside_at_least_one_chunk(
    parsed: dict[str, ParsedFiling], config: tuple[int, int]
) -> None:
    """The reason for the 120 character overlap: no quote may be cut by a chunk boundary.

    gold_chunk_ids are all chunks that contain the quote (a retrieval hit is any of them).
    """
    size, overlap = config
    chunked = {
        doc_id: chunk_filing(f, company="c", doc_id=doc_id, size=size, overlap=overlap)
        for doc_id, f in parsed.items()
    }
    for question, doc_id, _section, quote in _evidence():
        containing = [
            c.chunk_id
            for c in chunked[doc_id]
            if _normalize(quote) in _normalize(c.text)  # section is only a hint
        ]
        assert containing, f"{question}: no chunk of size {size} contains the quote"
