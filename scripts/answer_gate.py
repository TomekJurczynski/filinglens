"""The pre-registered acceptance rule for a paid answer run (docs/eval-history.md).

Compares two saved result files of `eval-answers` (the reference is the released rung 1) on the
same questions. Nothing is called; the verdict is computed from the files. Used for gate 2 on dev
and for the held-out comparison. The rule, applied exactly as registered:

    paired wins >= 1.5 x losses
    binary faithfulness not lower than the reference by more than 3 percentage points
    wrongly refused answerable questions (count) at most 1 more than the reference
    missed refusals (count) at most 1 more than the reference
    generator cost per question at most 2 x the reference's

Only counts, ids and aggregates are printed, never a question or an answer.

Usage: uv run python -I -X utf8 scripts/answer_gate.py REFERENCE.json NEW.json
"""

import json
import statistics
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

WIN_RATIO = 1.5
MAX_FAITHFULNESS_DROP = 0.03  # percentage points, as a share
MAX_EXTRA_REFUSAL_ERRORS = 1  # false refusals and missed refusals, each, in questions
MAX_COST_RATIO = 2.0

Questions = Sequence[dict[str, Any]]


@dataclass(frozen=True)
class Verdict:
    conditions: dict[str, bool]
    wins: int
    losses: int
    correctness: tuple[float, float]  # (reference, new)
    binary_faithfulness: tuple[float, float]
    false_refusals: tuple[int, int]  # answerable questions refused, counts
    missed_refusals: tuple[int, int]  # unanswerable questions answered, counts
    cost: tuple[float, float]  # generator USD per question

    @property
    def passed(self) -> bool:
        return all(self.conditions.values())


def _share(flags: Sequence[bool]) -> float:
    return sum(flags) / len(flags)


def _summary(rows: Questions) -> tuple[float, float, int, int, float]:
    judged = [r["faithfulness"] == 1.0 for r in rows if r["faithfulness"] is not None]
    return (
        statistics.mean(r["correctness"] for r in rows),
        _share(judged),
        sum(r["refused"] for r in rows if r["answerable"]),
        sum(not r["refused"] for r in rows if not r["answerable"]),
        statistics.mean(r["generator_cost"] for r in rows),
    )


def answer_gate(reference: Questions, new: Questions) -> Verdict:
    before = {r["question_id"]: r for r in reference}
    after = {r["question_id"]: r for r in new}
    broken = sorted(
        (before.keys() ^ after.keys())
        | {q for q, r in {**before, **after}.items() if r["error"] or r["correctness"] is None}
        | {q for q, r in before.items() if r["error"] or r["correctness"] is None}
    )
    if broken:
        raise ValueError(f"no verdict for an incomplete run; missing or failed: {broken[:5]}")
    wins = sum(after[q]["correctness"] > r["correctness"] for q, r in before.items())
    losses = sum(after[q]["correctness"] < r["correctness"] for q, r in before.items())
    old, fresh = _summary(list(before.values())), _summary(list(after.values()))
    pairs = list(zip(old, fresh, strict=True))
    conditions = {
        "wins": wins >= WIN_RATIO * losses,
        "faithfulness": round(fresh[1] - old[1], 6) >= -MAX_FAITHFULNESS_DROP,
        "false_refusals": fresh[2] - old[2] <= MAX_EXTRA_REFUSAL_ERRORS,
        "missed_refusals": fresh[3] - old[3] <= MAX_EXTRA_REFUSAL_ERRORS,
        "cost": round(fresh[4] / old[4], 6) <= MAX_COST_RATIO,
    }
    return Verdict(conditions, wins, losses, pairs[0], pairs[1], pairs[2], pairs[3], pairs[4])


def intervals(reference: Questions, new: Questions) -> dict[str, tuple[float, float]]:
    """95% intervals, reported and never gating: Wilson for shares, the seeded bootstrap of
    `filinglens.evals.metrics` for the paired difference in correctness."""
    from filinglens.evals.metrics import bootstrap_mean_interval, wilson_interval

    before = {r["question_id"]: r for r in reference}
    after = {r["question_id"]: r for r in new}
    ids = sorted(before)

    def faithful(rows: Questions) -> tuple[int, int]:
        judged = [r["faithfulness"] == 1.0 for r in rows if r["faithfulness"] is not None]
        return sum(judged), len(judged)

    out = {
        "paired correctness difference": bootstrap_mean_interval(
            [after[q]["correctness"] - before[q]["correctness"] for q in ids]
        ),
        "binary faithfulness, reference": wilson_interval(*faithful(reference)),
        "binary faithfulness, new": wilson_interval(*faithful(new)),
    }
    both = [
        q
        for q in ids
        if before[q]["faithfulness"] is not None and after[q]["faithfulness"] is not None
    ]
    if both:
        out["binary faithfulness, answered in both: reference"] = wilson_interval(
            sum(before[q]["faithfulness"] == 1.0 for q in both), len(both)
        )
        out["binary faithfulness, answered in both: new"] = wilson_interval(
            sum(after[q]["faithfulness"] == 1.0 for q in both), len(both)
        )
    for label, flag in (("false refusals", True), ("missed refusals", False)):
        for system, source in (("reference", reference), ("new", new)):
            group = [r for r in source if r["answerable"] == flag]
            count = sum(r["refused"] if flag else not r["refused"] for r in group)
            out[f"{label} / {len(group)}, {system}"] = wilson_interval(count, len(group))
    return out


def main() -> None:
    reference, new = (
        json.loads(Path(p).read_text(encoding="utf-8"))["questions"] for p in sys.argv[1:3]
    )
    v = answer_gate(reference, new)
    ties = len(reference) - v.wins - v.losses
    print(f"paired correctness: {v.wins} wins, {v.losses} losses, {ties} ties")
    if v.wins == 0 and v.losses == 0:
        print("NOTE: no decided pair; the rule holds literally, read it with care")
    for name, (a, b) in (
        ("correctness", v.correctness),
        ("binary faithfulness", v.binary_faithfulness),
        ("generator USD / question", v.cost),
    ):
        print(f"{name}: {a:.5f} -> {b:.5f}")
    print(f"false refusals (count): {v.false_refusals[0]} -> {v.false_refusals[1]}")
    print(f"missed refusals (count): {v.missed_refusals[0]} -> {v.missed_refusals[1]}")
    print("95% intervals (Wilson for shares, bootstrap for the paired difference):")
    for name, (low, high) in intervals(reference, new).items():
        print(f"  {name}: [{low:.3f}, {high:.3f}]")
    for name, ok in v.conditions.items():
        print(f"{'ok  ' if ok else 'FAIL'} {name}")
    print("PASS" if v.passed else "FAIL")


if __name__ == "__main__":
    main()
