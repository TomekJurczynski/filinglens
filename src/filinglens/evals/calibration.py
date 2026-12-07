"""Judge calibration: the owner rates 30 answers by hand, then judge and human are compared.

Flow (docs/01, section 9.2; target agreement >= 85%):
    1. `filinglens judge-sample <answers.json>`  picks 30 answers (seeded, spread over categories)
    2. `filinglens judge-rate`                   shows one answer at a time; two keypresses each
    3. `filinglens judge-agreement`              compares the ratings with the judges
    4. `filinglens judge-rejudge`                judges the same answers again (after a judge
                                                 prompt change) and compares with the ratings

The human sees the question, the reference answer, the answer and its cited quotes, never the
judge's scores (no anchoring). A human rating of faithfulness is yes/no: "is every claim of the
answer backed by the quotes shown?"; the judge counts as "yes" when its faithfulness is 1.0.
Correctness is compared on the three-level scale, exactly and within one step.
"""

import json
import random
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from filinglens.core.interfaces import LLMClient, Retriever
from filinglens.core.llm import BudgetExceededError, LLMAccountError
from filinglens.core.qa import INSUFFICIENT
from filinglens.evals.dataset import QARecord
from filinglens.evals.evidence import rebuild_evidence
from filinglens.evals.judges import judge_correctness, judge_faithfulness

SAMPLE_SIZE = 30
SEED = 20261207


def pick_sample(
    questions: Sequence[dict[str, Any]],
    *,
    n: int = SAMPLE_SIZE,
    seed: int = SEED,
    exclude: Collection[str] = (),
) -> list[dict[str, Any]]:
    """n answers without errors, spread over the categories as evenly as the data allows.

    Answers whose question id is in `exclude` (rated in an earlier set) are never picked."""
    pool = [
        q
        for q in questions
        if not q["error"] and q["correctness"] is not None and q["question_id"] not in exclude
    ]
    by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for q in sorted(pool, key=lambda q: q["question_id"]):
        by_category[q["category"]].append(q)
    rng = random.Random(seed)
    for rows in by_category.values():
        rng.shuffle(rows)
    chosen: list[dict[str, Any]] = []
    while len(chosen) < min(n, len(pool)):  # round robin over categories
        for category in sorted(by_category):
            if by_category[category] and len(chosen) < n:
                chosen.append(by_category[category].pop())
    return sorted(chosen, key=lambda q: q["question_id"])


def write_jsonl(path: Path, rows: Sequence[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]


def to_scale(key: str) -> float | None:
    """Keypress to a correctness score: 0, 5 (half), 1."""
    return {"0": 0.0, "5": 0.5, "1": 1.0}.get(key)


@dataclass(frozen=True)
class Agreement:
    n: int
    correctness_exact: float
    correctness_within_half: float
    faithfulness: float | None  # None when no rated answer had a faithfulness score
    faithfulness_n: int
    overall: float  # mean of the exact correctness and faithfulness agreement
    disagreements: list[str]


def agreement(ratings: Sequence[dict[str, Any]], judged: Sequence[dict[str, Any]]) -> Agreement:
    """Compare human ratings with the judges' scores of the same questions."""
    by_id = {q["question_id"]: q for q in judged}
    exact = near = 0
    faith_hits = faith_n = 0
    notes: list[str] = []
    rated = [r for r in ratings if r["question_id"] in by_id and r.get("correctness") is not None]
    for r in rated:
        q = by_id[r["question_id"]]
        gap = abs(r["correctness"] - q["correctness"])
        exact += gap == 0
        near += gap <= 0.5
        if gap > 0:
            notes.append(
                f"{r['question_id']} correctness human {r['correctness']} judge {q['correctness']}"
            )
        if r.get("faithful") is not None and q["faithfulness"] is not None:
            same = r["faithful"] == (q["faithfulness"] == 1.0)
            faith_hits += same
            faith_n += 1
            if not same:
                notes.append(
                    f"{r['question_id']} faithfulness human {r['faithful']} "
                    f"judge {q['faithfulness']:.2f}"
                )
    n = len(rated)
    c_exact = exact / n if n else 0.0
    f_agree = faith_hits / faith_n if faith_n else None
    parts = [c_exact] + ([f_agree] if f_agree is not None else [])
    return Agreement(
        n, c_exact, near / n if n else 0.0, f_agree, faith_n, sum(parts) / len(parts), notes
    )


def needs_faithfulness(answer: dict[str, Any]) -> bool:
    """Everything but the bare standard refusal is rated for faithfulness: a refusal written by
    the model may state facts, and facts with no quote are not faithful."""
    return bool(answer["answer"] != INSUFFICIENT)


def attach_evidence(
    rows: Sequence[dict[str, Any]],
    records: Mapping[str, QARecord],
    retriever: Retriever,
    *,
    mode: str,
    k: int,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Give every row the chunks its answer was written from (rows that have them keep them).

    Returns the rows and the ids of the questions whose cited quotes were not all found again in
    the retrieval (the index changed since the run: the evidence is not exactly what the model
    saw)."""
    out: list[dict[str, Any]] = []
    stale: list[str] = []
    for row in rows:
        if row.get("evidence"):
            out.append(row)
            continue
        rebuilt, found = rebuild_evidence(
            records[row["question_id"]], retriever, row["cited"], mode=mode, k=k
        )
        if found < len(row["cited"]):
            stale.append(row["question_id"])
        out.append({**row, "evidence": rebuilt})
    return out, stale


def rejudge(
    sample: Sequence[dict[str, Any]],
    judge: LLMClient,
    stopped: list[str] | None = None,
) -> tuple[list[dict[str, Any]], float]:
    """Judge the stored answers again with the current judge prompts (judge calls only).

    Every row needs its `evidence` (see `attach_evidence`). Returns the answers with new
    `correctness`, `faithfulness` and `interpretations`, and the cost in USD."""
    out: list[dict[str, Any]] = []
    cost = 0.0
    for q in sample:
        try:
            correct = judge_correctness(
                judge, question=q["question"], reference=q["reference"], answer=q["answer"]
            )
            row = {**q, "correctness": correct.score, "correctness_detail": correct.detail}
            cost += correct.cost_usd
            row["faithfulness"], row["faithfulness_detail"], row["interpretations"] = None, "", 0
            if needs_faithfulness(q):
                faithful = judge_faithfulness(
                    judge,
                    question=q["question"],
                    answer=q["answer"],
                    evidence=q["evidence"],
                    facts=q.get("facts", ""),
                )
                row["faithfulness"], row["faithfulness_detail"] = faithful.score, faithful.detail
                row["interpretations"] = faithful.interpretations
                cost += faithful.cost_usd
        except (BudgetExceededError, LLMAccountError) as error:
            # what was judged stays in the cache, so a re-run resumes at no cost
            if stopped is not None:
                stopped.append(f"{type(error).__name__}: {str(error)[:200]}")
            break
        out.append(row)
    return out, cost
