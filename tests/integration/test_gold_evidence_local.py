"""Check every gold_evidence quote of the draft dataset against the parser output.

Local only: it needs the filings in data/raw, which are not in the repository, so the whole
module is skipped in CI and on any machine without them.
"""

import json
import re
from pathlib import Path

import pytest

from filinglens.ingestion.html_parser import ParsedFiling, parse_10k_html

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"
DATASET = ROOT / "evals" / "datasets" / "qa_draft.jsonl"

pytestmark = [
    pytest.mark.local,
    pytest.mark.skipif(not RAW.is_dir() or not any(RAW.glob("*.html")), reason="data/raw is empty"),
]

MAX_QUOTE_CHARS = 120

# The dataset labels this quote "Item 7", but the sentence is in Item 1 of the Walmart FY2026
# filing. Tracked here so the mislabel stays visible; the dataset itself is left unchanged.
KNOWN_SECTION_MISMATCH = {
    ("q002", "During fiscal 2026, we generated total revenues of $713.2 billion"),
    ("q029", "During fiscal 2026, we generated total revenues of $713.2 billion"),
}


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


def test_dataset_has_65_evidence_entries() -> None:
    assert len(_evidence()) == 65


@pytest.mark.parametrize(
    ("question", "doc_id", "section", "quote"),
    _evidence() if DATASET.exists() else [],
    ids=lambda v: v if isinstance(v, str) and len(v) < 12 else "",
)
def test_quote_is_in_the_declared_section(
    parsed: dict[str, ParsedFiling], question: str, doc_id: str, section: str, quote: str
) -> None:
    assert len(quote) <= MAX_QUOTE_CHARS
    if (question, quote) in KNOWN_SECTION_MISMATCH:
        assert _normalize(quote) in _normalize(parsed[doc_id].text)
        assert _normalize(quote) not in _normalize(parsed[doc_id].section(section).text)  # type: ignore[union-attr]
        return
    found = parsed[doc_id].section(section)
    assert found is not None, f"{doc_id} has no {section}"
    assert _normalize(quote) in _normalize(found.text), f"{question}: quote not in {section}"
