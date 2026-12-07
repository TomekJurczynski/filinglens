"""Test doubles that need no network and no model download."""

import hashlib
import math
import re
from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any

from tenacity.wait import wait_none

from filinglens.core.llm import LiteLLMClient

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


class FakeCompletion:
    """Scripted stand-in for `litellm.completion`: returns the next item of `script`, raising it
    if it is an exception. Records every call."""

    def __init__(self, script: "list[str | Exception]", cost: float = 0.001) -> None:
        self.script = list(script)
        self.cost = cost
        self.calls: list[dict[str, object]] = []

    def __call__(self, **kwargs: object) -> SimpleNamespace:
        self.calls.append(kwargs)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=item))],
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
        )

    def cost_of(self, _model: str, _prompt: int, _completion: int) -> float:
        return self.cost


class FakeLLM(LiteLLMClient):
    """LLMClient for tests of the agent, guards and API: answers from a script and goes through
    the real retry and validation-retry code, with no network and no waiting."""

    def __init__(self, script: "list[str | Exception]", model: str = "fake/llm", **kwargs: Any):
        self.fake = FakeCompletion(script)
        kwargs.setdefault("rate_limit_attempts", kwargs.get("max_retries", 3))
        super().__init__(
            model,
            completion=self.fake,
            cost_of=self.fake.cost_of,
            wait=wait_none(),
            **kwargs,
        )

    @property
    def calls(self) -> list[dict[str, object]]:
        return self.fake.calls


class FakeReranker:
    """Scores a text by how many query words it contains; records the calls."""

    model_name = "fake/reranker"
    revision = "test"

    def __init__(self) -> None:
        self.calls: list[tuple[str, list[str]]] = []

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        self.calls.append((query, list(texts)))
        words = set(query.lower().split())
        return [float(len(words & set(t.lower().split()))) for t in texts]
