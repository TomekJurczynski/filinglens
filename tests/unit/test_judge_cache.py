"""The judge cache, the judge budget and the stop on account errors (no network, no money)."""

import json
from pathlib import Path

import pytest
from litellm.exceptions import AuthenticationError, BadRequestError

from filinglens.core.interfaces import Message
from filinglens.core.judge_cache import CachedJudge, cache_key
from filinglens.core.llm import BudgetExceededError, LLMAccountError
from filinglens.evals.calibration import rejudge
from filinglens.evals.judges import CorrectnessVerdict
from tests.fakes import FakeLLM

OK = json.dumps({"rationale": "ok", "score": 1})
MESSAGES = [Message(role="user", content="answer A, evidence E, rubric v2")]


def test_a_second_identical_judgement_is_free_and_does_not_call_the_model(tmp_path: Path) -> None:
    inner = FakeLLM([OK])
    judge = CachedJudge(inner, tmp_path)
    first, r1 = judge.complete_structured(MESSAGES, CorrectnessVerdict)
    again, r2 = judge.complete_structured(MESSAGES, CorrectnessVerdict)
    assert first == again and r1.cost_usd > 0 and r2.cost_usd == 0.0
    assert len(inner.calls) == 1 and (judge.hits, judge.misses) == (1, 1)
    # a new process with the same folder still hits
    assert CachedJudge(FakeLLM([]), tmp_path).complete_structured(MESSAGES, CorrectnessVerdict)


def test_the_key_changes_with_answer_evidence_rubric_and_judge_model() -> None:
    base = cache_key("m", CorrectnessVerdict, MESSAGES)
    for other in (
        "answer B, evidence E, rubric v2",
        "answer A, evidence F, rubric v2",
        "answer A, evidence E, rubric v3",
    ):
        assert cache_key("m", CorrectnessVerdict, [Message(role="user", content=other)]) != base
    assert cache_key("other-model", CorrectnessVerdict, MESSAGES) != base


def test_a_damaged_cache_file_is_a_miss_not_a_crash(tmp_path: Path) -> None:
    judge = CachedJudge(FakeLLM([OK]), tmp_path)
    (tmp_path / f"{cache_key(judge.model, CorrectnessVerdict, MESSAGES)}.json").write_text("{x")
    judge.complete_structured(MESSAGES, CorrectnessVerdict)
    assert judge.misses == 1


def test_a_credit_error_is_raised_at_once_without_retrying() -> None:
    error = BadRequestError(
        "Your credit balance is too low to access the Anthropic API",
        model="m",
        llm_provider="anthropic",
    )
    inner = FakeLLM([error, OK])
    with pytest.raises(LLMAccountError):
        inner.complete_structured(MESSAGES, CorrectnessVerdict)
    assert len(inner.calls) == 1


def test_a_refused_key_is_an_account_error() -> None:
    inner = FakeLLM([AuthenticationError("bad key", llm_provider="anthropic", model="m")])
    with pytest.raises(LLMAccountError):
        inner.complete_structured(MESSAGES, CorrectnessVerdict)
    assert len(inner.calls) == 1


def sample(n: int) -> list[dict[str, object]]:
    return [
        {
            "question_id": f"q{i}",
            "question": f"Q{i}",
            "reference": "R",
            "cited": [],
            "evidence": [],
            "answer": f"A{i}",
        }
        for i in range(n)
    ]


def test_rejudge_returns_what_it_has_when_credit_runs_out_and_a_rerun_resumes(
    tmp_path: Path,
) -> None:
    # needs_faithfulness is true for these answers, so each question takes two calls
    claims = json.dumps({"claims": []})
    credit = BadRequestError("credit balance is too low", model="m", llm_provider="anthropic")
    first = CachedJudge(FakeLLM([OK, claims, OK, claims, credit]), tmp_path)
    stopped: list[str] = []
    done, _ = rejudge(sample(3), first, stopped)  # type: ignore[arg-type]
    assert [r["question_id"] for r in done] == ["q0", "q1"] and stopped
    second = CachedJudge(FakeLLM([OK, claims]), tmp_path)
    done, cost = rejudge(sample(3), second, stopped)  # type: ignore[arg-type]
    assert len(done) == 3 and second.hits == 4 and second.misses == 2 and cost > 0


def test_rejudge_stops_cleanly_when_the_budget_is_spent(tmp_path: Path) -> None:
    inner = FakeLLM([OK, json.dumps({"claims": []})] * 3, max_cost_usd=0.0015)
    stopped: list[str] = []
    done, _ = rejudge(sample(3), CachedJudge(inner, tmp_path), stopped)  # type: ignore[arg-type]
    assert 0 < len(done) < 3 and "BudgetExceededError" in stopped[0]
    assert issubclass(BudgetExceededError, RuntimeError)
