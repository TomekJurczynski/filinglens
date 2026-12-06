from pathlib import Path

import pytest

from filinglens.ingestion.pdf_parser import PdfTooLargeError, parse_pdf

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "mini_report.pdf"


def test_every_page_has_its_number() -> None:
    parsed = parse_pdf(FIXTURE)
    assert [p.number for p in parsed.pages] == [1, 2, 3]
    assert parsed.pages[0].text.startswith("Mini Report")
    assert "Cyber attacks could disrupt operations." in parsed.pages[1].text


def test_table_is_in_the_page_text_as_pipe_rows() -> None:
    page = parse_pdf(FIXTURE).pages[2]
    assert "Revenue | 2025 | 2024 |" in page.text.splitlines()
    assert "Net sales | 1,200 | 1,100 |" in page.text.splitlines()


def test_table_cells_are_not_repeated_as_plain_text() -> None:
    page = parse_pdf(FIXTURE).pages[2]
    assert page.text.count("1,200") == 1
    assert "Figures are in millions of dollars." in page.text


def test_page_limit_is_enforced() -> None:
    with pytest.raises(PdfTooLargeError, match="3 pages"):
        parse_pdf(FIXTURE, max_pages=2)
    assert len(parse_pdf(FIXTURE, max_pages=3).pages) == 3
