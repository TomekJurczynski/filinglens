"""Retrievers. Vector mode first; hybrid modes arrive with BM25, RRF and the reranker."""

from filinglens.core.api_schemas import Mode
from filinglens.core.interfaces import Filters, VectorStore
from filinglens.core.schemas import ScoredChunk
from filinglens.ingestion.embeddings import Embedder


class ModeNotAvailableError(NotImplementedError):
    """The requested retrieval mode is not implemented yet."""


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
    ) -> list[ScoredChunk]:
        if mode != "vector":
            raise ModeNotAvailableError(f"retrieval mode '{mode}' is not available yet")
        filters: dict[str, str | int] = {"company": company}
        if section is not None:
            filters["section"] = section
        if year is not None:
            filters["year"] = year
        return self._store.query(self._embedder.embed([query])[0], k, _as_filters(filters))


def _as_filters(filters: dict[str, str | int]) -> Filters:
    return filters
