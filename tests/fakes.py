"""Test doubles that need no network and no model download."""

import hashlib
import math
import re
from collections.abc import Sequence

DIMENSIONS = 128


class HashingEmbedder:
    """Bag-of-words embedder: each word adds weight to one hashed dimension, then the vector is
    normalized. Texts that share words are close in cosine similarity, which is enough to test
    storage and retrieval deterministically."""

    model_name = "fake/hashing-embedder"
    revision = "test"

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    @staticmethod
    def _vector(text: str) -> list[float]:
        vector = [0.0] * DIMENSIONS
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            digest = hashlib.sha256(word.encode()).digest()
            vector[int.from_bytes(digest[:4], "big") % DIMENSIONS] += 1.0
        norm = math.sqrt(sum(x * x for x in vector)) or 1.0
        return [x / norm for x in vector]
