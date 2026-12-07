"""The two-step agent: tags are validated by code, evidence is merged by chunk_id, and a bad
decomposition falls back to the rung 1 path (no network)."""

import json

from filinglens.agent.two_step import (
    Group,
    PlannedRetriever,
    SubQuestion,
    TwoStepPlanner,
    sub_question_records,
    validate,
)
from filinglens.core.interfaces import Retrieval
from filinglens.core.llm import LLMInvalidOutputError
from filinglens.core.schemas import Chunk, ScoredChunk
from tests.fakes import FakeLLM

INDEXED = ["apple", "walmart", "costco"]
YEARS = {"apple": [2024, 2025], "walmart": [2025, 2026], "costco": [2024, 2025]}
FALLBACK = [("apple", None), ("walmart", None)]


def sub(question: str, company: str, year: int | None = None) -> SubQuestion:
    return SubQuestion(question=question, company=company, fiscal_year=year)


def check(
    raw: list[SubQuestion], question: str = "Compare Apple and Walmart risks"
) -> tuple[list[Group], list[str]]:
    return validate(raw, question, INDEXED, lambda c: YEARS.get(c, ()))


def test_valid_tags_pass_and_tickers_and_case_are_accepted() -> None:
    groups, notes = check([sub("Apple supply risk", "Apple", 2025), sub("WMT risk", "WMT")])
    assert groups == [Group("Apple supply risk", "apple", 2025), Group("WMT risk", "walmart")]
    assert notes == []


def test_an_unknown_company_is_dropped_and_an_unindexed_year_becomes_any_year() -> None:
    groups, notes = check([sub("Tesla risk", "Tesla"), sub("Apple capex", "apple", 2019)])
    assert groups[0] == Group("Apple capex", "apple", None)
    assert any("dropped" in n for n in notes) and any("year repaired" in n for n in notes)


def test_duplicates_are_removed_and_the_number_of_sub_questions_is_capped() -> None:
    raw = [sub(f"apple topic {i}", "apple") for i in range(7)] + [sub("apple topic 0", "apple")]
    groups, _ = check(raw, "Apple topics")
    assert len(groups) == 4 and len(set(groups)) == 4


def test_a_company_named_in_the_question_but_missed_by_the_model_is_added() -> None:
    groups, notes = check([sub("Apple risk", "apple")])
    assert groups[-1] == Group("Compare Apple and Walmart risks", "walmart")
    assert "added: walmart" in notes


def test_nothing_valid_gives_no_groups_so_the_caller_falls_back() -> None:
    assert check([sub("x", "apple"), sub("Tesla", "tesla")])[0] == []


def plan_with(script: list[str | Exception]):  # type: ignore[no-untyped-def]
    planner = TwoStepPlanner(FakeLLM(script), INDEXED, YEARS)
    return planner.plan("Compare Apple and Walmart risks", FALLBACK)


def test_the_plan_uses_the_model_groups_and_records_the_cost() -> None:
    plan = plan_with(
        [
            json.dumps(
                {
                    "sub_questions": [
                        {"question": "Apple risks", "company": "apple", "fiscal_year": 2025},
                        {"question": "Walmart risks", "company": "walmart", "fiscal_year": None},
                    ]
                }
            )
        ]
    )
    assert not plan.fallback and plan.calls == 1 and plan.cost_usd > 0
    assert plan.companies == ["apple", "walmart"]


def test_invalid_output_or_no_valid_group_falls_back_to_the_rung_1_scopes() -> None:
    broken = plan_with(["not json", "still not json"])
    assert broken.fallback and broken.calls == 0
    assert broken.groups == [
        Group("Compare Apple and Walmart risks", "apple"),
        Group("Compare Apple and Walmart risks", "walmart"),
    ]
    empty = plan_with([json.dumps({"sub_questions": []})])
    assert empty.fallback and empty.calls == 1 and empty.cost_usd > 0
    assert issubclass(LLMInvalidOutputError, RuntimeError)


def chunk(chunk_id: str, company: str) -> ScoredChunk:
    return ScoredChunk(
        chunk=Chunk(
            chunk_id=chunk_id,
            doc_id=f"{company}-2025",
            company=company,
            year=2025,
            doc_type="10-K",
            section="Item 1A",
            text=f"text {chunk_id}",
            paragraph=1,
            location="Item 1A, paragraph 1",
            source_label=f"{company} 10-K 2025",
        ),
        score=0.5,
    )


class FakeRetriever:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, int | None]] = []

    def retrieve(self, query, *, company, k=6, mode="hybrid_rerank", section=None, year=None):  # type: ignore[no-untyped-def]
        self.calls.append((query, company, year))
        shared = chunk("a" * 16, company)
        own = chunk(f"{company[:1]}{len(self.calls):015d}", company)
        return Retrieval([shared, own], 0.7 if company == "apple" else 0.5)


def test_evidence_is_merged_by_chunk_id_and_every_group_is_recorded() -> None:
    inner = FakeRetriever()
    groups = [Group("q1", "apple", 2025), Group("q2", "apple", None), Group("q3", "walmart")]
    retriever = PlannedRetriever(inner, groups)  # type: ignore[arg-type]
    result = retriever.retrieve("original", company="apple, walmart", k=3)
    assert inner.calls == [("q1", "apple", 2025), ("q2", "apple", None), ("q3", "walmart", None)]
    ids = [h.chunk.chunk_id for h in result.chunks]
    assert len(ids) == len(set(ids)) == 4  # shared chunk once + one own chunk per group
    assert result.best_vector_score == 0.7
    plan = plan_with([json.dumps({"sub_questions": []})])
    plan.groups = groups
    records = sub_question_records(plan, retriever.found)
    assert [r["question"] for r in records] == ["q1", "q2", "q3"]
    assert all(len(r["chunk_ids"]) == 2 for r in records)
