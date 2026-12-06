"""Protocols that decouple the pipeline from concrete stores and LLM providers."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel

from filinglens.core.api_schemas import Mode
from filinglens.core.schemas import Chunk, ScoredChunk

T = TypeVar("T", bound=BaseModel)

Filters = Mapping[str, str | int]  # metadata equality filters, e.g. {"company": "apple"}


@runtime_checkable
class VectorStore(Protocol):
    """Stores chunks with embeddings. Only the implementation module may import Chroma."""

    def upsert(self, chunks: Sequence[Chunk], embeddings: Sequence[Sequence[float]]) -> None:
        """Insert or overwrite by `chunk_id`."""
        ...

    def query(
        self, embedding: Sequence[float], k: int, filters: Filters | None = None
    ) -> list[ScoredChunk]:
        """Top-k chunks by cosine similarity; `score` is the cosine similarity."""
        ...

    def get(self, chunk_id: str) -> Chunk | None:
        """One chunk by id (text and metadata), or None."""
        ...

    def chunks_of(self, filters: Filters) -> list[Chunk]:
        """All chunks that match the filters (the lexical index is built from these)."""
        ...

    def delete_document(self, doc_id: str) -> None: ...

    def count(self, filters: Filters | None = None) -> int: ...


@dataclass(frozen=True)
class Retrieval:
    """What a retriever returns: the evidence and the cosine of the best vector hit.

    `best_vector_score` is kept apart from `chunks` because a fused or reranked score is not a
    cosine similarity: the "is there anything relevant at all" threshold must look at the
    cosine of the best vector hit, whatever order the final chunks end up in.
    """

    chunks: list[ScoredChunk]
    best_vector_score: float  # 0.0 when the vector search found nothing


@runtime_checkable
class Retriever(Protocol):
    """Finds evidence for a query in one of the retrieval modes."""

    def retrieve(
        self,
        query: str,
        *,
        company: str,
        k: int = 6,
        mode: Mode = "hybrid_rerank",
        section: str | None = None,
        year: int | None = None,
    ) -> Retrieval: ...


class Message(BaseModel):
    role: str  # "system" | "user" | "assistant"
    content: str


class LLMResponse(BaseModel):
    text: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0


@runtime_checkable
class LLMClient(Protocol):
    """Thin layer over the LLM provider: retries, timeouts and cost are its job."""

    def complete(self, messages: Sequence[Message], *, model: str | None = None) -> LLMResponse: ...

    def complete_structured(
        self, messages: Sequence[Message], schema: type[T], *, model: str | None = None
    ) -> tuple[T, LLMResponse]:
        """Return a validated object; one retry with the validation error, then raise."""
        ...
