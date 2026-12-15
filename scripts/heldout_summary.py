"""Aggregates of the held-out comparison, without any question or answer text.

The two result files of the comparison contain the question texts and stay local and untracked.
This script reads them and writes `evals/summaries/heldout_v2_summary.json`, which holds only
counts, means and intervals; the README table of the held-out comparison is generated from it.

    uv run python -I -X utf8 scripts/heldout_summary.py DEFAULT.json CANDIDATE.json
"""

import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from answer_gate import answer_gate, intervals
from make_portfolio_charts import answer_values

OUT = Path(__file__).resolve().parents[1] / "evals" / "summaries" / "heldout_v2_summary.json"


def system(result: dict[str, Any]) -> dict[str, Any]:
    rows = result["questions"]
    values = answer_values(rows)
    answerable = [r for r in rows if r["answerable"]]
    none = [r for r in rows if not r["answerable"]]
    return {
        "tag": result["tag"],
        "commit": result["git"]["commit"],
        "n": len(rows),
        "correctness": list(values["correctness"]),
        "faithfulness": list(values["faithfulness"]),
        "faithful_answers": list(values["faithful_answers"]),
        "false_refusals": [sum(r["refused"] for r in answerable), len(answerable)],
        "missed_refusals": [sum(not r["refused"] for r in none), len(none)],
        "generator_usd_per_question": sum(r["generator_cost"] for r in rows) / len(rows),
        "total_usd": result["metrics"]["overall"]["cost_usd"],
    }


def main(default_path: str, candidate_path: str) -> None:
    default = json.loads(Path(default_path).read_text(encoding="utf-8"))
    candidate = json.loads(Path(candidate_path).read_text(encoding="utf-8"))
    verdict = answer_gate(default["questions"], candidate["questions"])
    before = {q["question_id"]: q for q in default["questions"]}
    per_category: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for q in candidate["questions"]:
        old = before[q["question_id"]]
        per_category[old["category"]][0] += q["correctness"] > old["correctness"]
        per_category[old["category"]][1] += q["correctness"] < old["correctness"]
    ci = intervals(default["questions"], candidate["questions"])
    summary = {
        "dataset": "evals/datasets/heldout_v2.jsonl",
        "default": system(default),
        "candidate": system(candidate),
        "paired": {
            "wins": verdict.wins,
            "losses": verdict.losses,
            "ties": len(before) - verdict.wins - verdict.losses,
            "difference_interval": list(ci["paired correctness difference"]),
            "by_category": {
                k: {"wins": v[0], "losses": v[1]} for k, v in sorted(per_category.items())
            },
        },
        "gate_passed": verdict.passed,
    }
    OUT.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {OUT.name}: {len(json.dumps(summary))} bytes")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
