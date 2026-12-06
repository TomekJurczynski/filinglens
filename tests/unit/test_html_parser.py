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


def test_tables_become_pipe_separated_rows(filing: ParsedFiling) -> None:
    mda = filing.section("Item 7")
    assert mda is not None
    table = next(p for p in mda.paragraphs if "Operating income" in p)
    assert table.splitlines() == [
        "(Amounts in millions) | 2026 | 2025 |",  # the empty cell is skipped
        "Operating income | $ | 29,825 | $ | 29,348 |",
        "Thereafter | 23,255 |",
    ]


def test_single_column_layout_table_stays_plain_text(filing: ParsedFiling) -> None:
    mda = filing.section("Item 7")
    assert mda is not None
    assert "A single-cell layout table keeps its text as a plain paragraph." in mda.paragraphs


def test_table_of_contents_made_of_divs_is_ignored() -> None:
    toc = "".join(f"<div>Item {i}.</div><div>Title</div><div>{i}</div>" for i in range(1, 10))
    body = "".join(
        f"<div>Item {i}. Title {i}</div><div>Text of item {i}.</div>" for i in range(1, 10)
    )
    filing = parse_10k_html(f"<html><body>{toc}{body}</body></html>")
    names = [s.name for s in filing.sections]
    assert names == ["Front"] + [f"Item {i}" for i in range(1, 10)]
    assert filing.section("Item 3").paragraphs == ["Text of item 3."]  # type: ignore[union-attr]


def test_part_iii_headings_at_the_end_are_not_a_table_of_contents() -> None:
    items = ["9", "9A", "9B", "9C", "10", "11", "12", "13", "14"]
    body = "".join(f"<div>Item {i}. Title</div><div>Text {i}.</div>" for i in items)
    filing = parse_10k_html(f"<html><body>{body}</body></html>")
    assert [s.name for s in filing.sections] == [f"Item {i}" for i in items]


def test_short_section_is_not_mistaken_for_a_table_of_contents() -> None:
    html = (
        "<html><body><div>Item 1B. Unresolved Staff Comments</div><div>None.</div>"
        "<div>Item 2. Properties</div><div>We own land.</div></body></html>"
    )
    filing = parse_10k_html(html)
    assert filing.section("Item 1B").paragraphs == ["None."]  # type: ignore[union-attr]
