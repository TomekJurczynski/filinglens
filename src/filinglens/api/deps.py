"""Dependency container. Heavy objects (embedding model, store, LLM) are built lazily, once."""

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from functools import cached_property
from pathlib import Path

from filinglens.api.jobs import JobStore
from filinglens.config import Settings
from filinglens.core.interfaces import LLMClient, Retriever, VectorStore
from filinglens.core.llm import LiteLLMClient
from filinglens.ingestion.embeddings import Embedder, SentenceTransformerEmbedder
from filinglens.ingestion.facts import FactsStore, facts_text
from filinglens.ingestion.manifest import Manifest, manifest_path, read_manifest
from filinglens.retrieval.bm25_index import Bm25Provider
from filinglens.retrieval.reranker import CrossEncoderReranker, Reranker
from filinglens.retrieval.retriever import HybridRetriever
from filinglens.retrieval.vector_store import ChromaVectorStore


@dataclass
class Deps:
    """Everything the endpoints need. Tests pass fakes; production builds the real ones."""

    settings: Settings
    store_factory: Callable[[Manifest], VectorStore] | None = None
    embedder_factory: Callable[[], Embedder] | None = None
    llm_factory: Callable[[], LLMClient] | None = None
    reranker_factory: Callable[[], Reranker] | None = None
    jobs: JobStore = field(default_factory=JobStore)
    ingest_lock: threading.Lock = field(default_factory=threading.Lock)  # one ingestion at a time
    _cache: dict[str, object] = field(default_factory=dict)

    def manifest(self) -> Manifest | None:
        return read_manifest(manifest_path(self.settings.data_dir))

    @cached_property
    def embedder(self) -> Embedder:
        if self.embedder_factory:
            return self.embedder_factory()
        s = self.settings
        return SentenceTransformerEmbedder(
            s.embed_model, s.embed_model_revision, s.embed_batch_size
        )

    @cached_property
    def reranker(self) -> Reranker:
        if self.reranker_factory:
            return self.reranker_factory()
        s = self.settings
        return CrossEncoderReranker(s.rerank_model, s.rerank_model_revision)

    def store(self, manifest: Manifest) -> VectorStore:
        if "store" not in self._cache:
            self._cache["store"] = (
                self.store_factory(manifest)
                if self.store_factory
                else ChromaVectorStore(Path(self.settings.chroma_dir), manifest.collection)
            )
        return self._cache["store"]  # type: ignore[return-value]

    def retriever(self, manifest: Manifest) -> Retriever:
        store = self.store(manifest)
        if "bm25" not in self._cache:
            self._cache["bm25"] = Bm25Provider(store)
        s = self.settings
        return HybridRetriever(
            store,
            self.embedder,
            self._cache["bm25"],  # type: ignore[arg-type]
            {name: entry.index_version for name, entry in manifest.companies.items()},
            rrf_k=s.rrf_k,
            top_k_vector=s.top_k_vector,
            top_k_bm25=s.top_k_bm25,
            reranker=self.reranker,
            rerank_candidates=s.rerank_candidates,
        )

    @cached_property
    def llm(self) -> LLMClient:
        if self.llm_factory:
            return self.llm_factory()
        return LiteLLMClient.from_settings(self.settings)

    @cached_property
    def facts_store(self) -> FactsStore:
        return FactsStore(self.settings.facts_db)

    def facts_for(self, manifest: Manifest, company: str) -> str:
        """The <facts> text of a company for the fiscal years in the index; "" when the facts
        database knows nothing about it (run `filinglens load-facts` to fill it)."""
        if not Path(self.settings.facts_db).exists() or self.facts_store.cik_of(company) is None:
            return ""
        key = f"periods:{company}"
        if key not in self._cache:
            store = self.store(manifest)
            periods: set[tuple[int, date]] = set()
            for doc_id in manifest.companies[company].doc_ids:
                first = next(iter(store.chunks_of({"doc_id": doc_id})), None)
                if first is not None and first.period_end is not None:
                    periods.add((first.year, first.period_end))
            self._cache[key] = sorted(periods)
        return facts_text(self.facts_store, company, self._cache[key])  # type: ignore[arg-type]
