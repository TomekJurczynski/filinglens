"""BM25 (lexical) search, one index per company, cached by (company, index_version).

Rebuilding the index of company A because company B was ingested is wasted work and makes the
first query after an ingestion slow. The cache key therefore contains the company's own
`index_version` from the manifest: only ingesting A changes A's key.
"""

import re
from collections.abc import Callable, Sequence

from rank_bm25 import BM25Okapi

from filinglens.core.interfaces import VectorStore
from filinglens.core.schemas import Chunk, ScoredChunk

_WORD = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    return _WORD.findall(text.lower())


class Bm25Index:
    def __init__(self, chunks: Sequence[Chunk]) -> None:
        self._chunks = list(chunks)
        tokenized = [tokenize(c.text) for c in self._chunks]
        self._words = [set(words) for words in tokenized]
        self._bm25 = BM25Okapi(tokenized) if chunks else None

    def __len__(self) -> int:
        return len(self._chunks)

    def search(
        self, query: str, k: int, predicate: Callable[[Chunk], bool] | None = None
    ) -> list[ScoredChunk]:
        """Top-k chunks by BM25 score; `predicate` can restrict by section, year and so on.
        Chunks without any query word are never returned. (BM25Okapi gives a zero or negative
        idf to words found in half of a tiny corpus, so a match is decided by the words, not by
        the score being positive.)"""
        tokens = tokenize(query)
        if self._bm25 is None or not tokens:
            return []
        scores = self._bm25.get_scores(tokens)
        ranked = sorted(range(len(self._chunks)), key=lambda i: scores[i], reverse=True)
        hits = [
            ScoredChunk(chunk=self._chunks[i], score=float(scores[i]))
            for i in ranked
            if self._words[i].intersection(tokens)
            and (predicate is None or predicate(self._chunks[i]))
        ]
        return hits[:k]


class Bm25Provider:
    """Builds a company's index on first use and keeps it until its index_version changes."""

    def __init__(self, store: VectorStore) -> None:
        self._store = store
        self._cache: dict[tuple[str, int], Bm25Index] = {}
        self.builds = 0  # how many indexes were built (tests and logs)

    def get(self, company: str, index_version: int) -> Bm25Index:
        key = (company, index_version)
        if key not in self._cache:
            # an older version of the same company is dead weight
            for stale in [k for k in self._cache if k[0] == company]:
                del self._cache[stale]
            self._cache[key] = Bm25Index(self._store.chunks_of({"company": company}))
            self.builds += 1
        return self._cache[key]
