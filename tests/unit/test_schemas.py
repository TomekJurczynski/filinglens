from datetime import date

import pytest
from pydantic import ValidationError

from filinglens.core.api_schemas import AskRequest, CompareRequest
from filinglens.core.schemas import Answer, Chunk, Citation, Finding, Period, Report

CITATION = Citation(chunk_id="a1", source_label="aapl_10-K_2025, Item 1A, para 14", quote="text")


def finding(**overrides: object) -> Finding:
    values: dict[str, object] = {
        "title": "Supply concentration",
        "severity": "High",
        "explanation": "Single-source suppliers.",
        "citations": [CITATION],
        **overrides,
    }
    return Finding.model_validate(values)


def test_valid_finding() -> None:
    assert finding().severity == "High"


@pytest.mark.parametrize("severity", ["Critical", "high", "średnie", ""])
def test_unknown_severity_is_rejected(severity: str) -> None:
    with pytest.raises(ValidationError):
        finding(severity=severity)


def test_finding_without_citations_is_rejected() -> None:
    with pytest.raises(ValidationError):
        finding(citations=[])


def test_title_and_explanation_limits() -> None:
    with pytest.raises(ValidationError):
        finding(title="abc")
    with pytest.raises(ValidationError):
        finding(explanation="x" * 801)


def test_citation_quote_limit() -> None:
    with pytest.raises(ValidationError):
        Citation(chunk_id="a", source_label="s", quote="x" * 301)


def test_report_defaults_leave_periods_to_code() -> None:
    report = Report(
        company="apple",
        executive_summary="Summary",
        risks=[finding()],
        growth_opportunities=[],
        model="m",
        prompt_version="report_v1",
    )
    assert report.periods == []
    assert report.dropped_findings == 0


def test_answer_and_period_allow_unknown_period_end() -> None:
    answer = Answer(
        answer="a",
        citations=[],
        insufficient_evidence=True,
        periods=[Period(company="apple", fiscal_year=2025)],
    )
    assert answer.periods[0].period_end is None
    assert Period(company="walmart", fiscal_year=2026, period_end=date(2026, 1, 31)).fiscal_year


def test_chunk_roundtrips_through_json() -> None:
    chunk = Chunk(
        chunk_id="abc",
        text="text",
        company="apple",
        ticker="AAPL",
        doc_id="aapl_10-K_2025",
        doc_type="10-K",
        year=2025,
        period_end=date(2025, 9, 27),
        location="Item 1A:14",
        section="Item 1A",
        paragraph=14,
        source_label="aapl_10-K_2025, Item 1A, para 14",
    )
    assert Chunk.model_validate_json(chunk.model_dump_json()) == chunk


def test_api_request_limits() -> None:
    with pytest.raises(ValidationError):
        AskRequest(ticker="AAPL", question="why")
    with pytest.raises(ValidationError):
        CompareRequest(tickers=["AAPL"], aspect="debt")
    assert AskRequest(ticker="AAPL", question="What are the risks?").mode == "hybrid_rerank"


def test_compare_response_has_optional_periods_filled_by_code() -> None:
    from filinglens.core.api_schemas import CompareResponse, RunMeta

    meta = RunMeta(
        request_id="r", model="m", prompt_version="p", mode="hybrid", cost_usd=0, latency_ms=1
    )
    response = CompareResponse(aspect="debt", per_company={}, summary="s", meta=meta)
    assert response.periods == []
    response = CompareResponse(
        aspect="debt",
        per_company={},
        summary="s",
        periods=[Period(company="walmart", fiscal_year=2026, period_end=date(2026, 1, 31))],
        meta=meta,
    )
    assert response.periods[0].company == "walmart"
