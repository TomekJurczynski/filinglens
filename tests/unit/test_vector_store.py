from datetime import date
from pathlib import Path

import pytest

from filinglens.core.interfaces import VectorStore
from filinglens.core.schemas import Chunk
from filinglens.retrieval.vector_store import ChromaVectorStore
from tests.fakes import HashingEmbedder

EMBEDDER = HashingEmbedder()


def chunk(chunk_id: str, text: str, *, company: str = "apple", year: int = 2025) -> Chunk:
    return Chunk(
        chunk_id=chunk_id,
        text=text,
        company=company,
        ticker=company[:4].upper(),
        doc_id=f"{company}_10-K_{year}",
        doc_type="10-K",
        year=year,
        period_end=date(year, 9, 27),
        location="Item 1A:1",
        section="Item 1A",
        paragraph=1,
        source_label=f"{company}_10-K_{year}, Item 1A, para 1",
    )


@pytest.fixture
def store(tmp_path: Path) -> ChromaVectorStore:
    return ChromaVectorStore(tmp_path / "chroma", "filings__test__v1")


def add(store: ChromaVectorStore, *chunks: Chunk) -> None:
    store.upsert(chunks, EMBEDDER.embed([c.text for c in chunks]))


def test_store_satisfies_the_protocol(store: ChromaVectorStore) -> None:
    assert isinstance(store, VectorStore)


def test_query_returns_the_closest_chunk_with_cosine_score_and_full_metadata(
    store: ChromaVectorStore,
) -> None:
    add(
        store,
        chunk("a", "supply chain disruption from single source suppliers"),
        chunk("b", "legal proceedings and antitrust investigation"),
    )
    top = store.query(EMBEDDER.embed(["single source suppliers disrupt supply"])[0], k=2)
    assert [r.chunk.chunk_id for r in top] == ["a", "b"]
    assert top[0].score > top[1].score
    assert 0.0 <= top[0].score <= 1.0
    assert top[0].chunk == chunk("a", "supply chain disruption from single source suppliers")


def test_upsert_overwrites_by_chunk_id(store: ChromaVectorStore) -> None:
    add(store, chunk("a", "old text"))
    add(store, chunk("a", "new text"))
    assert store.count() == 1
    assert store.chunks_of({"company": "apple"})[0].text == "new text"


def test_filters_restrict_the_search(store: ChromaVectorStore) -> None:
    add(
        store,
        chunk("a", "revenue grew", company="apple"),
        chunk("w", "revenue grew", company="walmart"),
        chunk("w24", "revenue grew", company="walmart", year=2024),
    )
    query = EMBEDDER.embed(["revenue grew"])[0]
    assert {r.chunk.chunk_id for r in store.query(query, 5, {"company": "walmart"})} == {"w", "w24"}
    only = store.query(query, 5, {"company": "walmart", "year": 2024})
    assert [r.chunk.chunk_id for r in only] == ["w24"]
    assert store.count({"company": "walmart"}) == 2
    assert store.query(query, 5, {"company": "nobody"}) == []


def test_delete_document_removes_only_its_chunks(store: ChromaVectorStore) -> None:
    add(store, chunk("a", "one", year=2025), chunk("b", "two", year=2024))
    store.delete_document("apple_10-K_2025")
    assert [c.chunk_id for c in store.chunks_of({"company": "apple"})] == ["b"]


def test_mismatched_lengths_are_rejected(store: ChromaVectorStore) -> None:
    with pytest.raises(ValueError, match="same length"):
        store.upsert([chunk("a", "x")], [])


def test_empty_store_returns_nothing(store: ChromaVectorStore) -> None:
    assert store.query([0.0] * 128, 3) == []
