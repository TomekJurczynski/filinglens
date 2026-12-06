import pytest

from filinglens.ui.view import DISCLAIMER, periods_line, problem_text, run_line


def test_periods_line_lists_company_year_and_period_end() -> None:
    periods = [
        {"company": "walmart", "fiscal_year": 2026, "period_end": "2026-01-31"},
        {"company": "costco", "fiscal_year": 2026, "period_end": None},
    ]
    assert periods_line(periods) == (
        "Periods: Walmart FY2026, ended 2026-01-31; Costco FY2026, period end unknown"
    )


def test_no_periods_no_line() -> None:
    assert periods_line([]) == ""


def meta(**extra: object) -> dict[str, object]:
    return {
        "latency_ms": 2500,
        "model": "m",
        "mode": "hybrid",
        "prompt_version": "qa_v1",
        **extra,
    }


def test_run_line_shows_cost_time_and_mode() -> None:
    line = run_line(meta(), 0.01234)  # type: ignore[arg-type]
    assert "$0.0123" in line
    assert "2.5 s" in line
    assert "mode hybrid" in line
    assert "removed by the guard" not in line


def test_run_line_mentions_removed_citations_and_trace() -> None:
    line = run_line(meta(dropped_citations=2, trace_url="http://t/1"), 0.0)  # type: ignore[arg-type]
    assert "2 citation(s) removed by the guard" in line
    assert "[trace](http://t/1)" in line


@pytest.mark.parametrize(("rid", "expected"), [("", "boom"), ("abc", "boom (request abc)")])
def test_problem_text(rid: str, expected: str) -> None:
    assert problem_text("boom", rid) == expected


def test_disclaimer_text_is_the_one_from_the_spec() -> None:
    assert DISCLAIMER == (
        "FilingLens supports research. It is not investment advice. "
        "Verify every finding in the source."
    )
