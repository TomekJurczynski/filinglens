from datetime import date
from pathlib import Path

import pytest

from filinglens.ingestion.html_parser import ParsedFiling, parse_10k_html

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "mini_10k.html"


@pytest.fixture(scope="module")
def filing() -> ParsedFiling:
    return parse_10k_html(FIXTURE.read_text(encoding="utf-8"))


def test_recognizes_items_1_1a_and_7(filing: ParsedFiling) -> None:
    names = [s.name for s in filing.sections]
    assert names == ["Front", "Item 1", "Item 1A", "Item 7", "Item 8"]
    assert filing.section("Item 1A") is not None
    assert filing.section("Item 1A").title == "Risk Factors"  # type: ignore[union-attr]


def test_table_of_contents_entries_are_not_sections(filing: ParsedFiling) -> None:
    assert [s.name for s in filing.sections].count("Item 1A") == 1
    assert "Our suppliers may fail" in filing.section("Item 1A").text  # type: ignore[union-attr]


def test_heading_formats_are_all_recognised(filing: ParsedFiling) -> None:
    # "ITEM 1.BUSINESS" (no space), "Item 1A. Risk Factors" and a typographic apostrophe
    assert filing.section("Item 1").title == "BUSINESS"  # type: ignore[union-attr]
    assert filing.section("Item 7").title.startswith("Management")  # type: ignore[union-attr]


def test_cross_reference_inside_a_paragraph_is_not_a_heading(filing: ParsedFiling) -> None:
    business = filing.section("Item 1")
    assert business is not None
    assert any("See Item 7 of this report" in p for p in business.paragraphs)


def test_inline_elements_do_not_add_spaces(filing: ParsedFiling) -> None:
    risk = filing.section("Item 1A")
    assert risk is not None
    assert "entry of a judgment of $100 million and to maintain" in risk.text
    assert "through stores and online" in filing.text


def test_hidden_content_is_dropped(filing: ParsedFiling) -> None:
    assert "HIDDEN-XBRL-HEADER-TEXT" not in filing.text
    assert "DISPLAY-NONE-TEXT" not in filing.text


def test_running_headers_page_numbers_and_toc_labels_are_dropped(filing: ParsedFiling) -> None:
    assert "Form 10-K" not in filing.text
    assert "Table of Contents" not in filing.text
    risk = filing.section("Item 1A")
    assert risk is not None
    assert risk.paragraphs[-1] == "Cybersecurity incidents could disrupt operations."


def test_fiscal_year_and_period_end_come_from_dei_fields(filing: ParsedFiling) -> None:
    assert filing.fiscal_year == 2026
    assert filing.period_end == date(2026, 1, 31)  # nested ix:nonNumeric inside the date field


def test_paragraphs_are_numbered_from_one_within_a_section(filing: ParsedFiling) -> None:
    risk = filing.section("Item 1A")
    assert risk is not None
    assert risk.paragraphs[0].startswith("Our suppliers may fail")
