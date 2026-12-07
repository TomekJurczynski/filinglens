"""A disk cache for judge answers, so judging the same thing twice costs nothing.

The key is the hash of the judge model, the schema and the whole prompt: the prompt holds the
question, the answer, the evidence text and the rubric (the prompt file's text, so its version),
so any change to one of them is a new key. A hit returns the stored output with `cost_usd` 0.
One small JSON file per key, written at once: a crash or a failed call loses nothing.
"""

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path

from filinglens.core.interfaces import LLMClient, LLMResponse, Message, T
from filinglens.core.llm import parse_json_object

DEFAULT_DIR = Path("evals/cache/judge")


def cache_key(model: str, schema: type, messages: Sequence[Message]) -> str:
    payload = json.dumps(
        {
            "model": model,
            "schema": schema.__name__,
            "messages": [[m.role, m.content] for m in messages],
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class CachedJudge:
    """Wraps a judge client (an LLMClient with `model` and `total_cost_usd`)."""

    def __init__(self, inner: LLMClient, directory: Path = DEFAULT_DIR) -> None:
        self._inner = inner
        self._dir = directory
        self.hits = 0
        self.misses = 0

    @property
    def model(self) -> str:
        return str(self._inner.model)  # type: ignore[attr-defined]

    @property
    def total_cost_usd(self) -> float:
        return float(self._inner.total_cost_usd)  # type: ignore[attr-defined]

    @property
    def max_cost_usd(self) -> float | None:
        return self._inner.max_cost_usd  # type: ignore[attr-defined,no-any-return]

    @max_cost_usd.setter
    def max_cost_usd(self, value: float | None) -> None:
        self._inner.max_cost_usd = value  # type: ignore[attr-defined]

    def complete(self, messages: Sequence[Message], *, model: str | None = None) -> LLMResponse:
        return self._inner.complete(messages, model=model)

    def complete_structured(
        self, messages: Sequence[Message], schema: type[T], *, model: str | None = None
    ) -> tuple[T, LLMResponse]:
        path = self._dir / f"{cache_key(self.model, schema, messages)}.json"
        if path.exists():
            try:
                stored = json.loads(path.read_text(encoding="utf-8"))
                output = parse_json_object(stored["text"], schema)
                self.hits += 1
                return output, LLMResponse(text=stored["text"], model=stored["model"], cost_usd=0.0)
            except (ValueError, KeyError):
                pass  # a damaged file is a miss
        output, response = self._inner.complete_structured(messages, schema, model=model)
        self.misses += 1
        self._dir.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"text": response.text, "model": response.model}, ensure_ascii=False),
            encoding="utf-8",
        )
        return output, response
