from collections.abc import Sequence

from filinglens.core.api_schemas import Mode
from filinglens.core.interfaces import (
    LLMClient,
    LLMResponse,
    Message,
    Retrieval,
    Retriever,
    T,
    VectorStore,
)
from filinglens.core.schemas import Chunk, ScoredChunk


class MemoryStore:
    def upsert(self, chunks: Sequence[Chunk], embeddings: Sequence[Sequence[float]]) -> None: ...

    def query(self, embedding: Sequence[float], k: int, filters=None) -> list[ScoredChunk]:  # type: ignore[no-untyped-def]
        return []

    def get(self, chunk_id: str) -> Chunk | None:
        return None

    def chunks_of(self, filters) -> list[Chunk]:  # type: ignore[no-untyped-def]
        return []

    def delete_document(self, doc_id: str) -> None: ...

    def count(self, filters=None) -> int:  # type: ignore[no-untyped-def]
        return 0


class EmptyRetriever:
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
        return Retrieval([], 0.0)


class EchoLLM:
    def complete(self, messages: Sequence[Message], *, model: str | None = None) -> LLMResponse:
        return LLMResponse(text=messages[-1].content, model=model or "fake")

    def complete_structured(
        self, messages: Sequence[Message], schema: type[T], *, model: str | None = None
    ) -> tuple[T, LLMResponse]:
        raise NotImplementedError


def test_structural_implementations_satisfy_the_protocols() -> None:
    assert isinstance(MemoryStore(), VectorStore)
    assert isinstance(EmptyRetriever(), Retriever)
    llm = EchoLLM()
    assert isinstance(llm, LLMClient)
    assert llm.complete([Message(role="user", content="hi")]).text == "hi"


def test_object_without_the_methods_is_not_a_retriever() -> None:
    assert not isinstance(object(), Retriever)
