from datetime import date
from pathlib import Path

import pytest

from filinglens.core.schemas import Chunk
from filinglens.retrieval.bm25_index import Bm25Index, Bm25Provider, tokenize
from filinglens.retrieval.vector_store import ChromaVectorStore
from tests.fakes import HashingEmbedder


def chunk(chunk_id: str, text: str, company: str = "apple", section: str = "Item 1A") -> Chunk:
    return Chunk(
        chunk_id=chunk_id,
        text=text,
        company=company,
        doc_id=f"{company}_10-K_2025",
        doc_type="10-K",
        year=2025,
        period_end=date(2025, 9, 27),
        location=f"{section}:1",
        section=section,
        paragraph=1,
        source_label=f"{company}_10-K_2025, {section}, para 1",
    )


CHUNKS = [
    chunk("a", "single source suppliers may fail to deliver components"),
    chunk("b", "legal proceedings and an antitrust investigation by regulators"),
    chunk("c", "revenue grew and operating income was stable", section="Item 7"),
    chunk("d", "suppliers in China face tariffs"),
]


def test_tokenize_lowercases_and_splits_on_punctuation() -> None:
    assert tokenize("Operating income: $29,825 (FY2026)!") == [
        "operating",
        "income",
        "29",
        "825",
        "fy2026",
    ]


def test_exact_words_find_the_right_chunk() -> None:
    hits = Bm25Index(CHUNKS).search("antitrust investigation", k=3)
    assert [h.chunk.chunk_id for h in hits] == ["b"]


def test_a_rare_term_outranks_a_common_one() -> None:
    hits = Bm25Index(CHUNKS).search("suppliers tariffs", k=4)
    assert hits[0].chunk.chunk_id == "d"  # "tariffs" is rare, "suppliers" is in two chunks
    assert {h.chunk.chunk_id for h in hits} == {"a", "d"}


def test_numbers_are_matched_literally() -> None:
    index = Bm25Index([chunk("x", "Operating income was 29,825 million"), *CHUNKS])
    assert index.search("29,825", k=1)[0].chunk.chunk_id == "x"


def test_predicate_restricts_the_search() -> None:
    hits = Bm25Index(CHUNKS).search(
        "income revenue suppliers", k=5, predicate=lambda c: c.section == "Item 7"
    )
    assert [h.chunk.chunk_id for h in hits] == ["c"]


def test_empty_index_and_empty_query_return_nothing() -> None:
    assert Bm25Index([]).search("anything", k=3) == []
    assert Bm25Index(CHUNKS).search("   ", k=3) == []
    assert Bm25Index(CHUNKS).search("zzzz", k=3) == []


def test_k_limits_the_number_of_hits() -> None:
    assert len(Bm25Index(CHUNKS).search("suppliers", k=1)) == 1


@pytest.fixture
def store(tmp_path: Path) -> ChromaVectorStore:
    store = ChromaVectorStore(tmp_path / "chroma", "filings__test__v1")
    embedder = HashingEmbedder()
    store.upsert(CHUNKS, embedder.embed([c.text for c in CHUNKS]))
    return store


def test_ingesting_company_b_does_not_rebuild_the_index_of_company_a(
    store: ChromaVectorStore,
) -> None:
    provider = Bm25Provider(store)
    first = provider.get("apple", 1)
    assert provider.builds == 1
    # company B is ingested: B gets its own version, A's version is unchanged
    other = chunk("w1", "walmart sells groceries", company="walmart")
    store.upsert([other], HashingEmbedder().embed([other.text]))
    assert provider.get("walmart", 1).search("groceries", 1)[0].chunk.chunk_id == "w1"
    assert provider.builds == 2
    assert provider.get("apple", 1) is first  # served from the cache
    assert provider.builds == 2


def test_a_new_index_version_of_the_same_company_rebuilds_it(store: ChromaVectorStore) -> None:
    provider = Bm25Provider(store)
    provider.get("apple", 1)
    new = chunk("e", "brand new risk about cyber attacks")
    store.upsert([new], HashingEmbedder().embed([new.text]))
    refreshed = provider.get("apple", 2)
    assert provider.builds == 2
    assert refreshed.search("cyber attacks", 1)[0].chunk.chunk_id == "e"
    assert len(provider._cache) == 1  # the stale version was dropped
