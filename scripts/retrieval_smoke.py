"""Retrieval smoke test for CI: Hit@5 on a small fixed question set, no LLM, no network.

A synthetic corpus (tests/fixtures/smoke/corpus.json: 3 companies, 48 chunks, 24 questions) is
indexed into a temporary Chroma store with the deterministic hashing embedder and searched with
the hybrid retriever (vector + BM25 + RRF). The run fails when Hit@5 falls more than
`TOLERANCE` below the committed baseline (tests/fixtures/smoke/baseline.json), so a change in
chunk storage, BM25, fusion or filtering that breaks retrieval is caught before the merge.

    uv run python scripts/retrieval_smoke.py            # check against the baseline
    uv run python scripts/retrieval_smoke.py --update   # write the current value as baseline

It tests the retrieval code, not model quality: real embeddings and the reranker are covered by
`make eval`, which needs the downloaded filings and is not run in CI.
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.fakes import HashingEmbedder  # noqa: E402

from filinglens.core.schemas import Chunk  # noqa: E402
from filinglens.evals.metrics import hit_at_k  # noqa: E402
from filinglens.retrieval.bm25_index import Bm25Provider  # noqa: E402
from filinglens.retrieval.retriever import HybridRetriever  # noqa: E402
from filinglens.retrieval.vector_store import ChromaVectorStore  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures" / "smoke"
TOLERANCE = 0.03
K = 5


def run() -> float:
    corpus = json.loads((FIXTURES / "corpus.json").read_text(encoding="utf-8"))
    embedder = HashingEmbedder()
    chunks = [
        Chunk(
            chunk_id=c["chunk_id"],
            text=c["text"],
            company=c["company"],
            doc_id=f"{c['company']}_10-K_2025",
            doc_type="10-K",
            year=2025,
            section=c["section"],
            paragraph=1,
            location=f"{c['section']}:1",
            source_label=f"{c['company']}_10-K_2025, {c['section']}, para 1",
        )
        for c in corpus["chunks"]
    ]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        store = ChromaVectorStore(Path(folder) / "chroma", "smoke__v1")
        store.upsert(chunks, embedder.embed([c.text for c in chunks]))
        companies = sorted({c.company for c in chunks})
        retriever = HybridRetriever(
            store, embedder, Bm25Provider(store), dict.fromkeys(companies, 1)
        )
        hits = []
        for q in corpus["questions"]:
            result = retriever.retrieve(q["question"], company=q["company"], k=K, mode="hybrid")
            ranking = [h.chunk.chunk_id for h in result.chunks]
            hits.append(hit_at_k(ranking, [frozenset(q["gold"])], K))
    return sum(hits) / len(hits)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--update", action="store_true", help="write the current Hit@5 as baseline")
    args = parser.parse_args()
    score = run()
    path = FIXTURES / "baseline.json"
    if args.update:
        path.write_text(json.dumps({"hit_at_5": round(score, 4)}) + "\n", encoding="utf-8")
        print(f"baseline written: Hit@{K} = {score:.4f}")
        return 0
    baseline = json.loads(path.read_text(encoding="utf-8"))["hit_at_5"]
    print(f"Hit@{K} = {score:.4f} (baseline {baseline:.4f}, tolerance {TOLERANCE})")
    if score < baseline - TOLERANCE:
        print("FAIL: retrieval regressed below the baseline.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
