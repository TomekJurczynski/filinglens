"""Gate 2 of stage 7: the pre-registered rule for the one paid answer run (docs/eval-history.md).

Compares two saved result files of `eval-answers` (the reference is the released rung 1) on the
same dev questions. Nothing is called; the verdict is computed from the files.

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
MAX_DROP = 0.03  # binary faithfulness, false refusals, missed refusals
MAX_COST_RATIO = 2.0

Questions = Sequence[dict[str, Any]]


@dataclass(frozen=True)
class Verdict:
    conditions: dict[str, bool]
    wins: int
    losses: int
    correctness: tuple[float, float]  # (reference, new)
    binary_faithfulness: tuple[float, float]
    false_refusals: tuple[float, float]
    missed_refusals: tuple[float, float]
    cost: tuple[float, float]  # generator USD per question

    @property
    def passed(self) -> bool:
        return all(self.conditions.values())


def _share(flags: Sequence[bool]) -> float:
    return sum(flags) / len(flags)


def _summary(rows: Questions) -> tuple[float, float, float, float, float]:
    judged = [r["faithfulness"] == 1.0 for r in rows if r["faithfulness"] is not None]
    return (
        statistics.mean(r["correctness"] for r in rows),
        _share(judged),
        _share([r["refused"] for r in rows if r["answerable"]]),
        _share([not r["refused"] for r in rows if not r["answerable"]]),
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
        "wins": wins > 0 and wins >= WIN_RATIO * losses,
        "faithfulness": round(fresh[1] - old[1], 6) >= -MAX_DROP,
        "false_refusals": round(fresh[2] - old[2], 6) <= MAX_DROP,
        "missed_refusals": round(fresh[3] - old[3], 6) <= MAX_DROP,
        "cost": round(fresh[4] / old[4], 6) <= MAX_COST_RATIO,
    }
    return Verdict(conditions, wins, losses, pairs[0], pairs[1], pairs[2], pairs[3], pairs[4])


def main() -> None:
    reference, new = (
        json.loads(Path(p).read_text(encoding="utf-8"))["questions"] for p in sys.argv[1:3]
    )
    v = answer_gate(reference, new)
    print(f"paired correctness: {v.wins} wins, {v.losses} losses")
    for name, (a, b) in (
        ("correctness", v.correctness),
        ("binary faithfulness", v.binary_faithfulness),
        ("false refusals", v.false_refusals),
        ("missed refusals", v.missed_refusals),
        ("generator USD / question", v.cost),
    ):
        print(f"{name}: {a:.5f} -> {b:.5f}")
    for name, ok in v.conditions.items():
        print(f"{'ok  ' if ok else 'FAIL'} {name}")
    print("PASS" if v.passed else "FAIL")


if __name__ == "__main__":
    main()
