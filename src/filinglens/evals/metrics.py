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
