"""Reciprocal Rank Fusion: merges ranked lists that use incomparable scores.

    score(chunk) = sum over the lists that contain it of 1 / (k + rank)      rank starts at 1

Only the position in each list counts, never the raw score: a cosine similarity and a BM25
score cannot be compared, but "second in the vector list, first in the BM25 list" can.
"""

import math
from collections import defaultdict
from collections.abc import Sequence

from filinglens.core.schemas import Chunk, ScoredChunk


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[ScoredChunk]], k: int = 60
) -> list[ScoredChunk]:
    """Fuse ranked lists (best first) into one list of chunks, best first.

    - Chunks are identified by `chunk_id`, not by their text: one chunk found by two lists
      appears once, while two different chunks with identical text (a repeated footer on two
      pages) stay separate, each with its own source for a citation.
    - If a list contains the same chunk twice, only its best rank counts.
    - The returned `score` is the fused score. Ties are broken by (1) the number of lists that
      found the chunk, (2) its best rank in any list, (3) `chunk_id`, so the order is the same
      on every run and does not depend on the order in which the lists are passed.
    """
    if k <= 0:
        raise ValueError("k must be positive")
    contributions: dict[str, list[float]] = defaultdict(list)
    best_rank: dict[str, int] = {}
    chunks: dict[str, Chunk] = {}
    for ranking in rankings:
        seen: set[str] = set()
        for rank, hit in enumerate(ranking, start=1):
            chunk_id = hit.chunk.chunk_id
            if chunk_id in seen:
                continue
            seen.add(chunk_id)
            contributions[chunk_id].append(1.0 / (k + rank))
            best_rank[chunk_id] = min(best_rank.get(chunk_id, rank), rank)
            chunks.setdefault(chunk_id, hit.chunk)
    # math.fsum sums exactly, so the score does not depend on the order of the lists
    fused = {cid: math.fsum(parts) for cid, parts in contributions.items()}
    order = sorted(
        fused, key=lambda cid: (-fused[cid], -len(contributions[cid]), best_rank[cid], cid)
    )
    return [ScoredChunk(chunk=chunks[cid], score=fused[cid]) for cid in order]


def blend_ranks(
    pool: Sequence[str], reranked: Sequence[str], weight: float, k: int = 60
) -> list[str]:
    """Order chunk ids by a blend of their RRF rank and their reranker rank (ADR 0015, H5):

        score = weight / (k + RRF rank) + (1 - weight) / (k + reranker rank)

    `pool` is in RRF order, `reranked` is the same ids in the cross-encoder's order. Weight 0
    gives the reranker order, weight 1 the RRF order; equal scores keep the RRF order.
    """
    rrf = {cid: rank for rank, cid in enumerate(pool, start=1)}
    ce = {cid: rank for rank, cid in enumerate(reranked, start=1)}
    return sorted(
        pool, key=lambda c: (-(weight / (k + rrf[c]) + (1 - weight) / (k + ce[c])), rrf[c])
    )
