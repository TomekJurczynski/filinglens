"""The portfolio charts must say what the result files and docs/eval-history.md say."""

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HISTORY = (ROOT / "docs" / "eval-history.md").read_text(encoding="utf-8")


def _load():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "charts", ROOT / "scripts" / "make_portfolio_charts.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


charts = _load()
CHARTS = charts.build_charts()
ROWS = [(c, r, k) for c in CHARTS for r in c.rows for k in r.values]


def written_in_history(key: str, value: float, split: str) -> bool:
    """The number appears in eval-history.md at the precision that document uses for it."""
    if key == "generator":
        return f"{value:.4f}".rstrip("0") in HISTORY
    if key == "faithful_answers":
        return f"{value * 100:.1f}%" in HISTORY or f"{round(value * 100)}%" in HISTORY
    decimals = 2 if split == "test" else 3  # the test section of the history rounds to 2
    return f"{value:.{decimals}f}" in HISTORY


@pytest.mark.parametrize(
    ("chart", "row", "key"), ROWS, ids=[f"{c.name}-{r.label}-{k}" for c, r, k in ROWS]
)
def test_every_charted_number_is_written_in_the_eval_history(chart, row, key) -> None:  # type: ignore[no-untyped-def]
    value = row.values[key][0]
    assert written_in_history(key, value, row.split), (
        f"{chart.name}: {row.label} {key} = {value:.4f} ({row.source}) not in eval-history.md"
    )


def test_full_runs_match_the_metrics_stored_in_their_result_files() -> None:
    for chart in CHARTS:
        for row in chart.rows:
            document = charts.load(row.source)
            if document["kind"] == "retrieval":
                stored = document["metrics"]["overall"]["all"]
                assert row.values["hit@5"][0] == pytest.approx(stored["hit@5"])
                assert row.values["mrr"][0] == pytest.approx(stored["mrr"])
            elif row.detail.startswith(f"n={document['metrics']['overall']['n']},"):
                stored = document["metrics"]["overall"]
                if "correctness" in row.values:
                    assert row.values["correctness"][0] == pytest.approx(stored["correctness"])
                if "faithfulness" in row.values:
                    assert row.values["faithfulness"][0] == pytest.approx(stored["faithfulness"])


def test_every_chart_states_its_question_set_judge_and_scope() -> None:
    for chart in CHARTS:
        if chart.name != "retrieval":
            assert any("judge" in note for note in chart.notes), chart.name
        for row in chart.rows:
            assert row.detail.startswith("n="), row.label
            if chart.name != "retrieval":
                assert "oracle periods" in row.detail or "per company" in row.detail, row.label


def test_the_agent_and_rung_1_are_compared_on_the_same_questions() -> None:
    chart = next(c for c in CHARTS if c.name == "two-step")
    assert {r.detail.split(",")[0] for r in chart.rows} == {"n=24"}


def test_intervals_surround_the_values_and_the_svg_has_no_secrets() -> None:
    for chart in CHARTS:
        for row in chart.rows:
            for value, low, high in row.values.values():
                assert low <= value <= high or (low == high == 0.0)
        svg = charts.render(chart)
        assert svg.startswith("<svg") and not re.search(r"\S+@\S+\.\S+", svg)


@pytest.mark.parametrize("name", ["answers", "retrieval"])
def test_the_charts_used_by_the_readme_are_the_generated_ones(name: str) -> None:
    chart = next(c for c in CHARTS if c.name == name)
    shipped = (ROOT / "docs" / "assets" / f"{name}.svg").read_text(encoding="utf-8")
    assert shipped == charts.render(chart), "run `make portfolio-charts` and copy it to docs/assets"
