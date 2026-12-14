"""Retrievers: vector search, hybrid search (vector + BM25 fused with RRF) and reranked hybrid."""

from collections.abc import Mapping
from dataclasses import dataclass

from filinglens.core.api_schemas import Mode
from filinglens.core.interfaces import Filters, Retrieval, VectorStore
from filinglens.core.schemas import Chunk, ScoredChunk
from filinglens.ingestion.embeddings import Embedder
from filinglens.retrieval.bm25_index import Bm25Provider
from filinglens.retrieval.fusion import blend_ranks, reciprocal_rank_fusion
from filinglens.retrieval.reranker import Reranker, rerank


class ModeNotAvailableError(NotImplementedError):
    """The requested retrieval mode is not implemented yet."""


def _filters(company: str, section: str | None, year: int | None) -> Filters:
    filters: dict[str, str | int] = {"company": company}
    if section is not None:
        filters["section"] = section
    if year is not None:
        filters["year"] = year
    return filters


class VectorRetriever:
    """Retrieval by embedding similarity, always restricted to one company."""

    def __init__(self, store: VectorStore, embedder: Embedder) -> None:
        self._store = store
        self._embedder = embedder

    def retrieve(
        self,
        query: str,
        *,
        company: str,
        k: int = 6,
        mode: Mode = "hybrid_rerank",
        section: str | None = None,
        year: int | None = None,
    ) -> Retrieval:
        if mode != "vector":
            raise ModeNotAvailableError(f"retrieval mode '{mode}' is not available yet")
        return self._search(query, company, k, section, year)

    def _search(
        self, query: str, company: str, k: int, section: str | None, year: int | None
    ) -> Retrieval:
        hits = self._store.query(
            self._embedder.embed([query])[0], k, _filters(company, section, year)
        )
        return Retrieval(hits, hits[0].score if hits else 0.0)


@dataclass(frozen=True)
class RetrievalStages:
    """The lists a hybrid retrieval passes through (the scores are those of each stage)."""

    vector: list[ScoredChunk]  # top `top_k_vector` by cosine
    lexical: list[ScoredChunk]  # top `top_k_bm25` by BM25
    fused: list[ScoredChunk]  # RRF of the two, the whole merged list
    pool: list[ScoredChunk]  # the candidates handed to the reranker (or cut to k without one)
    reranked: list[ScoredChunk]  # the pool in cross-encoder order; empty without a reranker
    final: list[ScoredChunk]  # what `retrieve` returns
    best_vector_score: float


class HybridRetriever(VectorRetriever):
    """Vector search and BM25 over the same company, merged by Reciprocal Rank Fusion.

    Modes: "vector" (as VectorRetriever), "hybrid" (RRF) and "hybrid_rerank" (the best
    `rerank_candidates` after RRF are reordered by the cross-encoder, then cut to `k`).
    `best_vector_score` is always the cosine of the best vector hit, so a chunk found only by
    BM25 can never lift an answer above the relevance threshold.
    """

    def __init__(
        self,
        store: VectorStore,
        embedder: Embedder,
        bm25: Bm25Provider,
        index_versions: Mapping[str, int],
        *,
        rrf_k: int = 60,
        top_k_vector: int = 20,
        top_k_bm25: int = 20,
        reranker: Reranker | None = None,
        rerank_candidates: int = 15,
        rerank_blend: float = 0.0,
    ) -> None:
        super().__init__(store, embedder)
        self._bm25 = bm25
        self._index_versions = index_versions
        self._rrf_k = rrf_k
        self._top_k_vector = top_k_vector
        self._top_k_bm25 = top_k_bm25
        self._reranker = reranker
        self._rerank_candidates = rerank_candidates
        self._rerank_blend = rerank_blend

    def retrieve(
        self,
        query: str,
        *,
        company: str,
        k: int = 6,
        mode: Mode = "hybrid_rerank",
        section: str | None = None,
        year: int | None = None,
    ) -> Retrieval:
        if mode == "vector":
            return self._search(query, company, k, section, year)
        stages = self.stages(query, company=company, k=k, mode=mode, section=section, year=year)
        return Retrieval(stages.final, stages.best_vector_score)

    def stages(
        self,
        query: str,
        *,
        company: str,
        k: int = 6,
        mode: Mode = "hybrid_rerank",
        section: str | None = None,
        year: int | None = None,
    ) -> RetrievalStages:
        """Every step of a hybrid retrieval, for diagnosis; `retrieve` returns its `final` list."""
        if mode == "vector":
            raise ModeNotAvailableError("stages describe the hybrid modes only")
        if mode == "hybrid_rerank" and self._reranker is None:
            raise ModeNotAvailableError("retrieval mode 'hybrid_rerank' needs a reranker")
        vector = self._search(query, company, self._top_k_vector, section, year)
        index = self._bm25.get(company, self._index_versions.get(company, 0))
        lexical = index.search(
            query, self._top_k_bm25, lambda c: _matches(c, section=section, year=year)
        )
        fused = reciprocal_rank_fusion([vector.chunks, lexical], self._rrf_k)
        pool = fused[: max(self._rerank_candidates, k)] if mode == "hybrid_rerank" else fused[:k]
        reranked: list[ScoredChunk] = []
        final = pool[:k]
        if mode == "hybrid_rerank" and self._reranker is not None:
            reranked = rerank(query, pool, self._reranker, len(pool))
            final = reranked[:k]
            if self._rerank_blend > 0:
                by_id = {h.chunk.chunk_id: h for h in reranked}
                order = blend_ranks(
                    [h.chunk.chunk_id for h in pool],
                    list(by_id),
                    self._rerank_blend,
                    self._rrf_k,
                )
                final = [by_id[c] for c in order[:k]]
        return RetrievalStages(
            vector.chunks, lexical, fused, pool, reranked, final, vector.best_vector_score
        )


def _matches(chunk: Chunk, *, section: str | None, year: int | None) -> bool:
    return (section is None or chunk.section == section) and (year is None or chunk.year == year)
