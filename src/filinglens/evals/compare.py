"""Compare two evaluation runs: a table of metric differences and the questions that got worse.

Works on the JSON files written by `eval-retrieval` and `eval-answers`. Two runs are comparable
when they are of the same kind and were made on the same dataset file; the comparison says so
when the dataset hash differs, because then a difference may come from the questions.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

RETRIEVAL_METRICS = ("hit@1", "hit@5", "hit@10", "mrr", "recall@5", "recall@10", "precision@5")
ANSWER_METRICS = (
    "faithfulness",
    "correctness",
    "correctness_answered",
    "correctness_answerable",
    "refusal_accuracy",
    "false_refusal_rate",
    "missed_refusal_rate",
    "citation_validity",
    "dropped_citations_per_answer",
    "cost_usd",
)
LOWER_IS_BETTER = {
    "false_refusal_rate",
    "missed_refusal_rate",
    "dropped_citations_per_answer",
    "cost_usd",
}


class ComparisonError(ValueError):
    """The two runs cannot be compared."""


@dataclass(frozen=True)
class MetricDelta:
    name: str
    base: float | None
    new: float | None

    @property
    def delta(self) -> float | None:
        return None if self.base is None or self.new is None else self.new - self.base

    @property
    def worse(self) -> bool:
        if self.delta is None or self.delta == 0:
            return False
        return self.delta > 0 if self.name in LOWER_IS_BETTER else self.delta < 0


@dataclass(frozen=True)
class Regression:
    question_id: str
    category: str
    what: str


@dataclass
class Comparison:
    kind: str
    base_label: str
    new_label: str
    same_dataset: bool
    metrics: list[MetricDelta] = field(default_factory=list)
    regressions: list[Regression] = field(default_factory=list)
    improvements: int = 0


def load_result(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def label(document: dict[str, Any]) -> str:
    cfg = document["config"]
    name = cfg.get("mode") if document["kind"] == "retrieval" else cfg.get("generator")
    extra = f" {document['tag']}" if document.get("tag") else ""
    return f"{document['git']['commit']} {name}{extra}"


def find_result(results_dir: Path, commit: str, kind: str, tag: str = "") -> Path | None:
    """The newest result file of `kind` made at `commit` (and with `tag`, when given)."""
    found: list[tuple[str, Path]] = []
    for path in results_dir.glob("*.json"):
        try:
            document = load_result(path)
        except (OSError, ValueError):
            continue
        if (
            document.get("kind") == kind
            and document.get("git", {}).get("commit") == commit
            and (not tag or document.get("tag") == tag)
        ):
            found.append((document["created_at"], path))
    return max(found)[1] if found else None


def _worse_answer(base: dict[str, Any], new: dict[str, Any]) -> str | None:
    if base["outcome"].startswith("correct") and not new["outcome"].startswith("correct"):
        return f"{base['outcome']} -> {new['outcome']}"
    b, n = base.get("correctness"), new.get("correctness")
    if b is not None and n is not None and n < b:
        return f"correctness {b} -> {n}"
    return None


def _better_answer(base: dict[str, Any], new: dict[str, Any]) -> bool:
    b, n = base.get("correctness"), new.get("correctness")
    return (not base["outcome"].startswith("correct") and new["outcome"].startswith("correct")) or (
        b is not None and n is not None and n > b
    )


def compare(base: dict[str, Any], new: dict[str, Any]) -> Comparison:
    if base["kind"] != new["kind"]:
        raise ComparisonError(f"cannot compare a {base['kind']} run with a {new['kind']} run")
    kind = base["kind"]
    names = RETRIEVAL_METRICS if kind == "retrieval" else ANSWER_METRICS
    result = Comparison(
        kind,
        label(base),
        label(new),
        base["dataset"]["sha256"] == new["dataset"]["sha256"],
    )
    b_all, n_all = base["metrics"]["overall"], new["metrics"]["overall"]
    result.metrics = [MetricDelta(m, b_all.get(m), n_all.get(m)) for m in names if m in b_all]
    base_by_id = {q["id" if kind == "retrieval" else "question_id"]: q for q in base["questions"]}
    for q in new["questions"]:
        qid = q["id" if kind == "retrieval" else "question_id"]
        old = base_by_id.get(qid)
        if old is None:
            continue
        if kind == "retrieval":
            before, after = old["scores"]["hit@5"], q["scores"]["hit@5"]
            if after < before:
                result.regressions.append(
                    Regression(qid, q["category"], f"hit@5 {before:.2f} -> {after:.2f}")
                )
            elif after > before:
                result.improvements += 1
        else:
            if (why := _worse_answer(old, q)) is not None:
                result.regressions.append(Regression(qid, q["category"], why))
            elif _better_answer(old, q):
                result.improvements += 1
    return result


def _cell(value: float | None) -> str:
    return "-" if value is None else f"{value:.3f}"


def markdown(comparison: Comparison) -> str:
    lines = [f"### {comparison.kind}: {comparison.base_label}  ->  {comparison.new_label}", ""]
    if not comparison.same_dataset:
        lines += [
            "**Warning: the dataset files differ, so differences may come from the questions.**",
            "",
        ]
    lines += ["| metric | base | new | change | |", "|---|---|---|---|---|"]
    for m in comparison.metrics:
        change = "-" if m.delta is None else f"{m.delta:+.3f}"
        mark = "worse" if m.worse else ""
        lines.append(f"| {m.name} | {_cell(m.base)} | {_cell(m.new)} | {change} | {mark} |")
    lines += [
        "",
        f"{len(comparison.regressions)} questions got worse, {comparison.improvements} got better.",
    ]
    for r in comparison.regressions:
        lines.append(f"- {r.question_id} ({r.category}): {r.what}")
    return "\n".join(lines) + "\n"


def list_results(results_dir: Path) -> Sequence[Path]:
    """Result files, newest first."""
    paths = [p for p in results_dir.glob("*.json") if p.is_file()]
    return sorted(paths, key=lambda p: p.stat().st_mtime, reverse=True)
