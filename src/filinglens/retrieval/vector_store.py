"""Chroma implementation of the VectorStore protocol. Only this module imports chromadb."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import chromadb
from chromadb.config import Settings as ChromaSettings

from filinglens.core.interfaces import Filters
from filinglens.core.schemas import Chunk, ScoredChunk

_UPSERT_BATCH = 1000


def _to_metadata(chunk: Chunk) -> dict[str, str | int]:
    """Chroma metadata cannot hold None, so empty fields are left out; the text is stored
    separately as the document."""
    raw = chunk.model_dump(mode="json", exclude={"text"}, exclude_none=True)
    return {k: v for k, v in raw.items()}


def _to_chunk(text: str, metadata: Mapping[str, Any]) -> Chunk:
    return Chunk.model_validate({**metadata, "text": text})


def _where(filters: Filters | None) -> dict[str, Any] | None:
    if not filters:
        return None
    clauses = [{key: value} for key, value in filters.items()]
    return clauses[0] if len(clauses) == 1 else {"$and": clauses}


def _client(path: Path | str) -> Any:
    return chromadb.PersistentClient(
        path=str(path), settings=ChromaSettings(anonymized_telemetry=False)
    )


def list_collections(path: Path | str) -> list[str]:
    return sorted(c.name for c in _client(path).list_collections())


def drop_collection(path: Path | str, name: str) -> None:
    """Remove a collection; nothing happens when it does not exist."""
    if name in list_collections(path):
        _client(path).delete_collection(name)


class ChromaVectorStore:
    """Cosine-similarity store. `score` of a result is the cosine similarity (1 - distance)."""

    def __init__(self, path: Path | str, collection: str) -> None:
        self._client = _client(path)
        self._collection = self._client.get_or_create_collection(
            collection, configuration={"hnsw": {"space": "cosine"}}, embedding_function=None
        )
        self.collection_name = collection

    def upsert(self, chunks: Sequence[Chunk], embeddings: Sequence[Sequence[float]]) -> None:
        if len(chunks) != len(embeddings):
            raise ValueError("chunks and embeddings must have the same length")
        for i in range(0, len(chunks), _UPSERT_BATCH):
            batch = chunks[i : i + _UPSERT_BATCH]
            self._collection.upsert(
                ids=[c.chunk_id for c in batch],
                embeddings=list(embeddings[i : i + _UPSERT_BATCH]),
                documents=[c.text for c in batch],
                metadatas=[_to_metadata(c) for c in batch],
            )

    def query(
        self, embedding: Sequence[float], k: int, filters: Filters | None = None
    ) -> list[ScoredChunk]:
        total = self.count(filters)
        if total == 0:
            return []
        result = self._collection.query(
            query_embeddings=[embedding],
            n_results=min(k, total),
            where=_where(filters),
            include=["documents", "metadatas", "distances"],
        )
        documents = (result["documents"] or [[]])[0]
        metadatas = (result["metadatas"] or [[]])[0]
        distances = (result["distances"] or [[]])[0]
        return [
            ScoredChunk(chunk=_to_chunk(doc, meta), score=1.0 - dist)
            for doc, meta, dist in zip(documents, metadatas, distances, strict=True)
        ]

    def delete_document(self, doc_id: str) -> None:
        self._collection.delete(where={"doc_id": doc_id})

    def count(self, filters: Filters | None = None) -> int:
        where = _where(filters)
        if where is None:
            return int(self._collection.count())
        return len(self._collection.get(where=where, include=[])["ids"])

    def get(self, chunk_id: str) -> Chunk | None:
        got = self._collection.get(ids=[chunk_id], include=["documents", "metadatas"])
        documents, metadatas = got["documents"] or [], got["metadatas"] or []
        return _to_chunk(documents[0], metadatas[0]) if documents else None

    def chunks_of(self, filters: Filters) -> list[Chunk]:
        """All chunks matching the filters (used by BM25 and by tests)."""
        got = self._collection.get(where=_where(filters), include=["documents", "metadatas"])
        return [
            _to_chunk(doc, meta)
            for doc, meta in zip(got["documents"] or [], got["metadatas"] or [], strict=True)
        ]
