from datetime import date
from pathlib import Path

import pytest

from filinglens.core.interfaces import Retriever
from filinglens.core.schemas import Chunk
from filinglens.retrieval.bm25_index import Bm25Provider
from filinglens.retrieval.retriever import HybridRetriever, ModeNotAvailableError, VectorRetriever
from filinglens.retrieval.vector_store import ChromaVectorStore
from tests.fakes import FakeReranker, HashingEmbedder

EMBEDDER = HashingEmbedder()


def chunk(chunk_id: str, text: str, *, company: str = "apple", section: str = "Item 1A") -> Chunk:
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


@pytest.fixture
def store(tmp_path: Path) -> ChromaVectorStore:
    s = ChromaVectorStore(tmp_path / "chroma", "filings__test__v1")
    chunks = [
        chunk("a", "supply chain disruption from single source suppliers"),
        chunk("b", "legal proceedings and antitrust investigation"),
        chunk("c", "ASC 842 lease accounting policy", section="Item 8"),
        chunk("o", "supply chain disruption at another company", company="walmart"),
    ]
    s.upsert(chunks, EMBEDDER.embed([c.text for c in chunks]))
    return s


def hybrid(
    store: ChromaVectorStore, reranker: FakeReranker | None = None, candidates: int = 15
) -> HybridRetriever:
    return HybridRetriever(
        store,
        EMBEDDER,
        Bm25Provider(store),
        {"apple": 1, "walmart": 1},
        reranker=reranker,
        rerank_candidates=candidates,
    )


def ids(result_chunks: list) -> list[str]:  # type: ignore[type-arg]
    return [h.chunk.chunk_id for h in result_chunks]


def test_satisfies_the_retriever_protocol(store: ChromaVectorStore) -> None:
    assert isinstance(hybrid(store), Retriever)
    assert isinstance(VectorRetriever(store, EMBEDDER), Retriever)


def test_hybrid_finds_a_rare_term_that_only_bm25_can_match(store: ChromaVectorStore) -> None:
    result = hybrid(store).retrieve("ASC 842", company="apple", k=3, mode="hybrid")
    assert "c" in ids(result.chunks)


def test_hybrid_is_restricted_to_the_company(store: ChromaVectorStore) -> None:
    result = hybrid(store).retrieve("supply chain disruption", company="apple", k=5, mode="hybrid")
    assert "o" not in ids(result.chunks)


def test_hybrid_respects_the_section_filter(store: ChromaVectorStore) -> None:
    result = hybrid(store).retrieve(
        "ASC 842 supply chain", company="apple", k=5, mode="hybrid", section="Item 8"
    )
    assert ids(result.chunks) == ["c"]


def test_k_limits_the_fused_list(store: ChromaVectorStore) -> None:
    assert len(hybrid(store).retrieve("supply", company="apple", k=2, mode="hybrid").chunks) == 2


def test_best_vector_score_is_the_cosine_of_the_best_vector_hit(store: ChromaVectorStore) -> None:
    query = "single source suppliers disrupt supply"
    vector = VectorRetriever(store, EMBEDDER).retrieve(query, company="apple", k=3, mode="vector")
    fused = hybrid(store).retrieve(query, company="apple", k=3, mode="hybrid")
    assert fused.best_vector_score == vector.best_vector_score == vector.chunks[0].score
    # fused scores are RRF sums (about 0.03), not cosines
    assert fused.chunks[0].score < 0.1 < fused.best_vector_score


def test_a_bm25_only_chunk_does_not_raise_the_best_vector_score(store: ChromaVectorStore) -> None:
    result = hybrid(store).retrieve("zzzz", company="apple", k=3, mode="hybrid")
    vector_only = VectorRetriever(store, EMBEDDER).retrieve(
        "zzzz", company="apple", k=20, mode="vector"
    )
    assert result.best_vector_score == vector_only.best_vector_score


def test_vector_mode_works_on_the_hybrid_retriever(store: ChromaVectorStore) -> None:
    result = hybrid(store).retrieve("antitrust", company="apple", k=1, mode="vector")
    assert len(result.chunks) == 1


def test_reranked_mode_needs_a_reranker(store: ChromaVectorStore) -> None:
    with pytest.raises(ModeNotAvailableError):
        hybrid(store).retrieve("x", company="apple", mode="hybrid_rerank")


def test_rerank_sees_only_the_rrf_candidates_and_its_order_wins(store: ChromaVectorStore) -> None:
    fake = FakeReranker()
    query = "legal proceedings"
    result = hybrid(store, fake, candidates=2).retrieve(
        query, company="apple", k=1, mode="hybrid_rerank"
    )
    assert len(fake.calls) == 1
    assert len(fake.calls[0][1]) == 2  # RERANK_CANDIDATES, not all chunks
    assert ids(result.chunks) == ["b"]  # the only chunk with both query words
    assert result.chunks[0].score == 2.0  # the reranker's score replaces the RRF score


def test_rerank_keeps_the_best_vector_score(store: ChromaVectorStore) -> None:
    plain = hybrid(store).retrieve("legal proceedings", company="apple", mode="hybrid")
    reranked = hybrid(store, FakeReranker()).retrieve(
        "legal proceedings", company="apple", mode="hybrid_rerank"
    )
    assert reranked.best_vector_score == plain.best_vector_score


def test_hybrid_mode_does_not_call_the_reranker(store: ChromaVectorStore) -> None:
    fake = FakeReranker()
    hybrid(store, fake).retrieve("legal", company="apple", mode="hybrid")
    assert fake.calls == []


def test_nothing_found_gives_an_empty_retrieval(tmp_path: Path) -> None:
    empty = ChromaVectorStore(tmp_path / "empty", "filings__test__v1")
    result = HybridRetriever(empty, EMBEDDER, Bm25Provider(empty), {}).retrieve(
        "x", company="apple", mode="hybrid"
    )
    assert result.chunks == []
    assert result.best_vector_score == 0.0


def test_stages_expose_every_step_and_the_final_list_equals_retrieve(
    store: ChromaVectorStore,
) -> None:
    retriever = hybrid(store, FakeReranker(), candidates=3)
    stages = retriever.stages("supply chain disruption", company="apple", k=2)
    result = retriever.retrieve("supply chain disruption", company="apple", k=2)
    assert ids(stages.final) == ids(result.chunks)
    assert stages.best_vector_score == result.best_vector_score
    assert len(stages.pool) == 3 and len(stages.final) == 2
    assert set(ids(stages.reranked)) == set(ids(stages.pool))  # the pool, reordered
    assert ids(stages.final) == ids(stages.reranked)[:2]
    assert {"a", "b", "c"} >= set(ids(stages.vector)) and "o" not in ids(stages.vector)
    assert set(ids(stages.fused)) == set(ids(stages.vector)) | set(ids(stages.lexical))


def test_stages_without_a_reranker_have_no_reranked_list(store: ChromaVectorStore) -> None:
    stages = hybrid(store).stages("supply", company="apple", k=2, mode="hybrid")
    assert stages.reranked == [] and ids(stages.final) == ids(stages.pool)[:2]


def test_the_rerank_blend_is_off_by_default_and_can_follow_the_rrf_order(
    store: ChromaVectorStore,
) -> None:
    query = "supply chain disruption"
    plain = hybrid(store, FakeReranker(), candidates=3).stages(query, company="apple", k=3)
    assert ids(plain.final) == ids(plain.reranked)  # weight 0: the reranker order
    rrf = HybridRetriever(
        store,
        EMBEDDER,
        Bm25Provider(store),
        {"apple": 1},
        reranker=FakeReranker(),
        rerank_candidates=3,
        rerank_blend=1.0,
    ).stages(query, company="apple", k=2)
    assert ids(rrf.final) == ids(rrf.pool)[:2]
    scores = {h.chunk.chunk_id: h.score for h in rrf.reranked}
    assert [h.score for h in rrf.final] == [scores[c] for c in ids(rrf.final)]
