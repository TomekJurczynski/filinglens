import json
from datetime import date
from pathlib import Path
from typing import Any

from filinglens.agent.tools import (
    MAX_CHUNK_CHARS,
    MAX_CHUNKS,
    CompareCompanies,
    FetchFromSecEdgar,
    GetFinancialTable,
    IngestOutcome,
    SearchFilings,
    ToolBox,
    build_tools,
    catalog,
)
from filinglens.core.interfaces import Retrieval
from filinglens.core.schemas import Chunk, ScoredChunk
from filinglens.ingestion.facts import FactsStore

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "edgar"
WMT_CIK = 104169
FY26, FY25 = date(2026, 1, 31), date(2025, 1, 31)


def chunk(chunk_id: str, company: str = "walmart", text: str = "Tariffs raise costs.") -> Chunk:
    return Chunk(
        chunk_id=chunk_id,
        text=text,
        company=company,
        doc_id=f"{company}_10-K_2026",
        doc_type="10-K",
        year=2026,
        period_end=FY26,
        location="Item 1A:3",
        section="Item 1A",
        paragraph=3,
        source_label=f"{company}_10-K_2026, Item 1A, para 3",
    )


class FakeRetriever:
    def __init__(self, per_company: int = 8, best: float = 0.8) -> None:
        self.per_company = per_company
        self.best = best
        self.calls: list[dict[str, Any]] = []

    def retrieve(self, query: str, **kw: Any) -> Retrieval:
        self.calls.append({"query": query, **kw})
        company = kw["company"]
        hits = [
            ScoredChunk(chunk=chunk(f"{company[0]}{i}", company, "x" * 2000), score=0.9 - i / 100)
            for i in range(self.per_company)
        ]
        return Retrieval(hits[: kw["k"]] if kw.get("k") else hits, self.best)


def facts_store() -> FactsStore:
    store = FactsStore(":memory:")
    data = json.loads((FIXTURES / "companyfacts_wmt.json").read_text(encoding="utf-8"))
    store.load_company_facts(WMT_CIK, data)
    store.set_entity("walmart", WMT_CIK)
    return store


def box(**over: Any) -> ToolBox:
    base: dict[str, Any] = {
        "retriever": FakeRetriever(),
        "companies": lambda: ["walmart", "costco"],
        "tickers": {"walmart": "WMT", "costco": "COST"},
        "periods_of": lambda company: [(2026, FY26), (2025, FY25)],
        "facts": facts_store(),
    }
    return ToolBox(**{**base, **over})


# --- search_filings --------------------------------------------------------------------------


def test_search_returns_at_most_six_trimmed_chunks_with_their_period() -> None:
    retriever = FakeRetriever(per_company=10)
    result = SearchFilings(box(retriever=retriever))(
        {"company": "WMT", "query": "tariffs on imports", "k": 10}
    )
    assert result.ok and len(result.chunks) == MAX_CHUNKS
    first = result.chunks[0]
    assert len(first.text) == MAX_CHUNK_CHARS
    assert (first.company, first.fiscal_year, first.period_end) == ("walmart", 2026, "2026-01-31")
    assert retriever.calls[0]["mode"] == "hybrid" and retriever.calls[0]["company"] == "walmart"


def test_search_of_an_unknown_company_is_an_error_that_names_the_choices() -> None:
    result = SearchFilings(box())({"company": "tesla", "query": "battery supply"})
    assert not result.ok and result.error and "walmart, costco" in result.error
    assert "fetch_from_sec_edgar" in result.error


def test_search_with_bad_arguments_is_an_error_not_an_exception() -> None:
    result = SearchFilings(box())({"company": "walmart", "query": "x"})
    assert not result.ok and result.error and "Invalid arguments" in result.error


def test_search_without_a_hit_is_ok_and_says_what_to_try() -> None:
    empty = box(retriever=FakeRetriever(per_company=0, best=0.0))
    result = SearchFilings(empty)({"company": "walmart", "query": "zero results please"})
    assert result.ok and result.chunks == [] and "Try other words" in result.note


def test_a_failing_retriever_comes_back_as_data() -> None:
    class Broken:
        def retrieve(self, query: str, **kw: Any) -> Retrieval:
            raise RuntimeError("index is gone")

    result = SearchFilings(box(retriever=Broken()))({"company": "walmart", "query": "tariffs"})
    assert not result.ok and result.error and "index is gone" in result.error


# --- get_financial_table ---------------------------------------------------------------------


def test_the_financial_table_has_exact_values_the_source_and_a_derived_change() -> None:
    result = GetFinancialTable(box())(
        {"ticker": "WMT", "metrics": ["operating_income"], "years": [2025, 2026]}
    )
    assert result.ok
    values = {(r.metric, r.fiscal_year): r for r in result.facts}
    assert values[("operating_income", 2026)].ok
    assert values[("operating_income", 2026)].source is not None
    change = values[("operating_income_change_2025_to_2026", 2026)]
    assert change.derived and change.value_usd_millions is not None


def test_a_year_that_is_not_indexed_and_a_missing_metric_are_rows_with_a_reason() -> None:
    result = GetFinancialTable(box())({"ticker": "walmart", "metrics": ["capex"], "years": [2019]})
    assert result.ok and not result.facts[0].ok and "no indexed 10-K" in result.facts[0].note


def test_an_unknown_metric_is_rejected_with_the_list_of_metrics() -> None:
    result = GetFinancialTable(box())({"ticker": "WMT", "metrics": ["ebitda"], "years": [2026]})
    assert not result.ok and result.error and "revenue" in result.error


def test_without_loaded_facts_the_tool_says_to_search_the_text() -> None:
    result = GetFinancialTable(box(facts=None))(
        {"ticker": "WMT", "metrics": ["revenue"], "years": [2026]}
    )
    assert not result.ok and result.error and "search_filings" in result.error


# --- compare_companies -----------------------------------------------------------------------


def test_compare_gives_three_passages_per_company_and_labels_them() -> None:
    result = CompareCompanies(box())(
        {"companies": ["WMT", "COST"], "aspect": "geographic concentration of sales"}
    )
    assert result.ok and result.companies == ["walmart", "costco"]
    assert [c.company for c in result.chunks] == ["walmart"] * 3 + ["costco"] * 3


def test_compare_adds_xbrl_figures_when_the_aspect_names_a_metric() -> None:
    result = CompareCompanies(box(companies=lambda: ["walmart", "costco"]))(
        {"companies": ["walmart", "costco"], "aspect": "net income and margin"}
    )
    assert any(f.metric == "net_income" for f in result.facts)  # walmart has facts, costco none
    assert "costco" in result.note


def test_compare_needs_two_different_known_companies() -> None:
    same = CompareCompanies(box())({"companies": ["WMT", "walmart"], "aspect": "tariffs"})
    one = CompareCompanies(box())({"companies": ["WMT"], "aspect": "tariffs"})
    unknown = CompareCompanies(box())({"companies": ["WMT", "tesla"], "aspect": "tariffs"})
    assert not same.ok and not one.ok and not unknown.ok


# --- fetch_from_sec_edgar --------------------------------------------------------------------


def test_fetch_indexes_through_the_injected_function() -> None:
    seen: list[tuple[str, str, int | None]] = []

    def ingest(ticker: str, form: str, year: int | None) -> IngestOutcome:
        seen.append((ticker, form, year))
        return IngestOutcome("indexed", "aapl_10-K_2025", 412)

    result = FetchFromSecEdgar(box(ingest=ingest))({"ticker": "aapl", "year": 2025})
    assert result.ok and "412 chunks" in result.note and seen == [("AAPL", "10-K", 2025)]


def test_fetch_errors_are_data() -> None:
    def fail(ticker: str, form: str, year: int | None) -> IngestOutcome:
        raise RuntimeError("SEC answered 503")

    assert not FetchFromSecEdgar(box())({"ticker": "AAPL"}).ok  # nothing injected
    assert not FetchFromSecEdgar(box(ingest=fail))({"ticker": "AAPL"}).ok
    assert not FetchFromSecEdgar(box(ingest=fail))({"ticker": "AAPL", "form": "10-Q"}).ok


# --- the catalogue ---------------------------------------------------------------------------


def test_the_catalogue_lists_every_tool_with_when_to_use_it() -> None:
    tools = build_tools(box())
    text = catalog(tools)
    assert list(tools) == [
        "search_filings",
        "get_financial_table",
        "compare_companies",
        "fetch_from_sec_edgar",
    ]
    for tool in tools.values():
        assert "Example" in tool.description and tool.name in text
