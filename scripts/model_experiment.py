"""The free hypotheses of stage 7 (H8 query instruction, H6 embedding model, H7 reranker).

Retrieval only: no LLM, no judge. The rules are pre-registered in docs/eval-history.md. The
reference is the configuration of the survivors so far (--prefix, --embed, --reranker; the
defaults are today's); the step changes one of the three.

The index is read from DATA_DIR, which must be a copy (opening a Chroma index rewrites its
database). Indexes of other embedding models are built from the same chunks in --work.

Usage: DATA_DIR=<copy> uv run python -I -X utf8 scripts/model_experiment.py h8 --work <dir>
"""

import argparse
import json
import os
import statistics
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

from filinglens.api.deps import Deps
from filinglens.config import load_settings
from filinglens.core.schemas import Chunk
from filinglens.core.scoping import scope_function
from filinglens.evals.dataset import QARecord, load_dataset
from filinglens.ingestion.embeddings import Embedder, SentenceTransformerEmbedder
from filinglens.retrieval.bm25_index import Bm25Provider
from filinglens.retrieval.reranker import CrossEncoderReranker
from filinglens.retrieval.retriever import HybridRetriever
from filinglens.retrieval.vector_store import ChromaVectorStore

sys.path.insert(0, str(Path(__file__).resolve().parent))

from relevance_distribution import OFF_TOPIC
from retrieval_experiment import Config, Row, TimedReranker, Verdict, coverage, gate

ROOT = Path(__file__).resolve().parents[1]
QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "
THRESHOLD = 0.63
CANDIDATE = Config(blend=0.3, k=8)

# name -> (model, pinned commit); "small" and "l6" are the defaults of config.py
EMBEDDERS = {
    "base": ("BAAI/bge-base-en-v1.5", "a5beb1e3e68b9ab74eb54cfd186867f64f240e1a"),
    "large": ("BAAI/bge-large-en-v1.5", "d4aa6901d3a41ba39fb536a557fa166f842b0e09"),
}
RERANKERS = {
    "l12": ("cross-encoder/ms-marco-MiniLM-L-12-v2", "7b0235231ca2674cb8ca8f022859a6eba2b1c968"),
}


@dataclass(frozen=True)
class Setup:
    embed: str = "small"
    prefix: bool = False
    reranker: str = "l6"

    @property
    def label(self) -> str:
        return f"{self.embed}{'+instruction' if self.prefix else ''}, {self.reranker}"


class InstructedEmbedder:
    """Puts the query instruction in front. Only the retriever gets this, never ingestion."""

    def __init__(self, inner: Embedder) -> None:
        self.inner = inner
        self.model_name = inner.model_name
        self.revision = inner.revision

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return self.inner.embed([QUERY_INSTRUCTION + t for t in texts])


def relevance_threshold(off_topic: Sequence[float], answerable: Sequence[float]) -> float | None:
    """The rule registered for the context prefix: keep 0.63 if it separates the groups, else the
    midpoint of the gap; None when the groups overlap."""
    top, bottom = max(off_topic), min(answerable)
    if top < THRESHOLD <= bottom:
        return THRESHOLD
    return round((top + bottom) / 2, 2) if top < bottom else None


@dataclass(frozen=True)
class Stages:
    """Coverage of one question at each stage of the funnel."""

    row: Row  # either / pool / context, as the gate reads it
    vector: float
    lexical: float
    reranked: float  # the reranker's top k, before any blend
    best: float  # best vector cosine over the companies


class Lab:
    def __init__(self, work: Path) -> None:
        self.settings = load_settings()
        assert not self.settings.data_dir.resolve().is_relative_to(ROOT / "data"), (
            "point DATA_DIR at a copy of the index"
        )
        self.work = work
        deps = Deps(self.settings)
        manifest = deps.manifest()
        assert manifest is not None, "no index"
        self.manifest = manifest
        self.source = deps.store(manifest)
        self.bm25 = Bm25Provider(self.source)
        indexed = sorted(manifest.companies)
        self.companies = indexed
        self.scope = scope_function(
            indexed,
            {c: [y for y, _ in deps.periods_of(manifest, c)] for c in indexed},
            per_document=False,
        )
        self.dev = [
            r for r in load_dataset(ROOT / "evals" / "datasets" / "qa_v1.jsonl") if r.split == "dev"
        ]
        self.records = [r for r in self.dev if r.answerable]
        self._embedders: dict[str, Embedder] = {"small": deps.embedder}
        self._stores = {"small": self.source}
        self._rerankers = {"l6": TimedReranker(deps.reranker)}
        self.build_seconds: dict[str, float] = {}

    def embedder(self, name: str) -> Embedder:
        if name not in self._embedders:
            self._embedders[name] = SentenceTransformerEmbedder(
                *EMBEDDERS[name], self.settings.embed_batch_size
            )
        return self._embedders[name]

    def store(self, name: str) -> object:
        if name not in self._stores:
            store = ChromaVectorStore(self.work / f"emb-{name}", self.manifest.collection)
            if store.count() != self.source.count():  # type: ignore[attr-defined]
                chunks: list[Chunk] = [
                    c
                    for company in self.companies
                    for c in self.source.chunks_of({"company": company})  # type: ignore[attr-defined]
                ]
                start = time.perf_counter()
                store.upsert(chunks, self.embedder(name).embed([c.text for c in chunks]))
                self.build_seconds[name] = time.perf_counter() - start
            assert store.count() == self.source.count()  # type: ignore[attr-defined]
            self._stores[name] = store
        return self._stores[name]

    def reranker(self, name: str) -> TimedReranker:
        if name not in self._rerankers:
            self._rerankers[name] = TimedReranker(CrossEncoderReranker(*RERANKERS[name]))
        return self._rerankers[name]

    def retriever(self, setup: Setup, blend: float) -> HybridRetriever:
        embedder = self.embedder(setup.embed)
        return HybridRetriever(
            self.store(setup.embed),  # type: ignore[arg-type]
            InstructedEmbedder(embedder) if setup.prefix else embedder,
            self.bm25,
            {n: e.index_version for n, e in self.manifest.companies.items()},
            rrf_k=self.settings.rrf_k,
            reranker=self.reranker(setup.reranker),
            rerank_blend=blend,
        )

    def run(self, setup: Setup, config: Config) -> list[Stages]:
        retriever = self.retriever(setup, config.blend)
        timed = self.reranker(setup.reranker)
        timed.score("warm up", ["warm up"])
        out = []
        for record in self.records:
            timed.seconds = 0.0
            lists: dict[str, list[Chunk]] = {
                n: [] for n in ("vector", "lexical", "pool", "reranked", "final")
            }
            best = 0.0
            for company in dict.fromkeys(c for c, _ in self.scope(record.question)):
                stages = retriever.stages(record.question, company=company, k=config.k)
                lists["vector"] += [h.chunk for h in stages.vector]
                lists["lexical"] += [h.chunk for h in stages.lexical]
                lists["pool"] += [h.chunk for h in stages.pool]
                lists["reranked"] += [h.chunk for h in stages.reranked[: config.k]]
                lists["final"] += [h.chunk for h in stages.final]
                best = max(best, stages.best_vector_score)
            out.append(self._measure(record, lists, best, timed.seconds))
        return out

    def _measure(
        self, record: QARecord, lists: dict[str, list[Chunk]], best: float, seconds: float
    ) -> Stages:
        group = record.category if record.category in ("multi_hop", "comparison") else "others"
        row = Row(
            record.id,
            group,
            coverage(record, lists["vector"] + lists["lexical"]),
            coverage(record, lists["pool"]),
            coverage(record, lists["final"]),
            sum(len(c.text) for c in lists["final"]),
            seconds,
        )
        return Stages(
            row,
            coverage(record, lists["vector"]),
            coverage(record, lists["lexical"]),
            coverage(record, lists["reranked"]),
            best,
        )

    def best_cosine(self, setup: Setup, question: str, companies: Sequence[str]) -> float:
        retriever = self.retriever(setup, 0.0)
        return max(
            retriever.retrieve(question, company=c, k=1, mode="vector").best_vector_score
            for c in (companies or self.companies)
        )

    def relevance(self, setup: Setup, answerable: Sequence[float]) -> dict[str, object]:
        off = [self.best_cosine(setup, q, c) for q, c in OFF_TOPIC]
        unanswerable = [
            self.best_cosine(setup, r.question, r.companies) for r in self.dev if not r.answerable
        ]
        return {
            "off_topic_max": max(off),
            "answerable_min": min(answerable),
            "answerable_median": statistics.median(answerable),
            "unanswerable_min": min(unanswerable),
            "answerable_below_063": sum(x < THRESHOLD for x in answerable),
            "off_topic_at_or_above_063": sum(x >= THRESHOLD for x in off),
            "threshold": relevance_threshold(off, answerable),
        }


def line(name: str, result: list[Stages], today: list[Stages], verdict: Verdict | None) -> str:
    rows = [s.row for s in result]

    def mean(values: Sequence[float]) -> str:
        return f"{statistics.mean(values):.3f}"

    cells = [
        mean([s.vector for s in result]),
        mean([s.lexical for s in result]),
        mean([r.pool for r in rows]),
        mean([s.reranked for s in result]),
        mean([r.final for r in rows]),
    ]
    cells += [
        mean([r.final for r in rows if r.group == g]) for g in ("multi_hop", "comparison", "others")
    ]
    cells.append(f"{sum(r.chars for r in rows) / sum(s.row.chars for s in today):.2f}x")
    cells.append(f"{statistics.median(r.seconds for r in rows):.2f}")
    if verdict is None:
        cells += ["-", "-"]
    else:
        failed = [n for n, ok in verdict.conditions.items() if not ok]
        cells.append(f"{verdict.wins} / {verdict.losses}")
        cells.append("pass" if verdict.passed else f"fail ({', '.join(failed)})")
    return f"| {name} | " + " | ".join(cells) + " |"


def change(reference: Setup, step: str) -> Setup:
    if step == "h8":
        return replace(reference, prefix=True)
    if step == "h6":
        return replace(reference, embed="base")
    if step == "h6-large":
        return replace(reference, embed="large")
    return replace(reference, reranker="l12")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["h8", "h6", "h6-large", "h7"])
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--prefix", action="store_true")
    parser.add_argument("--embed", default="small", choices=["small", "base", "large"])
    parser.add_argument("--reranker", default="l6", choices=["l6", "l12"])
    args = parser.parse_args()
    reference = Setup(args.embed, args.prefix, args.reranker)
    new = change(reference, args.step)

    lab = Lab(args.work)
    today = lab.run(Setup(), Config())
    setups = [reference, new]
    if args.step.startswith("h6"):  # the other instruction setting is reported, not judged
        setups.append(replace(new, prefix=not new.prefix))
    print(
        "| configuration | vector | BM25 | pool | reranked | context | multi_hop | comparison "
        "| others | size | rerank s | wins / losses | gate |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    print(line("today", today, today, None))
    results = {s: lab.run(s, Config()) for s in setups}
    base_rows = [s.row for s in results[reference]]
    for setup in setups:
        verdict = None
        if setup != reference:
            verdict = gate(base_rows, [s.row for s in results[setup]], [s.row for s in today], k=6)
        print(line(setup.label, results[setup], today, verdict))
    for setup in setups:
        stacked = lab.run(setup, CANDIDATE)
        print(line(f"candidate + {setup.label}", stacked, today, None))

    print()
    relevance = {s.label: lab.relevance(s, [x.best for x in results[s]]) for s in setups}
    print(json.dumps(relevance, indent=1))
    for name, seconds in lab.build_seconds.items():
        print(f"index of {name} built in {seconds:.0f} s")


if __name__ == "__main__":
    main()
