"""POST /compare logic: per-company retrieval, one synthesis call, guard per company."""

import json
from typing import Any

import pytest

from filinglens.baseline.compare import build_comparison
from filinglens.core.interfaces import Retrieval
from filinglens.core.schemas import Chunk, ScoredChunk
from tests.fakes import FakeLLM

TEXT = {
    "walmart": "Walmart runs stores in the United States, Mexico and Canada. Sales abroad grew.",
    "costco": "Costco runs warehouses in the United States, Canada and Mexico. Sales abroad grew.",
}


def chunk(company: str, year: int = 2026) -> Chunk:
    return Chunk(
        chunk_id=(company[:1] * 16),
        doc_id=f"{company}_10-K_{year}",
        company=company,
        year=year,
        doc_type="10-K",
        section="Item 1",
        text=TEXT[company],
        paragraph=1,
        location="Item 1:1",
        source_label=f"{company}_10-K_{year}, Item 1, para 1",
    )


class FakeRetriever:
    def __init__(self, scores: dict[str, float] | None = None) -> None:
        self.scores = scores or {}
        self.calls: list[tuple[str, str, int]] = []

    def retrieve(self, query: str, *, company: str, k: int = 6, **_: Any) -> Retrieval:
        self.calls.append((query, company, k))
        return Retrieval(
            [ScoredChunk(chunk=chunk(company), score=1.0)], self.scores.get(company, 0.8)
        )


def finding(company: str, quote: str, chunk_id: str | None = None) -> dict[str, Any]:
    return {
        "title": f"{company} geography",
        "severity": "Medium",
        "explanation": f"{company} sells abroad.",
        "citations": [{"chunk_id": chunk_id or company[:1] * 16, "quote": quote}],
    }


def output(**parts: Any) -> str:
    return json.dumps({"summary": "Both sell abroad in similar markets.", "companies": [], **parts})


def prompt_of(llm: FakeLLM) -> str:
    messages: Any = llm.calls[0]["messages"]
    return str(messages[-1]["content"])


def run(llm: FakeLLM, retriever: FakeRetriever | None = None, **kwargs: Any):  # type: ignore[no-untyped-def]
    return build_comparison(
        ["walmart", "costco"],
        "geographic concentration of sales",
        retriever=retriever or FakeRetriever(),  # type: ignore[arg-type]
        llm=llm,
        min_relevance=0.63,
        **kwargs,
    )


def test_each_company_is_searched_once_and_one_synthesis_call_answers_for_both() -> None:
    retriever = FakeRetriever()
    llm = FakeLLM(
        [
            output(
                companies=[
                    {"company": "walmart", "findings": [finding("walmart", "Sales abroad grew.")]},
                    {"company": "costco", "findings": [finding("costco", "Sales abroad grew.")]},
                ]
            )
        ]
    )
    result = run(llm, retriever)
    assert [c for _, c, _ in retriever.calls] == ["walmart", "costco"]
    assert len(llm.calls) == 1
    assert {c: len(f) for c, f in result.per_company.items()} == {"walmart": 1, "costco": 1}
    assert result.summary == "Both sell abroad in similar markets."
    assert result.meta.prompt_version == "compare_v2" and result.dropped_findings == 0
    prompt = prompt_of(llm)
    assert '<company name="walmart">' in prompt and '<company name="costco">' in prompt


def test_periods_are_filled_by_code_from_the_cited_chunks() -> None:
    llm = FakeLLM(
        [
            output(
                companies=[
                    {"company": "walmart", "findings": [finding("walmart", "Sales abroad grew.")]},
                    {"company": "costco", "findings": [finding("costco", "Sales abroad grew.")]},
                ]
            )
        ]
    )
    periods = run(llm).periods
    assert sorted((p.company, p.fiscal_year) for p in periods) == [
        ("costco", 2026),
        ("walmart", 2026),
    ]


def test_a_finding_that_cites_the_other_companys_chunk_is_dropped() -> None:
    llm = FakeLLM(
        [
            output(
                companies=[
                    {
                        "company": "walmart",
                        "findings": [finding("walmart", "Sales abroad grew.", chunk_id="c" * 16)],
                    },
                    {"company": "costco", "findings": [finding("costco", "Sales abroad grew.")]},
                ]
            )
        ]
    )
    result = run(llm)
    assert result.per_company["walmart"] == [] and len(result.per_company["costco"]) == 1
    assert result.dropped_findings == 1


def test_a_company_below_the_relevance_threshold_gets_no_evidence_and_no_findings() -> None:
    llm = FakeLLM(
        [
            output(
                companies=[
                    {"company": "walmart", "findings": [finding("walmart", "Sales abroad grew.")]},
                    {"company": "costco", "findings": [finding("costco", "Sales abroad grew.")]},
                ]
            )
        ]
    )
    result = run(llm, FakeRetriever({"costco": 0.2}))
    prompt = prompt_of(llm)
    assert "<document" in prompt.split('<company name="walmart">')[1].split("</company>")[0]
    assert '<company name="costco">' not in prompt
    assert len(result.per_company["walmart"]) == 1 and result.per_company["costco"] == []


def test_without_any_evidence_the_model_is_not_called() -> None:
    llm = FakeLLM([])
    result = run(llm, FakeRetriever({"walmart": 0.1, "costco": 0.1}))
    assert llm.calls == [] and result.meta.cost_usd == 0.0
    assert result.per_company == {"walmart": [], "costco": []} and result.summary


def test_a_summary_with_a_number_that_no_source_has_is_replaced() -> None:
    llm = FakeLLM(
        [
            output(
                summary="Walmart earns 87% abroad.",
                companies=[
                    {"company": "walmart", "findings": [finding("walmart", "Sales abroad grew.")]}
                ],
            )
        ]
    )
    result = run(llm)
    assert "87%" not in result.summary and result.summary.startswith("Comparison on")


def test_facts_are_cited_per_company_and_unknown_quotes_are_dropped() -> None:
    facts = {"walmart": "FY2026 revenue: 100", "costco": "FY2026 revenue: 200"}
    llm = FakeLLM(
        [
            output(
                companies=[
                    {
                        "company": "walmart",
                        "findings": [finding("walmart", "FY2026 revenue: 100", chunk_id="facts")],
                    },
                    {
                        "company": "costco",
                        "findings": [finding("costco", "FY2026 revenue: 100", chunk_id="facts")],
                    },
                ]
            )
        ]
    )
    result = run(llm, facts_of=lambda c: facts[c])
    assert len(result.per_company["walmart"]) == 1  # its own facts line
    assert result.per_company["costco"] == []  # Walmart's line is not in Costco's facts


@pytest.mark.parametrize("field", ["Sales abroad grew."])
def test_the_trace_has_a_retrieval_span_per_company_and_a_guard_span_per_company(
    field: str,
) -> None:
    from filinglens.observability.tracing import Trace

    trace = Trace("t", "compare")
    llm = FakeLLM(
        [
            output(
                companies=[
                    {"company": "walmart", "findings": [finding("walmart", field)]},
                    {"company": "costco", "findings": [finding("costco", field)]},
                ]
            )
        ]
    )
    run(llm, trace=trace)
    assert [s.name for s in trace.spans] == [
        "retrieval",
        "retrieval",
        "synthesis",
        "guard",
        "guard",
    ]


def only_walmart(summary: str) -> str:
    return output(
        summary=summary,
        companies=[{"company": "walmart", "findings": [finding("walmart", "Sales abroad grew.")]}],
    )


def test_a_company_without_findings_gets_a_sentence_written_by_code() -> None:
    result = run(FakeLLM([only_walmart("Walmart sells abroad in several markets.")]))
    assert result.summary == (
        "Walmart sells abroad in several markets. No findings for Costco in the retrieved excerpts."
    )


@pytest.mark.parametrize(
    "claim",
    [
        "Costco does not disclose its markets.",
        "Walmart sells abroad, unlike COST.",
        "The excerpts do not cover costco.",
    ],
)
def test_a_summary_that_talks_about_the_company_without_findings_is_replaced(claim: str) -> None:
    result = run(FakeLLM([only_walmart(claim)]))
    assert claim not in result.summary and result.summary.startswith("Comparison on")
    assert result.summary.endswith("No findings for Costco in the retrieved excerpts.")


def test_findings_that_the_guard_drops_leave_the_company_without_findings() -> None:
    bad = finding("costco", "invented quote that is not in the chunk")
    llm = FakeLLM(
        [
            output(
                summary="Costco is more diversified.",
                companies=[
                    {"company": "walmart", "findings": [finding("walmart", "Sales abroad grew.")]},
                    {"company": "costco", "findings": [bad]},
                ],
            )
        ]
    )
    result = run(llm)
    assert result.per_company["costco"] == [] and result.dropped_findings == 1
    assert "diversified" not in result.summary
    assert "No findings for Costco in the retrieved excerpts." in result.summary


def test_with_no_findings_for_anyone_the_summary_is_only_templated_sentences() -> None:
    result = run(FakeLLM([]), FakeRetriever({"walmart": 0.1, "costco": 0.1}))
    assert result.summary == (
        "No findings for Walmart in the retrieved excerpts. "
        "No findings for Costco in the retrieved excerpts."
    )
