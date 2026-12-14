"""Gate 1 of stage 7 (ADR 0015): retrieval variants on the dev questions, no LLM, no judge.

One step is run at a time, on top of the configuration adopted so far (--pool, --depth, --blend,
--k; the defaults are today's). The rules are pre-registered in docs/eval-history.md:

    h2  RRF pool before the reranker: 30, 40
    h1  candidate lists (vector and BM25) deeper than 20: 50, 100
    h5  order the pool by a blend of RRF rank and reranker rank (weight 0.3, 0.5), 6 and 8 chunks
    h3  two of a company's slots for each of its two fiscal years, when the question spans two years
    h4  a separate retrieval for each of those (company, year) pairs, the slots split between them

For every variant the script prints the coverage of the gold evidence (mean per question, the
strict test of scripts/evidence_funnel.py), the size of the context, the reranker time and the
verdict of the pass rule. Only answerable dev questions are used; the test split is not touched.

Usage: uv run python -I -X utf8 scripts/retrieval_experiment.py h2 [--pool 15 --depth 20 ...]
"""

import argparse
import os
import statistics
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

from filinglens.api.deps import Deps
from filinglens.config import load_settings
from filinglens.core.schemas import Chunk
from filinglens.core.scoping import scope_function
from filinglens.evals.dataset import QARecord, load_dataset
from filinglens.evals.gold import normalize
from filinglens.retrieval.bm25_index import Bm25Provider
from filinglens.retrieval.reranker import Reranker
from filinglens.retrieval.retriever import HybridRetriever

ROOT = Path(__file__).resolve().parents[1]
RRF_K = 60
MIN_WINS = 5
WIN_RATIO = 1.5
OTHERS_DROP = 0.02
MAX_SECONDS = 1.5
# (needed gain of final coverage, allowed context growth) by final context size
BARS = {6: (0.05, 1.2), 8: (0.08, 1.4)}


@dataclass(frozen=True)
class Config:
    depth: int = 20  # candidates of the vector search and of BM25
    pool: int = 15  # merged candidates handed to the reranker
    blend: float = 0.0  # weight of the RRF rank; 0 = the reranker order alone
    k: int = 6  # chunks per company in the final context
    years: str = ""  # "" = as today, "slots" (H3) or "split" (H4)

    @property
    def label(self) -> str:
        extra = f", years {self.years}" if self.years else ""
        return f"depth {self.depth}, pool {self.pool}, blend {self.blend}, k {self.k}{extra}"


@dataclass(frozen=True)
class Row:
    """One question under one configuration."""

    question_id: str
    group: str
    either: float  # share of gold entries in the vector or BM25 list
    pool: float  # ... in the pool
    final: float  # ... in the final context
    chars: int
    seconds: float  # reranker time of all companies of the question


@dataclass(frozen=True)
class Verdict:
    conditions: dict[str, bool]
    gain: float
    wins: int
    losses: int
    others: float
    context: float
    seconds: float

    @property
    def passed(self) -> bool:
        return all(self.conditions.values())


def mean_final(rows: Sequence[Row]) -> float:
    return statistics.mean(r.final for r in rows)


def gate(reference: Sequence[Row], new: Sequence[Row], today: Sequence[Row], *, k: int) -> Verdict:
    """`reference` is the configuration adopted so far, `today` the released one (context size)."""
    need_gain, max_context = BARS[k]
    before = {r.question_id: r for r in reference}
    wins = sum(r.final > before[r.question_id].final for r in new)
    losses = sum(r.final < before[r.question_id].final for r in new)
    gain = mean_final(new) - mean_final(reference)
    others_new = [r for r in new if r.group == "others"]
    others = (
        mean_final(others_new) - mean_final([before[r.question_id] for r in others_new])
        if others_new
        else 0.0
    )
    context = sum(r.chars for r in new) / sum(r.chars for r in today)
    seconds = statistics.median(r.seconds for r in new)
    conditions = {
        "gain": round(gain, 6) >= need_gain,
        "wins": wins >= MIN_WINS and wins >= WIN_RATIO * losses,
        "others": round(others, 6) >= -OTHERS_DROP,
        "context": round(context, 6) <= max_context,
        "time": seconds <= MAX_SECONDS,
    }
    return Verdict(conditions, gain, wins, losses, others, context, seconds)


def blend(pool: Sequence[str], reranked: Sequence[str], weight: float, k: int) -> list[str]:
    """H5: score = weight / (60 + RRF rank) + (1 - weight) / (60 + reranker rank)."""
    rrf = {cid: i for i, cid in enumerate(pool, 1)}
    ce = {cid: i for i, cid in enumerate(reranked, 1)}
    order = sorted(
        pool, key=lambda c: (-(weight / (RRF_K + rrf[c]) + (1 - weight) / (RRF_K + ce[c])), rrf[c])
    )
    return order[:k]


def year_slots(
    ranked: Sequence[tuple[str, int]], years: Sequence[int], *, minimum: int, k: int
) -> list[str]:
    """H3: `ranked` is (chunk id, fiscal year) best first. The best `minimum` of each year are taken
    first, the rest of the `k` slots go to the best remaining; the ranked order is kept."""
    taken: set[str] = set()
    for year in years:
        taken.update([cid for cid, y in ranked if y == year][: min(minimum, k // len(years))])
    for cid, _ in ranked:
        if len(taken) >= k:
            break
        taken.add(cid)
    return [cid for cid, _ in ranked if cid in taken]


class TimedReranker:
    def __init__(self, inner: Reranker) -> None:
        self.inner = inner
        self.seconds = 0.0

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        start = time.perf_counter()
        scores = self.inner.score(query, texts)
        self.seconds += time.perf_counter() - start
        return scores


def variants(step: str, base: Config) -> list[Config]:
    def change(**kw: object) -> Config:
        return Config(**{**base.__dict__, **kw})  # type: ignore[arg-type]

    if step == "h2":
        return [change(pool=30), change(pool=40)]
    if step == "h1":
        return [change(depth=50), change(depth=100)]
    if step == "h3":
        return [change(years="slots")]
    if step == "h4":
        return [change(years="split")]
    return [change(blend=w, k=k) for k in (6, 8) for w in (0.3, 0.5)]


class Experiment:
    def __init__(self) -> None:
        settings = load_settings()
        self.deps = Deps(settings)
        manifest = self.deps.manifest()
        assert manifest is not None, "no index"
        self.manifest = manifest
        self.store = self.deps.store(manifest)
        self.bm25 = Bm25Provider(self.store)
        self.timed = TimedReranker(self.deps.reranker)
        self.rrf_k = settings.rrf_k
        indexed = sorted(manifest.companies)
        self.scope = scope_function(
            indexed,
            {c: [y for y, _ in self.deps.periods_of(manifest, c)] for c in indexed},
            per_document=False,
        )
        self.year_scope = scope_function(
            indexed,
            {c: [y for y, _ in self.deps.periods_of(manifest, c)] for c in indexed},
            per_document=True,
        )
        self.records: list[QARecord] = [
            r
            for r in load_dataset(ROOT / "evals" / "datasets" / "qa_v1.jsonl")
            if r.split == "dev" and r.answerable
        ]
        self.timed.score("warm up", ["warm up"])

    def run(self, config: Config) -> list[Row]:
        retriever = HybridRetriever(
            self.store,
            self.deps.embedder,
            self.bm25,
            {n: e.index_version for n, e in self.manifest.companies.items()},
            rrf_k=self.rrf_k,
            top_k_vector=config.depth,
            top_k_bm25=config.depth,
            reranker=self.timed,
            rerank_candidates=config.pool,
        )
        rows = []
        for record in self.records:
            self.timed.seconds = 0.0
            either: list[Chunk] = []
            pool: list[Chunk] = []
            final: list[Chunk] = []
            scoped = self.year_scope(record.question)
            for company in dict.fromkeys(c for c, _ in self.scope(record.question)):
                years = sorted({y for c, y in scoped if c == company and y is not None})
                if config.years == "split" and len(years) >= 2:
                    searches = [(y, config.k // len(years)) for y in years]
                else:
                    searches = [(None, config.k)]
                for year, size in searches:
                    stages = retriever.stages(record.question, company=company, k=size, year=year)
                    either += [h.chunk for h in stages.vector + stages.lexical]
                    pool += [h.chunk for h in stages.pool]
                    by_id = {h.chunk.chunk_id: h.chunk for h in stages.pool}
                    order = blend(
                        [h.chunk.chunk_id for h in stages.pool],
                        [h.chunk.chunk_id for h in stages.reranked],
                        config.blend,
                        len(by_id),
                    )
                    if config.years == "slots" and len(years) >= 2:
                        ranked = [(c, by_id[c].year) for c in order]
                        final += [by_id[c] for c in year_slots(ranked, years, minimum=2, k=size)]
                    else:
                        final += [by_id[c] for c in order[:size]]
            group = record.category if record.category in ("multi_hop", "comparison") else "others"
            rows.append(
                Row(
                    record.id,
                    group,
                    coverage(record, either),
                    coverage(record, pool),
                    coverage(record, final),
                    sum(len(c.text) for c in final),
                    self.timed.seconds,
                )
            )
        return rows


def coverage(record: QARecord, chunks: Sequence[Chunk]) -> float:
    texts: dict[str, list[str]] = {}
    for chunk in chunks:
        texts.setdefault(chunk.doc_id, []).append(normalize(chunk.text))
    found = [
        any(normalize(e.quote) in t for t in texts.get(e.doc_id, [])) for e in record.gold_evidence
    ]
    return sum(found) / len(found)


def table(name: str, rows: Sequence[Row], today: Sequence[Row], verdict: Verdict | None) -> str:
    cells = [
        f"{statistics.mean(r.either for r in rows):.3f}",
        f"{statistics.mean(r.pool for r in rows):.3f}",
        f"{mean_final(rows):.3f}",
    ]
    for group in ("multi_hop", "comparison", "others"):
        cells.append(f"{mean_final([r for r in rows if r.group == group]):.3f}")
    context = sum(r.chars for r in rows) / sum(r.chars for r in today)
    cells += [f"{context:.2f}x", f"{statistics.median(r.seconds for r in rows):.2f}"]
    if verdict is None:
        cells += ["-", "reference"]
    else:
        failed = [n for n, ok in verdict.conditions.items() if not ok]
        cells.append(f"{verdict.wins} / {verdict.losses}")
        cells.append("pass" if verdict.passed else f"fail ({', '.join(failed)})")
    return f"| {name} | " + " | ".join(cells) + " |"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["h2", "h1", "h5", "h3", "h4"])
    parser.add_argument("--depth", type=int, default=20)
    parser.add_argument("--pool", type=int, default=15)
    parser.add_argument("--blend", type=float, default=0.0)
    parser.add_argument("--k", type=int, default=6)
    args = parser.parse_args()
    reference = Config(args.depth, args.pool, args.blend, args.k)

    experiment = Experiment()
    today = experiment.run(Config())
    base = today if reference == Config() else experiment.run(reference)
    print(
        "| configuration | either list | pool | final | multi_hop | comparison | others "
        "| context | rerank s | wins / losses | gate |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    print(table(f"today ({Config().label})", today, today, None))
    if reference != Config():
        print(table(f"reference ({reference.label})", base, today, None))
    for config in variants(args.step, reference):
        rows = experiment.run(config)
        print(table(config.label, rows, today, gate(base, rows, today, k=config.k)))


if __name__ == "__main__":
    main()
