"""Dependency container. Heavy objects (embedding model, store, LLM) are built lazily, once."""

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from filinglens.config import Settings
from filinglens.core.interfaces import LLMClient, Retriever, VectorStore
from filinglens.core.llm import LiteLLMClient
from filinglens.ingestion.embeddings import Embedder, SentenceTransformerEmbedder
from filinglens.ingestion.manifest import Manifest, manifest_path, read_manifest
from filinglens.retrieval.retriever import VectorRetriever
from filinglens.retrieval.vector_store import ChromaVectorStore


@dataclass
class Deps:
    """Everything the endpoints need. Tests pass fakes; production builds the real ones."""

    settings: Settings
    store_factory: Callable[[Manifest], VectorStore] | None = None
    embedder_factory: Callable[[], Embedder] | None = None
    llm_factory: Callable[[], LLMClient] | None = None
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

    def store(self, manifest: Manifest) -> VectorStore:
        if "store" not in self._cache:
            self._cache["store"] = (
                self.store_factory(manifest)
                if self.store_factory
                else ChromaVectorStore(Path(self.settings.chroma_dir), manifest.collection)
            )
        return self._cache["store"]  # type: ignore[return-value]

    def retriever(self, manifest: Manifest) -> Retriever:
        return VectorRetriever(self.store(manifest), self.embedder)

    @cached_property
    def llm(self) -> LLMClient:
        if self.llm_factory:
            return self.llm_factory()
        return LiteLLMClient.from_settings(self.settings)
