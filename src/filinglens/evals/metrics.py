"""Retrieval metrics: Hit@k, MRR, Recall@k and Precision@k, and how they are aggregated.

The ground truth of a question is a list of EVIDENCE entries. Each entry is a quote, and its
`gold set` is the set of ids of all chunks that contain the quote (see `gold.py`): finding any
chunk of the set means the evidence was found. A ranking is a list of chunk ids, best first.

    gold sets  G1 = {a, b}   G2 = {c}         ranking R = [x, a, y, c, z]

    Hit@2       1      some gold chunk (a) is among x, a
    MRR         1/2    the first gold chunk (a) is at position 2
    Recall@2    1/2    evidence 1 is found (a), evidence 2 is not (c is at position 4)
    Recall@4    1      both found
    Precision@4 2/4    a and c are gold, x and y are not

Questions that compare companies or years are scored per document group: the evidence is grouped
by document, each document is searched on its own, and the question score is the mean over its
groups. That way a strong ranking for one company cannot hide a miss for the other.
"""

import math
import random
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from statistics import fmean

GoldSet = frozenset[str]  # ids of all chunks that contain one quote


def _dedupe(ranking: Sequence[str]) -> list[str]:
    """A chunk counts once, at its first position."""
    return list(dict.fromkeys(ranking))


def _check_k(k: int) -> None:
    if k <= 0:
        raise ValueError("k must be positive")


def hit_at_k(ranking: Sequence[str], evidence: Sequence[GoldSet], k: int) -> float:
    """1.0 if any chunk of any gold set is in the top k, else 0.0."""
    _check_k(k)
    top = set(_dedupe(ranking)[:k])
    return 1.0 if any(top & gold for gold in evidence) else 0.0


def reciprocal_rank(ranking: Sequence[str], evidence: Sequence[GoldSet]) -> float:
    """1 / position of the first gold chunk in the whole ranking (positions start at 1); 0.0
    when the ranking holds none."""
    relevant = set().union(*evidence) if evidence else set()
    for position, chunk_id in enumerate(_dedupe(ranking), start=1):
        if chunk_id in relevant:
            return 1.0 / position
    return 0.0


def recall_at_k(ranking: Sequence[str], evidence: Sequence[GoldSet], k: int) -> float:
    """Share of the evidence entries with at least one of their chunks in the top k. It counts
    entries, not chunks: one quote that lies in two overlapping chunks is still one piece of
    evidence, and finding both chunks adds nothing."""
    _check_k(k)
    if not evidence:
        raise ValueError("recall needs at least one evidence entry")
    top = set(_dedupe(ranking)[:k])
    return sum(1 for gold in evidence if top & gold) / len(evidence)


def precision_at_k(ranking: Sequence[str], evidence: Sequence[GoldSet], k: int) -> float:
    """Share of the k result slots that hold a gold chunk (any evidence). A ranking shorter
    than k leaves its missing slots empty, which counts against it. With one or two gold chunks
    per question the best possible value is far below 1, so compare runs, not the absolute value."""
    _check_k(k)
    relevant = set().union(*evidence) if evidence else set()
    return sum(1 for c in _dedupe(ranking)[:k] if c in relevant) / k


# --- one question: mean over document groups ------------------------------------------------

KS = (1, 3, 5, 6, 10)  # cut-offs reported; production answers use the top 6


@dataclass(frozen=True)
class Scores:
    """All metrics of one ranking or one question, keyed like `hit@5`, `recall@10`, `mrr`."""

    values: Mapping[str, float]

    def __getitem__(self, name: str) -> float:
        return self.values[name]


def score_ranking(
    ranking: Sequence[str], evidence: Sequence[GoldSet], ks: Sequence[int] = KS
) -> Scores:
    values: dict[str, float] = {"mrr": reciprocal_rank(ranking, evidence)}
    for k in ks:
        values[f"hit@{k}"] = hit_at_k(ranking, evidence, k)
        values[f"recall@{k}"] = recall_at_k(ranking, evidence, k)
        values[f"precision@{k}"] = precision_at_k(ranking, evidence, k)
    return Scores(values)


def score_question(
    rankings: Mapping[str, Sequence[str]],
    evidence_by_doc: Mapping[str, Sequence[GoldSet]],
    ks: Sequence[int] = KS,
) -> tuple[Scores, dict[str, Scores]]:
    """Score a question: each document group on its own ranking and its own evidence, then the
    mean over the groups. Returns the question scores and the scores of every group."""
    if not evidence_by_doc:
        raise ValueError("a question without evidence has no retrieval score")
    groups = {
        doc_id: score_ranking(rankings.get(doc_id, []), evidence, ks)
        for doc_id, evidence in evidence_by_doc.items()
    }
    names = next(iter(groups.values())).values.keys()
    mean = {name: fmean(g[name] for g in groups.values()) for name in names}
    return Scores(mean), groups


# --- many questions: aggregates --------------------------------------------------------------


@dataclass(frozen=True)
class QuestionResult:
    question_id: str
    category: str
    author: str
    scores: Scores
    groups: Mapping[str, Scores] = field(default_factory=dict)


@dataclass(frozen=True)
class Aggregate:
    n: int
    means: Mapping[str, float]


def _mean_of(results: Sequence[QuestionResult]) -> Aggregate:
    if not results:
        return Aggregate(0, {})
    names = results[0].scores.values.keys()
    return Aggregate(len(results), {m: fmean(r.scores[m] for r in results) for m in names})


def aggregate(results: Sequence[QuestionResult]) -> dict[str, dict[str, Aggregate]]:
    """Mean of every metric over questions (each question counts the same): overall, per
    category and per author, always with the number of questions `n`."""
    by_category: dict[str, list[QuestionResult]] = defaultdict(list)
    by_author: dict[str, list[QuestionResult]] = defaultdict(list)
    for r in results:
        by_category[r.category].append(r)
        by_author[r.author].append(r)
    return {
        "overall": {"all": _mean_of(results)},
        "category": {c: _mean_of(rs) for c, rs in sorted(by_category.items())},
        "author": {a: _mean_of(rs) for a, rs in sorted(by_author.items())},
    }


def standard_error(values: Sequence[float]) -> float:
    """Standard error of a mean of per-question values (0.0 for fewer than two values)."""
    if len(values) < 2:
        return 0.0
    mean = fmean(values)
    variance = sum((v - mean) ** 2 for v in values) / (len(values) - 1)
    return math.sqrt(variance / len(values))


# --- intervals: how far a number from 20 questions can be trusted ----------------------------

BOOTSTRAP_SEED = 20261209  # fixed: the same values give the same interval on every run
BOOTSTRAP_RESAMPLES = 10_000


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for a share of `successes` out of `n` yes/no questions.

    Unlike the textbook "p +- z*se" it stays inside [0, 1] and does not shrink to a point when
    every question succeeded (20 of 20 is still only "at least about 0.84"). That is why it is
    used for shares of a small test split. With no data it says nothing: (0, 1)."""
    if not 0 <= successes <= n:
        raise ValueError("successes must be between 0 and n")
    if n == 0:
        return 0.0, 1.0
    p = successes / n
    denominator = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denominator
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return max(0.0, centre - half), min(1.0, centre + half)


def bootstrap_mean_interval(
    values: Sequence[float],
    *,
    level: float = 0.95,
    resamples: int = BOOTSTRAP_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
) -> tuple[float, float]:
    """Percentile bootstrap interval of the mean of per-question scores: draw `n` questions with
    replacement `resamples` times, take the mean of each draw, and cut the tails. The questions
    are the unit, so a question with several documents counts once."""
    if not values:
        raise ValueError("an interval needs at least one value")
    rng = random.Random(seed)
    n = len(values)
    means = sorted(fmean(rng.choices(values, k=n)) for _ in range(resamples))
    tail = (1 - level) / 2
    return means[int(tail * resamples)], means[min(resamples - 1, int((1 - tail) * resamples))]


def confidence_interval(values: Sequence[float]) -> tuple[float, float] | None:
    """The interval of the mean of `values`: Wilson when every value is 0 or 1 (a share),
    bootstrap otherwise (a mean of fractions). None when there are no values."""
    if not values:
        return None
    if all(v in (0.0, 1.0) for v in values):
        return wilson_interval(round(sum(values)), len(values))
    return bootstrap_mean_interval(values)
