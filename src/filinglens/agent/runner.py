"""Run the agent from the command line and over a stratified subset of the dev questions."""

import json
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

from filinglens.agent.graph import AgentResult
from filinglens.agent.stop import Limits
from filinglens.config import Settings
from filinglens.evals.dataset import QARecord


def limits_from_settings(settings: Settings) -> Limits:
    return Limits(
        max_steps=settings.max_agent_steps,
        max_cost_usd=settings.max_cost_usd,
        min_evidence=settings.min_evidence_per_area,
        timeout_s=float(settings.request_timeout_s),
        min_relevance=settings.min_relevance_score,
    )


def stratified_subset(records: Sequence[QARecord], n: int) -> list[QARecord]:
    """n dev questions spread over the categories (round robin), comparison and multi_hop first,
    in dataset order inside a category, so the same subset is picked every time."""
    by_category: dict[str, list[QARecord]] = defaultdict(list)
    for record in records:
        by_category[record.category].append(record)
    order = sorted(by_category, key=lambda c: (c not in ("comparison", "multi_hop"), c))
    chosen: list[QARecord] = []
    while len(chosen) < min(n, len(records)):
        for category in order:
            if by_category[category] and len(chosen) < n:
                chosen.append(by_category[category].pop(0))
    return sorted(chosen, key=lambda r: r.id)


def hard_plus_simple(records: Sequence[QARecord], simple: int) -> list[QARecord]:
    """Every multi_hop and comparison question, plus `simple` others spread evenly over the
    factual, numeric, unanswerable and adversarial ones (in dataset order, so it is stable)."""
    hard = [r for r in records if r.category in ("comparison", "multi_hop")]
    pools: dict[str, list[QARecord]] = defaultdict(list)
    for record in records:
        if record.category not in ("comparison", "multi_hop"):
            pools[record.category].append(record)
    order = ("factual", "numeric", "unanswerable", "adversarial")
    chosen: list[QARecord] = []
    while len(chosen) < min(simple, sum(len(p) for p in pools.values())):
        for category in order:
            if pools[category] and len(chosen) < simple:
                chosen.append(pools[category].pop(0))
    return sorted([*hard, *chosen], key=lambda r: r.id)


def summary_row(record: QARecord, result: AgentResult) -> dict[str, Any]:
    answer = result.result
    return {
        "id": record.id,
        "question": record.question,
        "reference": record.reference_answer,
        "category": record.category,
        "answerable": record.answerable,
        "stop_reason": result.stop_reason,
        "steps": result.steps,
        "cost_usd": round(result.cost_usd, 4),
        "coverage": result.coverage,
        "best_scores": result.best_scores,
        "calls": [
            asdict(e) if hasattr(e, "__dataclass_fields__") else e.model_dump() for e in result.log
        ],
        "llm_failures": result.llm_failures,
        "refused": getattr(answer, "insufficient_evidence", None),
        "guard_notes": result.guard_notes,
        "verdict_notes": result.verdict_notes,
        "answer": getattr(answer, "answer", ""),
        "cited": [f"{c.source_label} | {c.quote}" for c in getattr(answer, "citations", [])],
        "evidence": result.evidence,
        "facts": result.facts,
    }


def distribution(rows: Sequence[dict[str, Any]]) -> str:
    """The stop reasons and the mean cost and steps, one line each (for the terminal)."""
    reasons = Counter(r["stop_reason"] for r in rows)
    lines = [f"stop reasons: {dict(sorted(reasons.items()))}"]
    if rows:
        lines.append(
            f"mean steps {sum(r['steps'] for r in rows) / len(rows):.1f}, "
            f"mean cost ${sum(r['cost_usd'] for r in rows) / len(rows):.4f}, "
            f"max cost ${max(r['cost_usd'] for r in rows):.4f}"
        )
        scores = sorted(s for r in rows for s in r["best_scores"])
        if scores:
            lines.append(
                f"best vector cosine of the searches: min {scores[0]:.2f}, "
                f"median {scores[len(scores) // 2]:.2f}, max {scores[-1]:.2f}"
            )
    return "\n".join(lines)


def dump(rows: Sequence[dict[str, Any]]) -> str:
    return json.dumps(list(rows), indent=1, ensure_ascii=False) + "\n"
