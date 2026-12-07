import json
from datetime import date

import pytest

from filinglens.baseline.areas import AREA_IDS, AREAS, select_areas
from filinglens.baseline.report import build_report
from filinglens.core.interfaces import Retrieval
from filinglens.core.qa import answer_question
from filinglens.core.schemas import Chunk, ScoredChunk
from tests.fakes import FakeLLM

TEXT = "Tariffs on imported goods cost Walmart $1,200 million in fiscal 2026."
FACTS = "- revenue (Revenues), FY2026, period ended 2026-01-31: 713,163 USD millions"
QUOTE = "Tariffs on imported goods cost Walmart"


def chunk(chunk_id: str = "w1", text: str = TEXT) -> Chunk:
    return Chunk(
        chunk_id=chunk_id,
        text=text,
        company="walmart",
        doc_id="wmt_10-K_2026",
        doc_type="10-K",
        year=2026,
        period_end=date(2026, 1, 31),
        location="Item 7:1",
        section="Item 7",
        paragraph=1,
        source_label="wmt_10-K_2026, Item 7, para 1",
    )


class Stub:
    def __init__(self, best: float = 0.9) -> None:
        self.best = best
        self.queries: list[str] = []

    def retrieve(self, query: str, **kw: object) -> Retrieval:
        self.queries.append(query)
        return Retrieval([ScoredChunk(chunk=chunk(), score=1.0)], self.best)


def finding(
    explanation: str = "Tariffs cost $1,200 million.",
    quote: str = QUOTE,
    severity: str = "High",
    chunk_id: str = "w1",
) -> dict[str, object]:
    return {
        "title": "Tariff exposure",
        "severity": severity,
        "explanation": explanation,
        "citations": [{"chunk_id": chunk_id, "quote": quote}],
    }


def area_json(
    risks: list[dict[str, object]] | None = None, growth: list[dict[str, object]] | None = None
) -> str:
    return json.dumps(
        {"executive_summary": "", "risks": risks or [], "growth_opportunities": growth or []}
    )


def summary_json(text: str = "Tariffs are the main exposure.") -> str:
    return json.dumps({"executive_summary": text})


TWO = select_areas(["regulatory_legal", "growth_opportunities"])


def run(script: list[str], areas=TWO, facts: str = "", stub: Stub | None = None, **kw):  # type: ignore[no-untyped-def]
    llm = FakeLLM(script)
    stub = stub or Stub()
    return (
        build_report("walmart", areas=areas, retriever=stub, llm=llm, facts=facts, **kw),
        llm,
        stub,
    )


def test_there_are_eight_areas_and_the_baseline_uses_the_first_query() -> None:
    assert len(AREAS) == 8 and AREA_IDS[0] == "business_model"
    (_, _), _, stub = run([area_json(), area_json(), summary_json()])
    assert stub.queries == ["regulatory risk", "investments in"]


def test_an_unknown_area_id_is_an_error() -> None:
    with pytest.raises(ValueError, match="nope"):
        select_areas(["nope"])


def test_findings_are_kept_with_source_labels_periods_and_a_summary() -> None:
    ((report, meta), llm, _) = run(
        [area_json(risks=[finding()]), area_json(growth=[finding(severity="Low")]), summary_json()]
    )
    assert [f.severity for f in report.risks] == ["High"]
    assert [f.severity for f in report.growth_opportunities] == ["Low"]
    assert report.risks[0].citations[0].source_label == "wmt_10-K_2026, Item 7, para 1"
    assert report.executive_summary == "Tariffs are the main exposure."
    assert [(p.company, p.fiscal_year) for p in report.periods] == [("walmart", 2026)]
    assert (report.dropped_findings, meta.dropped_citations) == (0, 0)
    assert meta.cost_usd == pytest.approx(0.003)  # two areas and the summary, 0.001 each
    assert report.prompt_version == "report_v1" == meta.prompt_version
    first = llm.calls[0]["messages"][-1]["content"]  # type: ignore[index]
    assert "regulatory_legal" in first and "growth_opportunities" not in first.split("<facts>")[0]


def test_a_finding_with_an_invented_quote_is_dropped_and_counted() -> None:
    bad = finding(quote="this sentence is in no filing at all")
    ((report, meta), _, _) = run([area_json(risks=[finding(), bad]), area_json(), summary_json()])
    assert len(report.risks) == 1 and report.dropped_findings == 1
    assert meta.dropped_citations == 1


def test_an_unknown_chunk_id_is_dropped() -> None:
    ((report, _), _, _) = run(
        [area_json(risks=[finding(chunk_id="zzz")]), area_json(), summary_json()]
    )
    assert report.risks == [] and report.dropped_findings == 1


def test_a_number_from_the_facts_is_allowed_without_a_citation_for_it() -> None:
    explanation = "Tariffs cost $1,200 million against revenue of 713,163 million."
    script = [area_json(risks=[finding(explanation)]), area_json(), summary_json()]
    ((with_facts, _), _, _) = run(list(script), facts=FACTS)
    ((without, _), _, _) = run(list(script))
    assert len(with_facts.risks) == 1  # 713,163 occurs in the facts block
    assert without.risks == [] and without.dropped_findings == 1  # nobody can source it


def test_an_invented_number_is_dropped_even_with_facts() -> None:
    ((report, _), _, _) = run(
        [area_json(risks=[finding("Tariffs cost $9,999 million.")]), area_json(), summary_json()],
        facts=FACTS,
    )
    assert report.risks == [] and report.dropped_findings == 1


def test_a_summary_with_a_number_is_replaced_by_a_plain_sentence() -> None:
    ((report, _), _, _) = run(
        [area_json(risks=[finding()]), area_json(), summary_json("Tariffs cost $5,555 million.")]
    )
    assert "5,555" not in report.executive_summary
    assert "1 risk findings" in report.executive_summary


def test_a_thin_area_is_skipped_without_a_model_call() -> None:
    ((report, meta), llm, _) = run([], stub=Stub(best=0.3))
    assert llm.calls == [] and report.risks == [] and meta.cost_usd == 0
    assert "0 risk findings" in report.executive_summary


def test_one_failing_area_does_not_end_the_report() -> None:
    ((report, _), _, _) = run(
        ["not json", "still not json", area_json(growth=[finding()]), summary_json()]
    )
    assert report.risks == [] and len(report.growth_opportunities) == 1


def test_critical_is_not_a_severity() -> None:
    ((report, _), _, _) = run(
        [area_json(risks=[finding(severity="Critical")])] * 2 + [area_json(), summary_json()]
    )
    assert report.risks == []  # both tries were invalid: the area was skipped


def test_the_cost_cap_stops_further_areas() -> None:
    ((report, _), llm, _) = run(
        [area_json(risks=[finding()]), area_json(), summary_json()], max_cost_usd=0.001
    )
    assert len(llm.calls) == 2  # the first area, then the summary; the second area was not run
    assert len(report.risks) == 1


# --- facts in question answering ----------------------------------------------------------------


def test_qa_with_facts_uses_qa_v2_and_accepts_numbers_from_the_facts() -> None:
    answer_json = json.dumps(
        {
            "answer": "Revenue was 713,163 million.",
            "insufficient_evidence": False,
            "citations": [{"chunk_id": "w1", "quote": QUOTE}],
        }
    )
    llm = FakeLLM([answer_json])
    answer, meta = answer_question(
        "revenue?", company="walmart", retriever=Stub(), llm=llm, facts=FACTS
    )
    assert meta.prompt_version == "qa_v2" and not answer.insufficient_evidence
    assert "713,163 USD millions" in llm.calls[0]["messages"][-1]["content"]  # type: ignore[index]


def test_qa_without_facts_still_uses_qa_v1_and_refuses_unsourced_numbers() -> None:
    answer_json = json.dumps(
        {
            "answer": "Revenue was 713,163 million.",
            "insufficient_evidence": False,
            "citations": [{"chunk_id": "w1", "quote": QUOTE}],
        }
    )
    answer, meta = answer_question(
        "revenue?", company="walmart", retriever=Stub(), llm=FakeLLM([answer_json])
    )
    assert meta.prompt_version == "qa_v1" and answer.insufficient_evidence


# --- the facts block can be cited, refusals go through the guard (ADR 0007) -------------------


def _ask(output: dict[str, object], facts: str = FACTS) -> object:
    answer, _ = answer_question(
        "revenue?",
        company="walmart",
        retriever=Stub(),
        llm=FakeLLM([json.dumps(output)]),
        facts=facts,
    )
    return answer


def test_a_citation_of_the_facts_block_is_valid_when_its_quote_is_in_the_facts() -> None:
    answer = _ask(
        {
            "answer": "Revenue was 713,163 USD millions.",
            "insufficient_evidence": False,
            "citations": [{"chunk_id": "facts", "quote": "revenue (Revenues), FY2026"}],
        }
    )
    assert not answer.insufficient_evidence  # type: ignore[attr-defined]
    [citation] = answer.citations  # type: ignore[attr-defined]
    assert citation.chunk_id == "facts" and citation.source_label == "XBRL facts"
    assert answer.periods == []  # type: ignore[attr-defined]  # the facts block has no period


def test_a_facts_citation_with_a_quote_that_is_not_in_the_facts_is_dropped() -> None:
    answer = _ask(
        {
            "answer": "Revenue was 713,163 USD millions.",
            "insufficient_evidence": False,
            "citations": [{"chunk_id": "facts", "quote": "revenue rose by a record amount"}],
        }
    )
    assert answer.insufficient_evidence  # type: ignore[attr-defined]


def test_a_refusal_with_a_valid_citation_keeps_its_text_and_citation() -> None:
    answer = _ask(
        {
            "answer": "Only tariff costs are covered: Tariffs cost Walmart $1,200 million.",
            "insufficient_evidence": True,
            "citations": [{"chunk_id": "w1", "quote": QUOTE}],
        }
    )
    assert answer.insufficient_evidence and len(answer.citations) == 1  # type: ignore[attr-defined]
    assert "1,200" in answer.answer  # type: ignore[attr-defined]


def test_a_refusal_without_a_valid_citation_becomes_the_standard_text() -> None:
    from filinglens.core.qa import INSUFFICIENT

    answer = _ask(
        {
            "answer": "Walmart is involved in several lawsuits.",
            "insufficient_evidence": True,
            "citations": [],
        }
    )
    assert answer.answer == INSUFFICIENT and answer.citations == []  # type: ignore[attr-defined]


def test_a_chunk_id_written_into_the_answer_is_not_read_as_numbers() -> None:
    answer = _ask(
        {
            "answer": "Tariffs cost Walmart (see c419e39f2793169e) $1,200 million.",
            "insufficient_evidence": False,
            "citations": [{"chunk_id": "w1", "quote": QUOTE}],
        }
    )
    assert not answer.insufficient_evidence  # type: ignore[attr-defined]
