"""The rules of gate 1 (ADR 0015, pre-registered in docs/eval-history.md) and the H5 blend."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "retrieval_experiment", ROOT / "scripts" / "retrieval_experiment.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


exp = _load()


def rows(coverage: list[float], *, group: str = "others", chars: int = 1000, seconds: float = 0.5):  # type: ignore[no-untyped-def]
    return [exp.Row(f"{group}-{i}", group, c, c, c, chars, seconds) for i, c in enumerate(coverage)]


def test_a_clear_gain_passes_all_conditions() -> None:
    base = rows([0.0] * 6 + [1.0] * 14)
    new = rows([1.0] * 6 + [1.0] * 14)
    verdict = exp.gate(base, new, base, k=6)
    assert verdict.passed
    assert (verdict.wins, verdict.losses) == (6, 0)


def test_fewer_than_five_wins_fails_even_with_a_large_gain() -> None:
    base = rows([0.0] * 4 + [1.0] * 4)
    new = rows([1.0] * 8)
    assert not exp.gate(base, new, base, k=6).passed


def test_wins_must_be_one_and_a_half_times_the_losses() -> None:
    base = rows([0.0] * 9 + [1.0] * 6 + [1.0] * 5)
    new = rows([1.0] * 9 + [0.0] * 6 + [1.0] * 5)  # 9 wins, 6 losses: 1.5 x exactly
    assert exp.gate(base, new, base, k=6).conditions["wins"]
    worse = rows([1.0] * 8 + [0.0] + [0.0] * 6 + [1.0] * 5)  # 8 wins, 6 losses
    assert not exp.gate(base, worse, base, k=6).conditions["wins"]


def test_the_others_group_must_not_fall_by_more_than_two_hundredths() -> None:
    base = rows([0.0] * 10, group="multi_hop") + rows([1.0] * 10)
    new = rows([1.0] * 10, group="multi_hop") + rows([1.0] * 9 + [0.0])
    assert not exp.gate(base, new, base, k=6).conditions["others"]


def test_context_and_time_limits_depend_on_the_final_size() -> None:
    base = rows([0.0] * 10)
    wider = rows([1.0] * 10, chars=1300)
    assert not exp.gate(base, wider, base, k=6).conditions["context"]  # 1.3x, limit 1.2
    assert exp.gate(base, wider, base, k=8).conditions["context"]  # limit 1.4 for size 8
    slow = rows([1.0] * 10, seconds=1.6)
    assert not exp.gate(base, slow, base, k=6).conditions["time"]


def test_size_eight_needs_a_larger_gain() -> None:
    base = rows([0.0] * 5 + [1.0] * 95)  # +0.05 when the five turn into hits
    new = rows([1.0] * 100)
    assert exp.gate(base, new, base, k=6).conditions["gain"]
    assert not exp.gate(base, new, base, k=8).conditions["gain"]


def test_the_context_is_compared_with_today_not_with_the_step_reference() -> None:
    today = rows([0.0] * 10, chars=1000)
    reference = rows([0.0] * 10, chars=1150)
    new = rows([1.0] * 10, chars=1300)  # 1.13x the reference, 1.3x today
    assert not exp.gate(reference, new, today, k=6).conditions["context"]


def test_blend_weight_zero_keeps_the_reranker_order() -> None:
    assert exp.blend(["a", "b", "c"], ["c", "a", "b"], 0.0, 2) == ["c", "a"]


def test_blend_lifts_a_chunk_that_rrf_ranked_high() -> None:
    pool = ["a", "b", "c", "d"]
    reranked = ["d", "c", "a", "b"]  # "a" is third for the reranker, first for RRF
    assert exp.blend(pool, reranked, 0.5, 1) != ["b"]
    assert exp.blend(pool, reranked, 0.5, 2)[0] in {"a", "d"}
    assert exp.blend(pool, reranked, 1.0, 4) == pool


def test_year_slots_reserve_two_chunks_for_each_year() -> None:
    ranked = [("a", 2026), ("b", 2026), ("c", 2026), ("d", 2026), ("e", 2026), ("f", 2025)]
    ranked += [("g", 2025), ("h", 2025)]
    chosen = exp.year_slots(ranked, [2025, 2026], minimum=2, k=6)
    assert chosen == ["a", "b", "c", "d", "f", "g"]  # reranker order kept, two of 2025


def test_year_slots_change_nothing_when_both_years_are_already_there() -> None:
    ranked = [("a", 2026), ("b", 2025), ("c", 2026), ("d", 2025), ("e", 2026)]
    assert exp.year_slots(ranked, [2025, 2026], minimum=2, k=4) == ["a", "b", "c", "d"]


def test_year_slots_take_what_a_year_has() -> None:
    ranked = [("a", 2026), ("b", 2026), ("c", 2025), ("d", 2026)]
    assert exp.year_slots(ranked, [2025, 2026], minimum=2, k=3) == ["a", "b", "c"]
    assert exp.year_slots(ranked, [2024, 2026], minimum=2, k=3) == ["a", "b", "c"]
