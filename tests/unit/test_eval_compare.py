import json
from pathlib import Path
from typing import Any

import pytest

from filinglens.evals.compare import (
    ComparisonError,
    compare,
    find_result,
    list_results,
    markdown,
)


def retrieval(
    commit: str, scores: dict[str, float], mrr: float = 0.5, sha: str = "d1"
) -> dict[str, Any]:
    return {
        "kind": "retrieval",
        "created_at": f"2026-12-07T10:00:0{len(commit) % 10}",
        "tag": "",
        "git": {"commit": commit, "dirty": False},
        "config": {"mode": "hybrid"},
        "dataset": {"file": "qa_v1.jsonl", "sha256": sha, "split": "dev"},
        "metrics": {
            "overall": {"n": len(scores), "hit@5": sum(scores.values()) / len(scores), "mrr": mrr}
        },
        "questions": [
            {"id": qid, "category": "factual", "scores": {"hit@5": s}} for qid, s in scores.items()
        ],
    }


def answers(commit: str, rows: dict[str, tuple[str, float | None]]) -> dict[str, Any]:
    return {
        "kind": "answers",
        "created_at": "2026-12-07T11:00:00",
        "tag": "x",
        "git": {"commit": commit, "dirty": False},
        "config": {"generator": "groq/g"},
        "dataset": {"file": "qa_v1.jsonl", "sha256": "d1", "split": "dev"},
        "metrics": {"overall": {"n": len(rows), "correctness": 0.5, "false_refusal_rate": 0.1}},
        "questions": [
            {"question_id": q, "category": "numeric", "outcome": o, "correctness": c}
            for q, (o, c) in rows.items()
        ],
    }


def test_retrieval_regressions_and_improvements_are_listed_per_question() -> None:
    base = retrieval("aaa", {"q1": 1.0, "q2": 0.0, "q3": 1.0}, mrr=0.6)
    new = retrieval("bbb", {"q1": 0.0, "q2": 1.0, "q3": 1.0}, mrr=0.5)
    result = compare(base, new)
    assert [(r.question_id, r.what) for r in result.regressions] == [("q1", "hit@5 1.00 -> 0.00")]
    assert result.improvements == 1
    mrr = next(m for m in result.metrics if m.name == "mrr")
    assert mrr.delta == pytest.approx(-0.1) and mrr.worse


def test_a_rise_in_a_lower_is_better_metric_is_worse() -> None:
    base, new = (
        answers("a", {"q1": ("correct_answer", 1.0)}),
        answers("b", {"q1": ("correct_answer", 1.0)}),
    )
    new["metrics"]["overall"]["false_refusal_rate"] = 0.3
    rate = next(m for m in compare(base, new).metrics if m.name == "false_refusal_rate")
    assert (
        rate.worse
        and not next(m for m in compare(base, new).metrics if m.name == "correctness").worse
    )


def test_answer_regressions_by_outcome_and_by_correctness() -> None:
    base = answers(
        "a",
        {
            "q1": ("correct_answer", 1.0),
            "q2": ("correct_answer", 1.0),
            "q3": ("wrong_refusal", 0.0),
            "q4": ("correct_answer", 0.5),
        },
    )
    new = answers(
        "b",
        {
            "q1": ("wrong_refusal", 0.0),
            "q2": ("correct_answer", 0.5),
            "q3": ("correct_answer", 1.0),
            "q4": ("correct_answer", 0.5),
        },
    )
    result = compare(base, new)
    assert {r.question_id: r.what for r in result.regressions} == {
        "q1": "correct_answer -> wrong_refusal",
        "q2": "correctness 1.0 -> 0.5",
    }
    assert result.improvements == 1


def test_questions_missing_from_one_run_are_ignored() -> None:
    result = compare(retrieval("a", {"q1": 1.0}), retrieval("b", {"q1": 1.0, "q9": 0.0}))
    assert result.regressions == []


def test_different_kinds_cannot_be_compared() -> None:
    with pytest.raises(ComparisonError, match="retrieval run with a answers"):
        compare(retrieval("a", {"q1": 1.0}), answers("b", {"q1": ("correct_answer", 1.0)}))


def test_a_changed_dataset_is_flagged_in_the_report() -> None:
    result = compare(retrieval("a", {"q1": 1.0}), retrieval("b", {"q1": 1.0}, sha="d2"))
    assert not result.same_dataset and "dataset files differ" in markdown(result)


def test_markdown_has_the_table_and_the_regression_list() -> None:
    result = compare(retrieval("aaa", {"q1": 1.0}), retrieval("bbb", {"q1": 0.0}))
    text = markdown(result)
    assert "| hit@5 | 1.000 | 0.000 | -1.000 | worse |" in text
    assert "1 questions got worse, 0 got better." in text and "- q1 (factual)" in text


def test_find_result_picks_the_newest_run_of_the_commit_and_kind(tmp_path: Path) -> None:
    older = retrieval("abc", {"q1": 1.0})
    older["created_at"] = "2026-12-01T00:00:00"
    newer = retrieval("abc", {"q1": 1.0})
    newer["created_at"] = "2026-12-05T00:00:00"
    other = answers("abc", {"q1": ("correct_answer", 1.0)})
    for name, doc in (("older", older), ("newer", newer), ("other", other)):
        (tmp_path / f"{name}.json").write_text(json.dumps(doc), encoding="utf-8")
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    assert find_result(tmp_path, "abc", "retrieval") == tmp_path / "newer.json"
    assert find_result(tmp_path, "abc", "answers") == tmp_path / "other.json"
    assert find_result(tmp_path, "abc", "answers", tag="nope") is None
    assert find_result(tmp_path, "zzz", "retrieval") is None
    assert len(list_results(tmp_path)) == 4
