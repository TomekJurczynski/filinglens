"""Portfolio charts from the result files in evals/results/: `make portfolio-charts`.

    uv run python scripts/make_portfolio_charts.py [--out docs/portfolio/assets/charts]

Every chart compares like with like and says so on the chart itself: the question set (n), the
judge, and how the retrieval scope was chosen ("oracle periods" = taken from the dataset record,
which a real user does not have; "per company" = derived from the question text, as the product
does). Runs on different question sets are never drawn as if they were comparable: the two-step
agent was run on 24 questions, so rung 1 is shown on the same 24. Each mark has a 95% interval
(Wilson for shares, bootstrap for means: filinglens.evals.metrics) and the refusals are counts.
Test-split results are drawn in another colour, next to the dev result of the same system.

Output is SVG, written by hand (no plotting library). Latency is not drawn: the result files do not
record it, and the chart would have to invent it.
"""

import argparse
import json
from dataclasses import dataclass, field
from pathlib import Path
from statistics import fmean
from typing import Any
from xml.sax.saxutils import escape

from filinglens.evals.metrics import confidence_interval

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "evals" / "results"
JUDGE = "judge: claude-sonnet-5-5 (faithfulness prompt v3, correctness prompt v2)"
COLORS = {"dev": "#2b5d8a", "test": "#d9822b"}

Interval = tuple[float, float, float]  # value, low, high


@dataclass
class Row:
    label: str
    detail: str
    split: str  # "dev" or "test": the colour
    values: dict[str, Interval]
    source: str  # the result file the numbers come from
    generator_cost: float = 0.0
    judge_cost: float = 0.0


@dataclass
class Chart:
    name: str
    title: str
    notes: list[str]
    metrics: list[tuple[str, str]]  # (key in Row.values, heading)
    rows: list[Row] = field(default_factory=list)


def load(name: str) -> dict[str, Any]:
    return dict(json.loads((RESULTS / name).read_text(encoding="utf-8")))


def _interval(values: list[float]) -> Interval:
    low_high = confidence_interval(values)
    assert low_high is not None, "a chart row without data"
    return fmean(values), low_high[0], low_high[1]


def answer_values(questions: list[dict[str, Any]]) -> dict[str, Interval]:
    """Faithfulness (fraction) and correctness with their intervals, as `summarize` counts them."""
    done = [q for q in questions if not q["error"]]
    scored = [q["faithfulness"] for q in done if q["faithfulness"] is not None]
    return {
        "faithful_answers": _interval([float(f == 1.0) for f in scored]),
        "faithfulness": _interval(scored),
        "correctness": _interval([q["correctness"] for q in done if q["correctness"] is not None]),
    }


def refusal_counts(questions: list[dict[str, Any]]) -> str:
    answerable = [q for q in questions if q["answerable"] and not q["error"]]
    missed = [q for q in questions if not q["answerable"] and not q["error"]]
    return (
        f"wrongly refused {sum(q['refused'] for q in answerable)} of {len(answerable)}, "
        f"answered with no answer {sum(not q['refused'] for q in missed)} of {len(missed)}"
    )


def scope_name(config: dict[str, Any]) -> str:
    return (
        "per company, from the question" if config.get("scoping") == "company" else "oracle periods"
    )


def answer_row(
    label: str, file: str, *, split: str = "dev", only: set[str] | None = None, note: str = ""
) -> Row:
    document = load(file)
    questions = [q for q in document["questions"] if only is None or q["question_id"] in only]
    scope = scope_name(document["config"])
    parts = [f"n={len(questions)}", scope, refusal_counts(questions)]
    return Row(
        label=label,
        detail=", ".join(parts) + (f" ({note})" if note else ""),
        split=split,
        values=answer_values(questions),
        source=file,
        generator_cost=sum(q["generator_cost"] for q in questions),
        judge_cost=sum(q["judge_cost"] for q in questions),
    )


def retrieval_row(label: str, file: str, *, split: str = "dev") -> Row:
    document = load(file)
    questions = document["questions"]
    config = document["config"]
    return Row(
        label=label,
        detail=f"n={len(questions)} answerable, chunks {config['chunk_size']}/{config['chunk_overlap']}",
        split=split,
        values={
            "hit@5": _interval([q["scores"]["hit@5"] for q in questions]),
            "mrr": _interval([q["scores"]["mrr"] for q in questions]),
        },
        source=file,
    )


def build_charts() -> list[Chart]:
    product = "2026-12-07_a13a6f8_answers_dev-qa-v4-company-scopes.json"
    same_24 = {
        q["question_id"]
        for q in load("2026-12-07_087f1cf_answers_dev-two-step-gate1.json")["questions"]
    }
    answers = Chart(
        "answers",
        "Answer quality: how the pipeline changed, and the test result",
        [JUDGE, "Dev: 80 questions. Test: 20 questions, used once. Bars are 95% intervals."],
        [
            ("correctness", "Correctness"),
            ("faithfulness", "Faithfulness (fraction)"),
            ("faithful_answers", "Answers with no unsupported claim"),
        ],
        [
            answer_row("qa_v1, no facts", "2026-12-07_8d67e26_answers_baseline-judge-v3.json"),
            answer_row("qa_v3", "2026-12-07_8d67e26_answers_run-b-judge-v3.json"),
            answer_row(
                "qa_v4 + XBRL facts", "2026-12-07_0163530_answers_dev-qa-v4-oracle-scopes.json"
            ),
            answer_row("qa_v4 + facts: the product", product),
            answer_row(
                "the product, test split",
                "2026-12-09_1fe76de_answers_test-final.json",
                split="test",
            ),
        ],
    )
    cost = Chart(
        "cost",
        "What an answer costs (generator only)",
        [
            JUDGE,
            "The judge costs about ten times more per question: a cost of measuring, not of answering. No latency: not recorded.",
        ],
        [
            ("generator", "Generator, USD per question"),
        ],
    )
    for row in answers.rows[2:]:  # the runs whose generator cost per question the history states
        n = int(row.detail.split(",")[0].removeprefix("n="))
        cost.rows.append(
            Row(
                row.label,
                row.detail,
                row.split,
                {"generator": (row.generator_cost / n, 0.0, 0.0)},
                row.source,
            )
        )
    retrieval = Chart(
        "retrieval",
        "Retrieval: vector, hybrid and hybrid with reranker",
        [
            "Dev: the 67 answerable questions, each searched inside the documents it is about.",
            "Test: 17 answerable questions, used once. Bars are 95% intervals.",
        ],
        [("hit@5", "Hit@5"), ("mrr", "MRR")],
        [
            retrieval_row("vector", "2026-12-06_6754efd_retrieval_vector_size900.json"),
            retrieval_row(
                "hybrid (vector + BM25)", "2026-12-06_6754efd_retrieval_hybrid_size900.json"
            ),
            retrieval_row(
                "hybrid + reranker", "2026-12-06_6754efd_retrieval_hybrid_rerank_size900.json"
            ),
            retrieval_row(
                "hybrid + reranker, test split",
                "2026-12-09_1fe76de_retrieval_hybrid_rerank_test-final.json",
                split="test",
            ),
        ],
    )
    agent = Chart(
        "two-step",
        "The two-step agent against rung 1, on the same 24 questions",
        [
            JUDGE,
            "Only the 24 dev questions the agent was run on; rung 1 is cut to the same 24. Bars are 95% intervals.",
        ],
        [("correctness", "Correctness"), ("faithful_answers", "Answers with no unsupported claim")],
        [
            answer_row("rung 1 (the product)", product, only=same_24),
            answer_row("two-step agent", "2026-12-07_087f1cf_answers_dev-two-step-gate1.json"),
            answer_row(
                "rung 1 with 10 chunks",
                "2026-12-07_fbb5e71_answers_dev-qa-v4-company-k10-gate1.json",
            ),
        ],
    )
    charts = [answers, cost, retrieval, agent]
    for chart in charts:
        keys = [key for key, _ in chart.metrics]
        for row in chart.rows:
            row.values = {key: row.values[key] for key in keys}
    return charts


# --- SVG ----------------------------------------------------------------------------------------

LABEL_W, PANEL_W, GAP, ROW_H, TOP = 380, 250, 30, 58, 110


def _x(panel: int, value: float, top: float) -> float:
    return LABEL_W + panel * (PANEL_W + GAP) + 10 + (PANEL_W - 20) * value / top


COST_KEYS = ("generator",)


def _top(chart: Chart, key: str) -> float:
    if key not in COST_KEYS:
        return 1.0
    return max(r.values[key][0] for r in chart.rows) * 1.25


def render(chart: Chart) -> str:
    panels = len(chart.metrics)
    width = LABEL_W + panels * (PANEL_W + GAP)
    height = TOP + ROW_H * len(chart.rows) + 40
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" '
        f'height="{height}" font-family="Segoe UI, Helvetica, Arial, sans-serif">',
        f"<title>{escape(chart.title)}</title>",
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="16" y="28" font-size="20" font-weight="600" fill="#1a1a1a">{escape(chart.title)}</text>',
    ]
    for i, note in enumerate(chart.notes):
        out.append(
            f'<text x="16" y="{50 + 16 * i}" font-size="12" fill="#555">{escape(note)}</text>'
        )
    for p, (key, heading) in enumerate(chart.metrics):
        top = _top(chart, key)
        out.append(
            f'<text x="{_x(p, 0, top)}" y="{TOP - 14}" font-size="13" font-weight="600" fill="#1a1a1a">'
            f"{escape(heading)}</text>"
        )
        ticks = [0.0, top / 2, top]
        for t in ticks:
            x = _x(p, t, top)
            out.append(
                f'<line x1="{x}" y1="{TOP - 4}" x2="{x}" y2="{TOP + ROW_H * len(chart.rows)}" stroke="#e3e3e3"/>'
            )
            label = f"{t:.2f}" if key not in COST_KEYS else f"{t:.4f}"
            out.append(
                f'<text x="{x}" y="{TOP + ROW_H * len(chart.rows) + 16}" font-size="10" fill="#777" text-anchor="middle">{label}</text>'
            )
    for r, row in enumerate(chart.rows):
        y = TOP + ROW_H * r
        color = COLORS[row.split]
        out.append(
            f'<text x="16" y="{y + 20}" font-size="13" font-weight="600" fill="{color}">{escape(row.label)}</text>'
        )
        for line, text in enumerate(_wrap(row.detail, 58)):
            out.append(
                f'<text x="16" y="{y + 35 + 12 * line}" font-size="10" fill="#555">{escape(text)}</text>'
            )
        for p, (key, _) in enumerate(chart.metrics):
            value, low, high = row.values[key]
            top = _top(chart, key)
            cy = y + 28
            if key not in COST_KEYS:
                out.append(
                    f'<line x1="{_x(p, low, top)}" y1="{cy}" x2="{_x(p, high, top)}" y2="{cy}" stroke="{color}" stroke-width="2"/>'
                )
                for end in (low, high):
                    out.append(
                        f'<line x1="{_x(p, end, top)}" y1="{cy - 5}" x2="{_x(p, end, top)}" y2="{cy + 5}" stroke="{color}" stroke-width="2"/>'
                    )
                text = f"{value:.2f} [{low:.2f}, {high:.2f}]"
            else:
                out.append(
                    f'<line x1="{_x(p, 0, top)}" y1="{cy}" x2="{_x(p, value, top)}" y2="{cy}" stroke="{color}" stroke-width="2"/>'
                )
                text = f"{value:.4f}"
            out.append(f'<circle cx="{_x(p, value, top)}" cy="{cy}" r="5" fill="{color}"/>')
            out.append(
                f'<text x="{_x(p, value, top)}" y="{cy - 10}" font-size="11" fill="#1a1a1a" text-anchor="middle">{text}</text>'
            )
    out.append("</svg>")
    return "\n".join(out) + "\n"


def _wrap(text: str, width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split(" "):
        if len(current) + len(word) + 1 > width and current:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    return [*lines, current]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--out", type=Path, default=ROOT / "docs" / "portfolio" / "assets" / "charts"
    )
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for chart in build_charts():
        path = args.out / f"{chart.name}.svg"
        path.write_text(render(chart), encoding="utf-8", newline="\n")
        print(path)


if __name__ == "__main__":
    main()
