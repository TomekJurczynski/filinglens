"""Pure text helpers of the UI (no Streamlit, so they are easy to test)."""

from typing import Any

DISCLAIMER = (
    "FilingLens supports research. It is not investment advice. Verify every finding in the source."
)
INSUFFICIENT_TITLE = "Not enough evidence in the indexed filings"
MODES = {
    "hybrid_rerank": "Hybrid + reranker (best)",
    "hybrid": "Hybrid (vector + keyword)",
    "vector": "Vector only",
}


def periods_line(periods: list[dict[str, Any]]) -> str:
    """ "Periods: Walmart FY2026, ended 2026-01-31; Costco FY2026, period end unknown"."""
    if not periods:
        return ""
    parts = []
    for p in periods:
        end = p.get("period_end")
        tail = f"ended {end}" if end else "period end unknown"
        parts.append(f"{str(p['company']).title()} FY{p['fiscal_year']}, {tail}")
    return "Periods: " + "; ".join(parts)


def run_line(meta: dict[str, Any], cost_usd: float) -> str:
    seconds = meta["latency_ms"] / 1000
    text = f"Cost ${cost_usd:.4f} · {seconds:.1f} s · {meta['model'] or 'no model call'}"
    text += f" · mode {meta['mode']} · prompt {meta['prompt_version']}"
    if meta.get("dropped_citations"):
        text += f" · {meta['dropped_citations']} citation(s) removed by the guard"
    if meta.get("trace_url"):
        text += f" · [trace]({meta['trace_url']})"
    return text


def problem_text(message: str, request_id: str = "") -> str:
    return f"{message} (request {request_id})" if request_id else message


SEVERITIES = ("High", "Medium", "Low")


def by_severity(findings: list[dict[str, Any]]) -> list[tuple[str, list[dict[str, Any]]]]:
    """Findings grouped High, Medium, Low (empty groups left out), original order inside."""
    return [
        (level, group)
        for level in SEVERITIES
        if (group := [f for f in findings if f["severity"] == level])
    ]


def report_line(report: dict[str, Any], meta: dict[str, Any], cost_usd: float) -> str:
    """ "3 risks, 2 growth opportunities; 1 finding removed by the citation check; cost ..."."""
    text = (
        f"{len(report['risks'])} risks, {len(report['growth_opportunities'])} growth "
        f"opportunities; {report['dropped_findings']} findings removed by the citation check"
    )
    return f"{text}. {run_line(meta, cost_usd)}"
