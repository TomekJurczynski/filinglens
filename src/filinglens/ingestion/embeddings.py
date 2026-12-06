"""Text embedding. The real model is loaded lazily and only once."""

import os
from collections.abc import Sequence
from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer


@runtime_checkable
class Embedder(Protocol):
    model_name: str
    revision: str

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """One normalized vector per text."""
        ...


class SentenceTransformerEmbedder:
    """sentence-transformers model. Downloading it from the Hugging Face hub happens on the
    first call of `embed`, not on construction."""

    def __init__(self, model_name: str, revision: str, batch_size: int = 128) -> None:
        self.model_name = model_name
        self.revision = revision
        self.batch_size = batch_size
        self._model: SentenceTransformer | None = None

    def _load(self) -> "SentenceTransformer":
        if self._model is None:
            os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(
                self.model_name,
                revision=self.revision,  # pinned commit
                trust_remote_code=False,  # never run code shipped with a model
                model_kwargs={"use_safetensors": True},  # no pickle-based weights
            )
        return self._model

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = self._load().encode(
            list(texts),
            batch_size=self.batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return [[float(x) for x in v] for v in vectors]
