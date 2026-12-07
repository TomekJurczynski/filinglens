import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import respx
from tenacity.wait import wait_none

from filinglens.ingestion.edgar import COMPANYFACTS_URL, EdgarClient, RateLimiter
from filinglens.ingestion.facts import (
    METRICS,
    FactsStore,
    facts_text,
    format_millions,
    percent_change,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "edgar"
AAPL, WMT = 320193, 104169
FY26, FY25 = date(2026, 9, 26), date(2025, 9, 27)


def fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"companyfacts_{name}.json").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def entry(
    val: int,
    end: str,
    start: str | None,
    filed: str,
    *,
    form: str = "10-K",
    fp: str = "FY",
    accn: str = "0000000000-26-000001",
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "end": end,
        "val": val,
        "accn": accn,
        "fy": 2026,
        "fp": fp,
        "form": form,
        "filed": filed,
    }
    if start:
        row["start"] = start
    return row


def company(tag: str, *entries: dict[str, Any]) -> dict[str, Any]:
    return {"facts": {"us-gaap": {tag: {"units": {"USD": list(entries)}}}}}


@pytest.fixture
def store() -> FactsStore:
    db = FactsStore(":memory:")
    db.load_company_facts(AAPL, fixture("aapl"))
    db.load_company_facts(WMT, fixture("wmt"))
    return db


# --- loading ----------------------------------------------------------------------------


def test_only_annual_10k_facts_are_stored(store: FactsStore) -> None:
    raw = fixture("aapl")
    quarterly = sum(
        1
        for b in raw["facts"]["us-gaap"].values()
        for e in b["units"]["USD"]
        if e["form"] != "10-K"
    )
    stored = sum(1 for b in raw["facts"]["us-gaap"].values() for e in b["units"]["USD"]) - quarterly
    assert quarterly > 0 and store.count(AAPL) == stored


def test_loading_twice_gives_the_same_rows_and_keeps_other_companies(store: FactsStore) -> None:
    before = (store.count(AAPL), store.count(WMT))
    store.load_company_facts(AAPL, fixture("aapl"))
    assert (store.count(AAPL), store.count(WMT)) == before


def test_a_company_without_facts_loads_nothing() -> None:
    db = FactsStore(":memory:")
    assert db.load_company_facts(1, {}) == 0


# --- the numbers of the reports ---------------------------------------------------------


def test_apple_two_years_match_the_filing(store: FactsStore) -> None:
    revenue = {end: store.get_metric(AAPL, "revenue", end).fact for end in (FY26, FY25)}
    assert revenue[FY26].value == 478_834_000_000  # type: ignore[union-attr]
    assert revenue[FY25].value == 416_161_000_000  # type: ignore[union-attr]
    assert revenue[FY26].tag == "RevenueFromContractWithCustomerExcludingAssessedTax"  # type: ignore[union-attr]
    assert store.get_metric(AAPL, "operating_income", FY26).fact.value == 158_063_000_000  # type: ignore[union-attr]
    assert store.get_metric(AAPL, "net_income", FY26).fact.value == 132_175_000_000  # type: ignore[union-attr]


def test_balances_and_the_debt_split(store: FactsStore) -> None:
    cash = store.get_metric(AAPL, "cash", FY26).fact
    noncurrent = store.get_metric(AAPL, "long_term_debt", FY26).fact
    current = store.get_metric(AAPL, "long_term_debt_current", FY26).fact
    assert cash.value == 36_305_000_000 and cash.start is None  # type: ignore[union-attr]
    assert (noncurrent.value, current.value) == (68_208_000_000, 9_906_000_000)  # type: ignore[union-attr]


def test_walmart_net_sales_and_total_revenues_are_both_available(store: FactsStore) -> None:
    end = date(2026, 1, 31)
    assert store.get_metric(WMT, "revenue", end).fact.value == 706_413_000_000  # type: ignore[union-attr]
    assert store.get_metric(WMT, "total_revenues", end).fact.value == 713_163_000_000  # type: ignore[union-attr]


def test_every_metric_of_the_spec_exists() -> None:
    assert set(METRICS) >= {
        "revenue",
        "operating_income",
        "net_income",
        "cash",
        "long_term_debt",
        "capex",
    }
    assert METRICS["revenue"].tags[0] == "RevenueFromContractWithCustomerExcludingAssessedTax"


# --- picking the right fact -------------------------------------------------------------


def test_the_newest_filed_fact_of_a_period_wins() -> None:
    db = FactsStore(":memory:")
    db.load_company_facts(
        1,
        company(
            "OperatingIncomeLoss",
            entry(100, "2026-12-31", "2026-01-01", "2027-02-01", accn="a-27"),
            entry(105, "2026-12-31", "2026-01-01", "2028-02-01", accn="a-28"),  # restated later
            entry(90, "2026-12-31", "2026-01-01", "2026-12-01", accn="a-26"),
        ),
    )
    fact = db.get_metric(1, "operating_income", date(2026, 12, 31)).fact
    assert (fact.value, fact.accession, fact.filed) == (105, "a-28", date(2028, 2, 1))  # type: ignore[union-attr]


def test_a_quarter_ending_on_the_year_end_is_not_the_year() -> None:
    db = FactsStore(":memory:")
    db.load_company_facts(
        1,
        company(
            "NetIncomeLoss",
            entry(30, "2026-12-31", "2026-10-01", "2027-02-01"),  # 91 days: the fourth quarter
            entry(120, "2026-12-31", "2026-01-01", "2027-02-01"),
        ),
    )
    assert db.get_metric(1, "net_income", date(2026, 12, 31)).fact.value == 120  # type: ignore[union-attr]


def test_a_52_week_year_still_counts_as_a_year() -> None:
    db = FactsStore(":memory:")
    db.load_company_facts(
        1, company("NetIncomeLoss", entry(7, "2026-09-26", "2025-09-28", "2026-11-03"))
    )
    assert db.get_metric(1, "net_income", date(2026, 9, 26)).ok  # 363 days


def test_a_balance_with_a_start_date_is_not_a_balance() -> None:
    db = FactsStore(":memory:")
    db.load_company_facts(
        1,
        company(
            "CashAndCashEquivalentsAtCarryingValue",
            entry(5, "2026-12-31", "2026-01-01", "2027-02-01"),
        ),
    )
    assert not db.get_metric(1, "cash", date(2026, 12, 31)).ok


def test_the_next_candidate_tag_is_used_when_the_first_has_no_value() -> None:
    db = FactsStore(":memory:")
    db.load_company_facts(
        1,
        {
            "facts": {
                "us-gaap": {
                    "RevenueFromContractWithCustomerExcludingAssessedTax": {
                        "units": {"USD": [entry(1, "2020-12-31", "2020-01-01", "2021-02-01")]}
                    },  # another year
                    "Revenues": {
                        "units": {"USD": [entry(9, "2026-12-31", "2026-01-01", "2027-02-01")]}
                    },
                }
            }
        },
    )
    result = db.get_metric(1, "revenue", date(2026, 12, 31))
    assert (result.fact.tag, result.fact.value) == ("Revenues", 9)  # type: ignore[union-attr]


# --- missing metrics ----------------------------------------------------------------------


def test_a_metric_the_company_does_not_report_is_not_ok_and_says_why(store: FactsStore) -> None:
    result = store.get_metric(AAPL, "total_revenues", FY26)
    assert (result.ok, result.fact) == (False, None)
    assert "Revenues" in result.reason and "2026-09-26" in result.reason


def test_an_unknown_period_or_company_is_not_ok(store: FactsStore) -> None:
    assert not store.get_metric(AAPL, "revenue", date(1999, 1, 1)).ok
    assert not store.get_metric(42, "revenue", FY26).ok


# --- derived values -------------------------------------------------------------------------


def test_percent_change_is_computed_in_code_and_marked_derived(store: FactsStore) -> None:
    old = store.get_metric(AAPL, "revenue", FY25).fact
    new = store.get_metric(AAPL, "revenue", FY26).fact
    change = percent_change(old, new)  # type: ignore[arg-type]
    assert change.derived and change.ok
    assert change.value == pytest.approx((478_834 - 416_161) / 416_161 * 100)
    assert change.display == "+15.1%"
    assert change.inputs == (old, new)  # the source values travel with the result


def test_a_decline_is_negative() -> None:
    db = FactsStore(":memory:")
    db.load_company_facts(
        1,
        company(
            "NetIncomeLoss",
            entry(200, "2025-12-31", "2025-01-01", "2026-02-01"),
            entry(150, "2026-12-31", "2026-01-01", "2027-02-01"),
        ),
    )
    old = db.get_metric(1, "net_income", date(2025, 12, 31)).fact
    new = db.get_metric(1, "net_income", date(2026, 12, 31)).fact
    assert percent_change(old, new).display == "-25.0%"  # type: ignore[arg-type]


def test_no_percentage_from_a_zero_or_negative_base() -> None:
    db = FactsStore(":memory:")
    db.load_company_facts(
        1,
        company(
            "NetIncomeLoss",
            entry(-50, "2025-12-31", "2025-01-01", "2026-02-01"),
            entry(10, "2026-12-31", "2026-01-01", "2027-02-01"),
        ),
    )
    old = db.get_metric(1, "net_income", date(2025, 12, 31)).fact
    new = db.get_metric(1, "net_income", date(2026, 12, 31)).fact
    result = percent_change(old, new)  # type: ignore[arg-type]
    assert (result.ok, result.value, result.display) == (False, None, "n/a")
    assert "not positive" in result.reason


def test_facts_with_different_tags_are_not_compared(store: FactsStore) -> None:
    net_sales = store.get_metric(WMT, "revenue", date(2026, 1, 31)).fact
    total = store.get_metric(WMT, "total_revenues", date(2025, 1, 31)).fact
    assert not percent_change(total, net_sales).ok  # type: ignore[arg-type]


# --- download ---------------------------------------------------------------------------------


@respx.mock
def test_company_facts_are_downloaded_once_and_cached(tmp_path: Path) -> None:
    route = respx.get(COMPANYFACTS_URL.format(cik=AAPL)).respond(json=fixture("aapl"))
    client = EdgarClient("T t@example.com", tmp_path, limiter=RateLimiter(1000), wait=wait_none())
    assert client.get_company_facts(AAPL) == client.get_company_facts(AAPL)
    assert route.call_count == 1
    assert route.calls.last.request.headers["user-agent"] == "T t@example.com"


# --- the <facts> text ---------------------------------------------------------------------------


def test_millions_are_printed_the_way_the_filings_print_them() -> None:
    assert format_millions(478_834_000_000) == "478,834"
    assert format_millions(1_500_000) == "1.5"
    assert format_millions(0) == "0"


def test_facts_text_lists_metrics_per_period_and_the_derived_change(store: FactsStore) -> None:
    store.set_entity("apple", AAPL)
    text = facts_text(store, "apple", [(2025, FY25), (2026, FY26)])
    revenue_tag = "RevenueFromContractWithCustomerExcludingAssessedTax"
    assert (
        f"- revenue ({revenue_tag}), FY2026, period ended 2026-09-26: 478,834 USD millions" in text
    )
    assert "FY2025, period ended 2025-09-27" in text
    assert text.index("FY2026") < text.index("FY2025")  # newest first
    change = "revenue change, period ended 2025-09-27 to period ended 2026-09-26: +15.1%"
    assert f"{change} (derived by code)" in text
    assert "total_revenues" not in text  # Apple does not report it: omitted, not zero


def test_facts_text_is_empty_for_a_company_without_cik_or_periods(store: FactsStore) -> None:
    assert facts_text(store, "unknown", [(2026, FY26)]) == ""
    store.set_entity("apple", AAPL)
    assert facts_text(store, "apple", [(1999, date(1999, 1, 1))]) == ""
    assert store.cik_of("apple") == AAPL and store.cik_of("zzz") is None


def test_load_facts_for_stores_rows_and_the_company_name() -> None:
    from filinglens.ingestion.facts import load_facts_for

    class Source:
        def resolve_cik(self, ticker: str) -> int:
            assert ticker == "AAPL"
            return AAPL

        def get_company_facts(self, cik: int) -> dict[str, Any]:
            assert cik == AAPL
            return fixture("aapl")

    db = FactsStore(":memory:")
    rows = load_facts_for(db, Source(), "AAPL", "apple")
    assert rows == db.count(AAPL) > 0 and db.cik_of("apple") == AAPL


def test_facts_text_adds_total_debt_and_its_change_computed_by_code(store: FactsStore) -> None:
    store.set_entity("apple", AAPL)
    text = facts_text(store, "apple", [(2025, FY25), (2026, FY26)])
    # long_term_debt 68,208 + long_term_debt_current 9,906 in FY2026 (see the fixture)
    assert "- total_debt (" in text and "FY2026, period ended 2026-09-26: " in text
    total_lines = [line for line in text.splitlines() if line.startswith("- total_debt (")]
    assert total_lines and all(line.endswith("(derived by code)") for line in total_lines)
    assert "total_debt change, period ended 2025-09-27 to period ended 2026-09-26" in text
