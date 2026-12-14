"""The acceptance rule of the paid answer run (pre-registered in docs/eval-history.md)."""

import importlib.util
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def _load():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "answer_gate", ROOT / "scripts" / "answer_gate.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gate_module = _load()


def run(
    correctness: list[float],
    *,
    supported: int | None = None,
    false_refusals: int = 0,
    missed: int = 0,
    cost: float = 0.001,
) -> list[dict[str, Any]]:
    """20 answerable and 10 unanswerable questions; `supported` answers with faithfulness 1."""
    n = len(correctness)
    supported = n if supported is None else supported
    rows = [
        {
            "question_id": f"q{i}",
            "answerable": True,
            "correctness": c,
            "faithfulness": 1.0 if i < supported else 0.5,
            "refused": i < false_refusals,
            "generator_cost": cost,
            "error": "",
        }
        for i, c in enumerate(correctness)
    ]
    rows += [
        {
            "question_id": f"u{i}",
            "answerable": False,
            "correctness": 1.0,
            "faithfulness": None,
            "refused": i >= missed,
            "generator_cost": cost,
            "error": "",
        }
        for i in range(10)
    ]
    return rows


BASE = run([0.0] * 6 + [1.0] * 14)


def test_a_clear_gain_passes() -> None:
    verdict = gate_module.answer_gate(BASE, run([1.0] * 20))
    assert verdict.passed and (verdict.wins, verdict.losses) == (6, 0)


def test_no_change_is_not_a_pass() -> None:
    assert not gate_module.answer_gate(BASE, run([0.0] * 6 + [1.0] * 14)).conditions["wins"]


def test_wins_must_be_one_and_a_half_times_the_losses() -> None:
    new = run([1.0] * 6 + [0.0] * 5 + [1.0] * 9)  # 6 wins, 5 losses
    assert not gate_module.answer_gate(BASE, new).conditions["wins"]


def test_binary_faithfulness_may_drop_three_points_and_no_more() -> None:
    new = run([1.0] * 20, supported=19)  # 100% to 95%
    assert not gate_module.answer_gate(BASE, new).conditions["faithfulness"]


def test_one_more_missed_refusal_in_ten_fails() -> None:
    verdict = gate_module.answer_gate(BASE, run([1.0] * 20, missed=1))
    assert not verdict.conditions["missed_refusals"] and verdict.conditions["false_refusals"]


def test_one_more_false_refusal_in_twenty_fails() -> None:
    new = run([1.0] * 20, false_refusals=1)
    assert not gate_module.answer_gate(BASE, new).conditions["false_refusals"]


def test_cost_up_to_twice_passes() -> None:
    assert gate_module.answer_gate(BASE, run([1.0] * 20, cost=0.002)).conditions["cost"]
    assert not gate_module.answer_gate(BASE, run([1.0] * 20, cost=0.0021)).conditions["cost"]


def test_a_missing_or_failed_question_is_refused() -> None:
    broken = run([1.0] * 20)
    broken[0]["error"] = "rate limit"
    try:
        gate_module.answer_gate(BASE, broken)
    except ValueError as error:
        assert "q0" in str(error)
    else:
        raise AssertionError("an incomplete run must not get a verdict")
