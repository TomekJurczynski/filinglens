from datetime import date

import pytest

from filinglens.agent.stop import (
    Limits,
    StopReason,
    Unit,
    Verdict,
    answered_units,
    count_independent,
    coverage,
    decide,
    independent,
)
from filinglens.core.schemas import Chunk


def chunk(
    chunk_id: str,
    *,
    company: str = "walmart",
    year: int = 2026,
    section: str = "Item 1A",
    paragraph: int | None = 1,
    doc_type: str = "10-K",
) -> Chunk:
    return Chunk(
        chunk_id=chunk_id,
        text="t",
        company=company,
        doc_id=f"{company}_10-K_{year}",
        doc_type=doc_type,  # type: ignore[arg-type]
        year=year,
        period_end=date(year, 1, 31),
        location=f"{section}:{paragraph}",
        section=section,
        paragraph=paragraph,
        source_label=chunk_id,
    )


# --- independence ----------------------------------------------------------------------------


def test_neighbouring_paragraphs_are_not_independent_but_distant_ones_are() -> None:
    assert not independent(chunk("a", paragraph=5), chunk("b", paragraph=6))
    assert not independent(chunk("a", paragraph=5), chunk("b", paragraph=7))
    assert independent(chunk("a", paragraph=5), chunk("b", paragraph=8))


def test_other_section_or_other_document_is_always_independent() -> None:
    assert independent(chunk("a", paragraph=5), chunk("b", section="Item 7", paragraph=5))
    assert independent(chunk("a", paragraph=5), chunk("b", year=2025, paragraph=5))


def test_a_run_of_adjacent_paragraphs_counts_as_the_most_independent_picks() -> None:
    run = [chunk(f"p{i}", paragraph=i) for i in range(1, 8)]  # paragraphs 1..7
    assert count_independent(run) == 3  # 1, 4, 7


def test_pages_of_a_pdf_are_independent_when_they_differ() -> None:
    a = chunk("a", paragraph=None).model_copy(update={"page": 3, "section": None})
    b = a.model_copy(update={"chunk_id": "b", "page": 3})
    c = a.model_copy(update={"chunk_id": "c", "page": 4})
    assert not independent(a, b) and independent(a, c)


# --- coverage --------------------------------------------------------------------------------


def evidence_of(*chunks: Chunk) -> dict[str, Chunk]:
    return {c.chunk_id: c for c in chunks}


def test_evidence_of_another_company_or_year_does_not_cover_a_unit() -> None:
    wm = chunk("w1")
    co = chunk("c1", company="costco")
    old = chunk("w0", year=2025)
    ev = evidence_of(wm, co, old)
    area_ev = {"risk": ["w1", "c1", "w0"]}
    found = coverage(
        [Unit("risk", "walmart", 2026), Unit("risk", "costco", 2026), Unit("risk", "walmart")],
        area_ev,
        ev,
    )
    assert found == {
        Unit("risk", "walmart", 2026): 1,
        Unit("risk", "costco", 2026): 1,
        Unit("risk", "walmart"): 2,  # no year given: both fiscal years of walmart count
    }


def test_evidence_found_for_another_area_does_not_count() -> None:
    ev = evidence_of(chunk("w1"), chunk("w2", section="Item 7"))
    assert coverage([Unit("liquidity", "walmart")], {"risk": ["w1", "w2"]}, ev) == {
        Unit("liquidity", "walmart"): 0
    }


# --- decide ----------------------------------------------------------------------------------

LIMITS = Limits(max_steps=12, max_cost_usd=0.20, min_evidence=2, timeout_s=120)
UNIT = Unit("risk", "walmart")
TWO = evidence_of(chunk("a", paragraph=1), chunk("b", paragraph=9))


def go(**over: object) -> StopReason | None:
    args: dict[str, object] = {
        "units": [UNIT],
        "area_evidence": {"risk": ["a"]},
        "evidence": TWO,
        "steps": 1,
        "cost_usd": 0.01,
        "elapsed_s": 5.0,
        "new_per_step": [1],
        "answered": [UNIT],
        "reflected": True,
        "limits": LIMITS,
    }
    return decide(**{**args, **over})  # type: ignore[arg-type]


def test_it_goes_on_while_nothing_says_stop() -> None:
    assert go() is None


def test_it_stops_when_every_unit_has_two_independent_pieces() -> None:
    assert go(area_evidence={"risk": ["a", "b"]}) is StopReason.COVERED


def test_two_adjacent_chunks_do_not_cover() -> None:
    adjacent = evidence_of(chunk("a", paragraph=1), chunk("b", paragraph=2))
    assert go(area_evidence={"risk": ["a", "b"]}, evidence=adjacent) is None


def test_one_uncovered_unit_keeps_the_agent_going() -> None:
    both = [UNIT, Unit("liquidity", "walmart")]
    assert go(units=both, area_evidence={"risk": ["a", "b"]}) is None


def test_the_hard_limits_stop_the_agent() -> None:
    assert go(steps=12) is StopReason.STEPS
    assert go(elapsed_s=120.0) is StopReason.TIMEOUT
    assert go(cost_usd=0.14) is StopReason.COST  # 70% of the cap: the rest writes the answer
    assert go(cost_usd=0.139) is None


def test_two_steps_without_a_new_chunk_stop_it_but_one_does_not() -> None:
    assert go(new_per_step=[3, 0, 0]) is StopReason.NO_PROGRESS
    assert go(new_per_step=[3, 0]) is None
    assert go(new_per_step=[0]) is None  # fewer steps than the window


def test_covering_evidence_is_not_enough_without_a_verified_answer_verdict() -> None:
    both = {"area_evidence": {"risk": ["a", "b"]}}
    assert go(**both, answered=[]) is None  # the model has not said it answers the unit
    assert go(**both, reflected=False) is None  # at least one reflect before stopping
    assert go(**both) is StopReason.COVERED


def test_an_answered_verdict_cannot_replace_the_independent_evidence() -> None:
    assert go(answered=[UNIT]) is None  # one chunk only: covered needs both conditions


def test_every_unit_must_be_answered_not_just_one() -> None:
    both = [UNIT, Unit("liquidity", "walmart")]
    evidence = {"risk": ["a", "b"], "liquidity": ["a", "b"]}
    assert go(units=both, area_evidence=evidence, answered=[UNIT]) is None
    assert go(units=both, area_evidence=evidence, answered=both) is StopReason.COVERED


def test_coverage_is_reported_before_a_limit_that_is_hit_at_the_same_time() -> None:
    assert go(area_evidence={"risk": ["a", "b"]}, steps=12, cost_usd=1.0) is StopReason.COVERED


def test_a_plan_without_units_is_never_covered() -> None:
    assert go(units=[]) is None


def test_a_limit_ends_the_run_even_when_the_model_says_a_unit_is_not_answered() -> None:
    assert go(steps=12, answered=[]) is StopReason.STEPS


# --- verdicts: the code checks what the model claims -----------------------------------------


def test_a_verdict_counts_when_it_names_a_chunk_of_the_unit_that_passed_the_gate() -> None:
    units = [UNIT]
    yes = Verdict("risk", "walmart", None, True, ("a",))
    assert answered_units(units, [yes], {"risk": ["a"]}, TWO) == {UNIT}


@pytest.mark.parametrize(
    "verdict, area_evidence",
    [
        (Verdict("risk", "walmart", None, True, ("zzz",)), {"risk": ["a"]}),  # id made up
        (Verdict("risk", "walmart", None, True, ("b",)), {"risk": ["a"]}),  # b failed the gate
        (Verdict("risk", "walmart", None, True, ()), {"risk": ["a"]}),  # yes without an id
        (Verdict("risk", "walmart", None, False, ("a",)), {"risk": ["a"]}),  # said no
        (Verdict("risk", "costco", None, True, ("a",)), {"risk": ["a"]}),  # another company
        (Verdict("liquidity", "walmart", None, True, ("a",)), {"risk": ["a"]}),  # another area
    ],
)
def test_a_verdict_the_code_cannot_verify_counts_for_nothing(
    verdict: Verdict, area_evidence: dict[str, list[str]]
) -> None:
    assert answered_units([UNIT], [verdict], area_evidence, TWO) == set()


def test_the_chunk_of_another_fiscal_year_does_not_answer_a_year_unit() -> None:
    year_unit = Unit("capex", "walmart", 2025)
    evidence = evidence_of(chunk("new", year=2026), chunk("old", year=2025))
    claim = Verdict("capex", "walmart", 2025, True, ("new",))
    assert answered_units([year_unit], [claim], {"capex": ["new", "old"]}, evidence) == set()
    right = Verdict("capex", "walmart", 2025, True, ("old",))
    assert answered_units([year_unit], [right], {"capex": ["new", "old"]}, evidence) == {year_unit}


def test_the_facts_block_answers_a_unit_that_no_text_chunk_does() -> None:
    year_unit = Unit("revenue", "walmart", 2026)
    facts = {"walmart": "- revenue (Revenues), FY2026, period ended 2026-01-31: 706,413"}
    claim = Verdict("revenue", "walmart", 2026, True, ("facts",))
    assert answered_units([year_unit], [claim], {}, {}, facts) == {year_unit}
    assert answered_units([year_unit], [claim], {}, {}, {"walmart": ""}) == set()  # no facts
    other_year = {"walmart": "- revenue (Revenues), FY2025, period ended 2025-01-31: 674,538"}
    assert answered_units([year_unit], [claim], {}, {}, other_year) == set()  # not this year
    assert answered_units([year_unit], [claim], {}, {}) == set()  # no facts given


def test_a_unit_answered_from_the_facts_needs_no_text_evidence_to_count_as_covered() -> None:
    assert go(area_evidence={}, by_facts=[UNIT]) is StopReason.COVERED
    assert go(area_evidence={}) is None
