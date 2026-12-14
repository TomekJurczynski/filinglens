"""The helpers of scripts/evidence_funnel.py (no index, no models)."""

import importlib.util
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "evidence_funnel", ROOT / "scripts" / "evidence_funnel.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


funnel = _load()


def chunk(chunk_id: str, text: str, paragraph: int, doc_id: str = "d1"):  # type: ignore[no-untyped-def]
    from filinglens.core.schemas import Chunk

    return Chunk(
        chunk_id=chunk_id,
        text=text,
        company="c",
        doc_id=doc_id,
        doc_type="10-K",
        year=2025,
        period_end=date(2025, 1, 1),
        location=f"Item 1A:{paragraph}",
        section="Item 1A",
        paragraph=paragraph,
        source_label="x",
    )


def test_a_quote_cut_by_a_chunk_boundary_is_detected() -> None:
    chunks = [chunk("a", "profit rose by ten", 1), chunk("b", "percent in the year", 2)]
    quote = "rose by ten percent"
    assert not any(funnel.holds(c, "d1", quote) for c in chunks)
    assert funnel.spans_boundary(chunks, "d1", quote)
    assert not funnel.spans_boundary(chunks, "other-doc", quote)
    assert not funnel.spans_boundary(chunks, "d1", "never written")


def test_a_quote_is_held_only_by_a_chunk_of_its_own_document() -> None:
    assert funnel.holds(chunk("a", "the  quote\xa0here", 1), "d1", "the quote here")
    assert not funnel.holds(chunk("a", "the quote here", 1, doc_id="d2"), "d1", "the quote here")


def test_rank_buckets_and_groups() -> None:
    assert funnel.bucket(35) == "21-50"
    assert funnel.bucket(100) == "51-100"
    assert funnel.bucket(101) == "101-500"
    assert funnel.bucket(None) == ">500 or no match"
    assert funnel.group_of("multi_hop") == "multi_hop"
    assert funnel.group_of("numeric") == "others"
