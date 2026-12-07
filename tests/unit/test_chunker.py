import itertools
from datetime import date
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from filinglens.ingestion.chunker import (
    Piece,
    chunk_filing,
    chunk_pdf,
    make_chunk_id,
    split_unit,
    unit_text,
)
from filinglens.ingestion.html_parser import ParsedFiling, Section, parse_10k_html
from filinglens.ingestion.pdf_parser import ParsedPdf, PdfPage, parse_pdf

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"

# (size, overlap): the three sizes of the stage 3 experiment, plus a tiny one for fast shrinking
SIZES = [(900, 120), (600, 120), (1200, 120), (60, 12)]

# spaces, line breaks and sentence ends make the interesting boundaries; "x" gives long tokens
paragraph_text = st.text(alphabet='abc de.!?"x\n', min_size=1, max_size=1800)
units = st.lists(paragraph_text, min_size=1, max_size=6).filter(
    lambda paragraphs: any(p.strip() for p in paragraphs)
)
sizes = st.sampled_from(SIZES)


def pieces_of(paragraphs: list[str], size: int, overlap: int) -> tuple[str, list[Piece]]:
    return unit_text(paragraphs), split_unit(paragraphs, size, overlap)


# --- guarantees (hypothesis) -----------------------------------------------------------------


@given(units, sizes)
@settings(max_examples=150, deadline=None)
def test_every_window_of_overlap_characters_lies_inside_one_chunk(
    paragraphs: list[str], config: tuple[int, int]
) -> None:
    size, overlap = config
    text, pieces = pieces_of(paragraphs, size, overlap)
    for w in range(max(len(text) - overlap + 1, 1)):
        end = min(w + overlap, len(text))
        assert any(p.start <= w and end <= p.end for p in pieces), (w, text[w:end])


@given(units, sizes)
@settings(max_examples=150, deadline=None)
def test_neighbours_overlap_by_at_least_the_overlap_and_chunks_fit_the_size(
    paragraphs: list[str], config: tuple[int, int]
) -> None:
    size, overlap = config
    _, pieces = pieces_of(paragraphs, size, overlap)
    for piece in pieces:
        assert 0 < len(piece.text) <= size
    for previous, following in itertools.pairwise(pieces):
        assert previous.end - following.start >= overlap
        assert following.start > previous.start  # always moves forward
        assert following.end > previous.end


@given(units, sizes)
@settings(max_examples=150, deadline=None)
def test_no_text_is_lost(paragraphs: list[str], config: tuple[int, int]) -> None:
    size, overlap = config
    text, pieces = pieces_of(paragraphs, size, overlap)
    assert pieces[0].start == 0
    assert pieces[-1].end == len(text)
    assert all(p.text == text[p.start : p.end] for p in pieces)
    rebuilt = pieces[0].text + "".join(
        text[previous.end : following.end] for previous, following in itertools.pairwise(pieces)
    )
    assert rebuilt == text


@given(units, sizes)
@settings(max_examples=100, deadline=None)
def test_same_input_gives_the_same_pieces_and_ids(
    paragraphs: list[str], config: tuple[int, int]
) -> None:
    size, overlap = config
    assert split_unit(paragraphs, size, overlap) == split_unit(paragraphs, size, overlap)
    ids = [
        make_chunk_id("c", "d", f"S:{p.paragraph}", i)
        for i, p in enumerate(split_unit(paragraphs, size, overlap))
    ]
    assert len(set(ids)) == len(ids)


@given(units, sizes)
@settings(max_examples=100, deadline=None)
def test_paragraph_is_the_one_where_the_new_content_starts(
    paragraphs: list[str], config: tuple[int, int]
) -> None:
    size, overlap = config
    clean = [p.strip() for p in paragraphs if p.strip()]
    text, pieces = pieces_of(paragraphs, size, overlap)
    for previous, piece in zip([None, *pieces], pieces, strict=False):
        first_new = previous.end if previous else 0
        while text[first_new].isspace():
            first_new += 1
        assert piece.new_start == first_new
        # independent of the implementation: walk the paragraphs until one contains the offset
        position = 0
        for number, p in enumerate(clean, start=1):
            if first_new <= position + len(p) - 1:
                assert piece.paragraph == number
                break
            position += len(p) + 1


# --- worked examples -------------------------------------------------------------------------


def test_short_unit_is_one_chunk() -> None:
    pieces = split_unit(["Short paragraph.", "Another one."], 900, 120)
    assert len(pieces) == 1
    assert pieces[0].text == "Short paragraph.\nAnother one."
    assert pieces[0].paragraph == 1


def test_toy_text_is_split_at_paragraph_boundaries_with_a_word_aligned_overlap() -> None:
    paragraphs = [
        "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu.",
        "nu xi omicron pi rho sigma tau upsilon phi chi psi omega alpha beta.",
        "gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron.",
    ]
    pieces = split_unit(paragraphs, 100, 20)
    assert [p.paragraph for p in pieces] == [1, 2, 3]
    assert pieces[0].text == paragraphs[0]  # the largest fitting paragraph boundary
    text = unit_text(paragraphs)
    for previous, following in itertools.pairwise(pieces):
        assert text[following.start - 1] == " " or text[following.start - 1] == "\n"
        assert previous.end - following.start >= 20


def test_long_token_is_cut_hard_but_still_overlaps() -> None:
    pieces = split_unit(["x" * 500], 100, 20)
    assert all(len(p.text) <= 100 for p in pieces)
    assert all(a.end - b.start >= 20 for a, b in itertools.pairwise(pieces))
    assert pieces[-1].end == 500


def test_size_must_exceed_twice_the_overlap() -> None:
    with pytest.raises(ValueError, match="twice the overlap"):
        split_unit(["text"], 100, 60)
    with pytest.raises(ValueError, match="positive"):
        split_unit(["text"], 100, 0)


# --- ids and metadata ------------------------------------------------------------------------


def test_chunk_id_is_stable_and_depends_on_every_part() -> None:
    base = make_chunk_id("apple", "aapl_10-K_2025", "Item 1A:14", 3)
    assert base == make_chunk_id("apple", "aapl_10-K_2025", "Item 1A:14", 3)
    assert len(base) == 16
    for other in (
        make_chunk_id("walmart", "aapl_10-K_2025", "Item 1A:14", 3),
        make_chunk_id("apple", "aapl_10-K_2026", "Item 1A:14", 3),
        make_chunk_id("apple", "aapl_10-K_2025", "Item 1A:15", 3),
        make_chunk_id("apple", "aapl_10-K_2025", "Item 1A:14", 4),
    ):
        assert other != base


def _filing() -> ParsedFiling:
    long_paragraphs = [f"Sentence number {i} about suppliers and risks. " * 6 for i in range(8)]
    return ParsedFiling(
        fiscal_year=2026,
        period_end=date(2026, 1, 31),
        sections=[
            Section("Front", "", ["cover page text"]),
            Section("Item 1A", "Risk Factors", long_paragraphs),
            Section("Item 7", "MD&A", ["Revenue grew."]),
        ],
    )


def test_filing_chunks_carry_metadata_and_skip_the_cover_page() -> None:
    chunks = chunk_filing(_filing(), company="walmart", ticker="WMT", doc_id="wmt_10-K_2026")
    assert {c.section for c in chunks} == {"Item 1A", "Item 7"}
    assert all(c.year == 2026 and c.period_end == date(2026, 1, 31) for c in chunks)
    assert all(c.page is None and c.paragraph is not None for c in chunks)
    first = chunks[0]
    assert first.location == "Item 1A:1"
    assert first.source_label == "wmt_10-K_2026, Item 1A, para 1"
    assert len({c.chunk_id for c in chunks}) == len(chunks)
    assert chunks == chunk_filing(
        _filing(), company="walmart", ticker="WMT", doc_id="wmt_10-K_2026"
    )


def test_label_and_location_point_at_the_paragraph_where_new_content_starts() -> None:
    chunks = chunk_filing(_filing(), company="walmart", doc_id="wmt_10-K_2026")
    risk = [c for c in chunks if c.section == "Item 1A"]
    assert len(risk) > 1
    for chunk in risk[1:]:
        assert chunk.paragraph is not None
        assert chunk.location == f"Item 1A:{chunk.paragraph}"
        assert chunk.source_label.endswith(f"para {chunk.paragraph}")
    # paragraph numbers never go backwards
    numbers = [c.paragraph for c in risk if c.paragraph is not None]
    assert numbers == sorted(numbers)


def test_filing_without_fiscal_year_is_rejected() -> None:
    filing = ParsedFiling(None, None, [Section("Item 1", "", ["text"])])
    with pytest.raises(ValueError, match="DocumentFiscalYearFocus"):
        chunk_filing(filing, company="x", doc_id="x_10-K_2026")


def test_pdf_chunks_use_page_numbers() -> None:
    pdf = ParsedPdf([PdfPage(1, "First page."), PdfPage(2, "Second page. " * 100)])
    chunks = chunk_pdf(pdf, company="acme", doc_id="report.pdf", year=2025)
    assert chunks[0].source_label == "report.pdf, p. 1"
    assert chunks[0].page == 1 and chunks[0].section is None and chunks[0].paragraph is None
    assert chunks[0].doc_type == "pdf" and chunks[0].period_end is None
    assert {c.location for c in chunks} == {"1", "2"}


def test_real_fixtures_chunk_without_errors() -> None:
    html = parse_10k_html((FIXTURES / "mini_10k.html").read_text(encoding="utf-8"))
    assert chunk_filing(html, company="mini", doc_id="mini_10-K_2026")
    pdf = parse_pdf(FIXTURES / "mini_report.pdf")
    assert [c.page for c in chunk_pdf(pdf, company="mini", doc_id="mini.pdf", year=2025)] == [
        1,
        2,
        3,
    ]


# --- table headers (experiment, off by default) -------------------------------------------------

HEADER = "Fiscal Year Ended | Sep 28, 2024 | Sep 30, 2023 |\n2025 | 2024 |"
ROWS = [f"Line item {i} | $ | {1000 + i * 7:,} | $ | {900 + i * 5:,} |" for i in range(30)]
TABLE = "\n".join([HEADER, *ROWS])


def test_table_header_is_the_leading_rows_without_numbers_except_years() -> None:
    from filinglens.ingestion.chunker import table_header

    assert table_header(TABLE) == HEADER
    assert table_header("\n".join(ROWS)) == ""  # the first row already has numbers
    assert table_header("Plain paragraph without rows.") == ""
    assert table_header("a | b |\nc | d |") == ""  # too short to be split


def test_split_tables_repeat_the_header_and_nothing_else_changes() -> None:
    plain = split_unit(["Intro text.", TABLE], 400, 60)
    headed = split_unit(["Intro text.", TABLE], 400, 60, table_headers=True)
    assert [(p.start, p.end, p.new_start, p.paragraph) for p in plain] == [
        (p.start, p.end, p.new_start, p.paragraph) for p in headed
    ]  # offsets, and so chunk ids, are the same
    assert headed[0].text == plain[0].text  # the table begins in the first chunk
    assert len(plain) > 2
    for before, after in zip(plain[2:], headed[2:], strict=True):
        assert after.text == HEADER + "\n" + before.text  # chunks deep inside the table


def test_without_the_flag_pieces_are_the_text_slices() -> None:
    text = unit_text(["Intro text.", TABLE])
    assert all(p.text == text[p.start : p.end] for p in split_unit(["Intro text.", TABLE], 400, 60))


def test_the_embedding_text_has_the_context_prefix_only_when_asked() -> None:
    from filinglens.core.schemas import Chunk
    from filinglens.ingestion.pipeline import embedding_text

    chunk = Chunk(
        chunk_id="a" * 16,
        text="Some text.",
        company="apple",
        doc_id="aapl_10-K_2025",
        doc_type="10-K",
        year=2025,
        location="Item 1A:3",
        section="Item 1A",
        paragraph=3,
        source_label="x",
    )
    assert embedding_text(chunk) == "Some text."
    assert embedding_text(chunk, context_prefix=True) == (
        "apple | aapl_10-K_2025 | Item 1A\nSome text."
    )
