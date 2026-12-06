"""Cross-encoder reranking: reads query and chunk together and scores how well they match.

The bi-encoder used for vector search embeds the query and the chunk separately, which is fast
but coarse. A cross-encoder is slower (one forward pass per pair), so it only sees the few
candidates that survived RRF.
"""

import os
from collections.abc import Sequence
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from filinglens.core.schemas import ScoredChunk

if TYPE_CHECKING:
    from sentence_transformers import CrossEncoder


@runtime_checkable
class Reranker(Protocol):
    model_name: str
    revision: str

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        """One relevance score per text (higher is better; the scale is the model's own)."""
        ...


class CrossEncoderReranker:
    """sentence-transformers CrossEncoder. Loaded lazily on the first call, once."""

    def __init__(self, model_name: str, revision: str, batch_size: int = 16) -> None:
        self.model_name = model_name
        self.revision = revision
        self.batch_size = batch_size
        self._model: CrossEncoder | None = None

    def _load(self) -> "CrossEncoder":
        if self._model is None:
            os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
            from sentence_transformers import CrossEncoder

            self._model = CrossEncoder(
                self.model_name,
                revision=self.revision,  # pinned commit
                trust_remote_code=False,  # never run code shipped with a model
                model_kwargs={"use_safetensors": True},  # no pickle-based weights
            )
        return self._model

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        if not texts:
            return []
        scores = self._load().predict(
            [(query, t) for t in texts], batch_size=self.batch_size, show_progress_bar=False
        )
        return [float(s) for s in scores]


def rerank(
    query: str, candidates: Sequence[ScoredChunk], reranker: Reranker, top_k: int
) -> list[ScoredChunk]:
    """Reorder candidates by the reranker's score and keep the best `top_k`.

    The returned `score` is the reranker's score. Equal scores keep the order they came in
    (the RRF order), so the result is deterministic.
    """
    if not candidates:
        return []
    scores = reranker.score(query, [c.chunk.text for c in candidates])
    if len(scores) != len(candidates):
        raise ValueError(f"reranker returned {len(scores)} scores for {len(candidates)} chunks")
    order = sorted(range(len(candidates)), key=lambda i: (-scores[i], i))
    return [ScoredChunk(chunk=candidates[i].chunk, score=scores[i]) for i in order[:top_k]]
