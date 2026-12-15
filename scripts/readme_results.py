"""The results table of the README, generated from evals/results/ (no number is typed by hand).

    uv run python scripts/readme_results.py          # print the table
    uv run python scripts/readme_results.py --write  # put it between the markers of README.md

A test (tests/unit/test_readme_results.py) fails when the README table differs from this output or
when a number of it is not written in docs/eval-history.md.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from make_portfolio_charts import (
    ROOT,
    Interval,
    answer_values,
    load,
    retrieval_row,
)

START, END = "<!-- results:start -->", "<!-- results:end -->"
H_START, H_END = "<!-- heldout:start -->", "<!-- heldout:end -->"
HELDOUT_SUMMARY = "heldout_v2_summary.json"
DEV_ANSWERS = "2026-12-07_a13a6f8_answers_dev-qa-v4-company-scopes.json"
TEST_ANSWERS = "2026-12-09_1fe76de_answers_test-final.json"
DEV_RETRIEVAL = "2026-12-06_6754efd_retrieval_hybrid_rerank_size900.json"
TEST_RETRIEVAL = "2026-12-09_1fe76de_retrieval_hybrid_rerank_test-final.json"

# The targets of the spec (docs/01, section 2), as recorded in ADR 0010.
TARGET_HIT5, TARGET_MRR, TARGET_CORRECT, TARGET_FAITH = 0.95, 0.80, 0.80, 0.95


def span(interval: Interval, decimals: int = 2) -> str:
    value, low, high = interval
    return f"{value:.{decimals}f} [{low:.{decimals}f}, {high:.{decimals}f}]"


def share(interval: Interval) -> str:
    value, low, high = interval
    return f"{value * 100:.0f}% [{low * 100:.0f}, {high * 100:.0f}]"


def counts(questions: list[dict[str, Any]]) -> dict[str, tuple[int, int]]:
    answerable = [q for q in questions if q["answerable"] and not q["error"]]
    none = [q for q in questions if not q["answerable"] and not q["error"]]
    return {
        "wrong": (sum(q["refused"] for q in answerable), len(answerable)),
        "refused": (sum(q["refused"] for q in none), len(none)),
        "dropped": (
            sum(q["dropped_citations"] for q in questions if not q["error"]),
            sum(q["model_citations"] for q in questions if not q["error"]),
        ),
    }


def verdict(value: float, target: float) -> str:
    return "yes" if value >= target else "no"


def results_table() -> str:
    dev, test = load(DEV_ANSWERS)["questions"], load(TEST_ANSWERS)["questions"]
    dv, tv = answer_values(dev), answer_values(test)
    dr, tr = retrieval_row("", DEV_RETRIEVAL), retrieval_row("", TEST_RETRIEVAL)
    dc, tc = counts(dev), counts(test)
    kinds = [
        (
            "Hit@5",
            f"{dr.values['hit@5'][0]:.3f}",
            span(tr.values["hit@5"]),
            TARGET_HIT5,
            dr.values["hit@5"][0],
            tr.values["hit@5"][0],
        ),
        (
            "MRR",
            f"{dr.values['mrr'][0]:.3f}",
            span(tr.values["mrr"]),
            TARGET_MRR,
            dr.values["mrr"][0],
            tr.values["mrr"][0],
        ),
        (
            "Answer correctness",
            f"{dv['correctness'][0]:.3f}",
            span(tv["correctness"]),
            TARGET_CORRECT,
            dv["correctness"][0],
            tv["correctness"][0],
        ),
        (
            "Faithfulness (fraction of supported claims)",
            f"{dv['faithfulness'][0]:.3f}",
            span(tv["faithfulness"]),
            TARGET_FAITH,
            dv["faithfulness"][0],
            tv["faithfulness"][0],
        ),
    ]
    lines = [
        START,
        "| Metric | Dev (80 questions) | Test (20 questions, used once) "
        "| Spec target | Target met (dev / test) |",
        "| --- | --- | --- | --- | --- |",
    ]
    for name, dev_text, test_text, target, dev_value, test_value in kinds:
        met = f"{verdict(dev_value, target)} / {verdict(test_value, target)}"
        lines.append(f"| {name} | {dev_text} | {test_text} | {target:.2f} | {met} |")
    lines += [
        f"| Answers with no unsupported claim | {dv['faithful_answers'][0] * 100:.1f}% "
        f"| {share(tv['faithful_answers'])} | - | - |",
        f"| Wrongly refused (answerable questions) | {dc['wrong'][0]} of {dc['wrong'][1]} "
        f"| {tc['wrong'][0]} of {tc['wrong'][1]} | - | - |",
        f"| Refused when there is no answer | {dc['refused'][0]} of {dc['refused'][1]} "
        f"| {tc['refused'][0]} of {tc['refused'][1]} | at least 90% | "
        f"{verdict(dc['refused'][0] / dc['refused'][1], 0.9)} / counts only (3 questions) |",
        "| Citations to sources that do not exist, in the answers shown | 0 "
        f"(guard dropped {dc['dropped'][0]} of {dc['dropped'][1]} quotes) | 0 "
        f"(guard dropped {tc['dropped'][0]} of {tc['dropped'][1]}) | 0 | yes / yes |",
        END,
    ]
    return "\n".join(lines)


def summary() -> dict[str, Any]:
    path = ROOT / "evals" / "summaries" / HELDOUT_SUMMARY
    return dict(json.loads(path.read_text(encoding="utf-8")))


def heldout_table() -> str:
    """Rung 1 (v1.0.0) against v1.1.0 on the frozen held-out set, from the aggregates file."""
    data = summary()
    d, c, p = data["default"], data["candidate"], data["paired"]

    def counts_cell(system: dict[str, Any], key: str) -> str:
        done, of = system[key]
        return f"{done} of {of}"

    low, high = p["difference_interval"]
    rows = [
        ("Answer correctness", span(tuple(d["correctness"])), span(tuple(c["correctness"]))),
        (
            "Answers with no unsupported claim",
            share(tuple(d["faithful_answers"])),
            share(tuple(c["faithful_answers"])),
        ),
        (
            "Wrongly refused (answerable questions)",
            counts_cell(d, "false_refusals"),
            counts_cell(c, "false_refusals"),
        ),
        (
            "Answered when there is no answer",
            counts_cell(d, "missed_refusals"),
            counts_cell(c, "missed_refusals"),
        ),
        (
            "Generator cost per question",
            f"${d['generator_usd_per_question']:.5f}",
            f"${c['generator_usd_per_question']:.5f} "
            f"({c['generator_usd_per_question'] / d['generator_usd_per_question']:.2f}x)",
        ),
        (
            "Paired against rung 1 (wins / losses / ties)",
            "-",
            f"{p['wins']} / {p['losses']} / {p['ties']}, difference in correctness "
            f"[{low:.3f}, {high:.3f}]",
        ),
    ]
    lines = [
        H_START,
        f"| Metric ({d['n']} held-out questions, run once) | Rung 1 (v1.0.0) | v1.1.0 |",
        "| --- | --- | --- |",
        *(f"| {name} | {a} | {b} |" for name, a, b in rows),
        H_END,
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    table, heldout = results_table(), heldout_table()
    if not args.write:
        print(table)
        print(heldout)
        return
    readme = ROOT / "README.md"
    text = readme.read_text(encoding="utf-8")
    for start, end, block in ((START, END, table), (H_START, H_END, heldout)):
        head, rest = text.split(start, 1)
        _, tail = rest.split(end, 1)
        text = head + block + tail
    readme.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
