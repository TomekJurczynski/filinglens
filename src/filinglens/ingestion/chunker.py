"""Chunker: splits parsed filings into overlapping chunks with stable ids.

The guarantee that the evaluation relies on (docs/01-technical-spec.md, 6.1 and 9.1):

    inside one unit (an HTML section or a PDF page) every window of `overlap` characters lies
    entirely inside at least one chunk.

It follows from two facts about consecutive chunks: each starts at least `overlap` characters
before the previous one ends, and the first chunk starts at the beginning and the last ends at
the end of the unit. A quote of up to `overlap` characters from one unit is therefore never cut
in half by a chunk boundary. RecursiveCharacterTextSplitter does not give this guarantee, so the
overlap logic is written here, on plain offsets into the unit text.
"""

import hashlib
import re
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from filinglens.core.schemas import Chunk, DocType
from filinglens.ingestion.html_parser import FRONT, ParsedFiling
from filinglens.ingestion.pdf_parser import ParsedPdf

DEFAULT_CHUNK_SIZE = 900
DEFAULT_CHUNK_OVERLAP = 120

_CLOSERS = "\"')]"

# A table is one paragraph of rows separated by newlines (html_parser._render_table). Leading rows
# without a number (other than a year) are its header.
MAX_HEADER_ROWS = 3
MAX_HEADER_CHARS = 300
_NUMBER = re.compile(r"^[(\$\s]*-?\d[\d,]*(\.\d+)?[)\s%]*$")
_YEAR = re.compile(r"^(19|20)\d{2}$")


@dataclass(frozen=True)
class Piece:
    """One chunk of a unit, as offsets into the unit text."""

    start: int  # first character of the chunk (inside the overlap, except for the first chunk)
    end: int  # one past the last character
    text: str  # unit_text[start:end]
    new_start: int  # first character of the NEW content, i.e. after the overlap
    paragraph: int  # 1-based paragraph that contains `new_start`


def make_chunk_id(company: str, doc_id: str, location: str, index: int) -> str:
    """sha256(company | doc_id | location | index)[:16]; the same input gives the same id."""
    raw = "|".join([company, doc_id, location, str(index)])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def normalize_paragraphs(paragraphs: Sequence[str]) -> list[str]:
    """Strip every paragraph and drop empty ones; the result defines the unit text."""
    return [p.strip() for p in paragraphs if p.strip()]


def unit_text(paragraphs: Sequence[str]) -> str:
    return "\n".join(normalize_paragraphs(paragraphs))


# --- finding boundaries ----------------------------------------------------------------------


def _chunk_end(text: str, low: int, high: int) -> int:
    """Pick where a chunk ends, in [low, high], preferring the largest position of the best kind:
    line or paragraph boundary, then sentence end, then word boundary, then a hard cut."""
    for e in range(high, low - 1, -1):  # paragraph / table row boundary
        if text[e] == "\n":
            return _trim_end(text, e, low)
    for e in range(high, low - 1, -1):  # sentence end
        if text[e].isspace() and _ends_sentence(text, e):
            return _trim_end(text, e, low)
    for e in range(high, low - 1, -1):  # word boundary
        if text[e].isspace():
            return _trim_end(text, e, low)
    return high  # one long token (for example a URL): cut it


def _ends_sentence(text: str, end: int) -> bool:
    """True when the text before `end` finishes with ".", "!" or "?" (maybe closed by a quote)."""
    before = text[end - 1]
    if before in _CLOSERS and end >= 2:
        before = text[end - 2]
    return before in ".!?"


def _trim_end(text: str, end: int, low: int) -> int:
    while end > low and text[end - 1].isspace():
        end -= 1
    return end


def _next_start(text: str, low: int, high: int) -> int:
    """Start of the next chunk: the latest word start in [low, high], so that it lies at least
    `overlap` characters before the end of the previous chunk without cutting a word."""
    for p in range(high, low - 1, -1):
        if text[p - 1].isspace() and not text[p].isspace():
            return p
    return high  # no word start in range: the range is a single token, cut it


def _first_non_space(text: str, position: int) -> int:
    while position < len(text) and text[position].isspace():
        position += 1
    return position


def split_offsets(text: str, size: int, overlap: int) -> list[tuple[int, int, int]]:
    """Return (start, end, new_start) for each chunk of `text`."""
    if overlap <= 0:
        raise ValueError("overlap must be positive")
    if size <= 2 * overlap:
        raise ValueError(f"size ({size}) must be larger than twice the overlap ({overlap})")
    n = len(text)
    min_length = (size + overlap) // 2  # shorter only for the last chunk; keeps starts moving
    offsets: list[tuple[int, int, int]] = []
    start, new_start = 0, 0
    while True:
        last = start + size >= n
        end = n if last else _chunk_end(text, start + min_length, start + size)
        offsets.append((start, end, new_start))
        if end >= n:
            return offsets
        new_start = _first_non_space(text, end)
        start = _next_start(text, start + 1, end - overlap)


def table_header(paragraph: str) -> str:
    """The header rows of a table paragraph ("" for ordinary text or a table without a header).

    The header is the run of leading rows (at most MAX_HEADER_ROWS) that hold no number except a
    year, e.g. "Fiscal Year Ended | Sep 28, 2024 | Sep 30, 2023 |"."""
    rows = paragraph.split("\n")
    if len(rows) < 3:
        return ""
    header: list[str] = []
    for row in rows[:MAX_HEADER_ROWS]:
        cells = [c.strip() for c in row.split("|") if c.strip()]
        if any(_NUMBER.match(c) and not _YEAR.match(c) for c in cells):
            break
        header.append(row)
    text = "\n".join(header)
    return text if header and len(text) <= MAX_HEADER_CHARS else ""


def split_unit(
    paragraphs: Sequence[str], size: int, overlap: int, *, table_headers: bool = False
) -> list[Piece]:
    """Split one unit (a section or a page) given as paragraphs.

    With `table_headers`, a chunk that starts inside a table, after its header rows, gets the
    header rows put in front of its text (`Piece.text` is then longer than `text[start:end]`;
    offsets, paragraph and therefore chunk ids do not change)."""
    clean = normalize_paragraphs(paragraphs)
    if not clean:
        return []
    text = "\n".join(clean)
    paragraph_starts = []
    position = 0
    for p in clean:
        paragraph_starts.append(position)
        position += len(p) + 1
    pieces: list[Piece] = []
    for s, e, ns in split_offsets(text, size, overlap):
        body = text[s:e]
        if table_headers:
            index = bisect_right(paragraph_starts, s) - 1
            header = table_header(clean[index])
            if header and s - paragraph_starts[index] > len(header):
                body = f"{header}\n{body}"
        pieces.append(Piece(s, e, body, ns, bisect_right(paragraph_starts, ns)))
    return pieces


# --- documents -------------------------------------------------------------------------------


def chunk_filing(
    filing: ParsedFiling,
    *,
    company: str,
    doc_id: str,
    ticker: str | None = None,
    doc_type: DocType = "10-K",
    size: int = DEFAULT_CHUNK_SIZE,
    overlap: int = DEFAULT_CHUNK_OVERLAP,
    table_headers: bool = False,
) -> list[Chunk]:
    """Chunks of a 10-K. The cover page ("Front") is not indexed."""
    if filing.fiscal_year is None:
        raise ValueError(f"{doc_id}: the filing has no dei:DocumentFiscalYearFocus")
    chunks: list[Chunk] = []
    for section in filing.sections:
        if section.name == FRONT:
            continue
        for index, piece in enumerate(
            split_unit(section.paragraphs, size, overlap, table_headers=table_headers)
        ):
            # location and label point at the paragraph where the NEW content starts
            location = f"{section.name}:{piece.paragraph}"
            chunks.append(
                Chunk(
                    chunk_id=make_chunk_id(company, doc_id, location, index),
                    text=piece.text,
                    company=company,
                    ticker=ticker,
                    doc_id=doc_id,
                    doc_type=doc_type,
                    year=filing.fiscal_year,
                    period_end=filing.period_end,
                    location=location,
                    section=section.name,
                    paragraph=piece.paragraph,
                    source_label=f"{doc_id}, {section.name}, para {piece.paragraph}",
                )
            )
    return chunks


def chunk_pdf(
    pdf: ParsedPdf,
    *,
    company: str,
    doc_id: str,
    year: int,
    period_end: date | None = None,
    ticker: str | None = None,
    size: int = DEFAULT_CHUNK_SIZE,
    overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[Chunk]:
    """Chunks of an uploaded PDF; `doc_id` is the file name, e.g. "report.pdf"."""
    chunks: list[Chunk] = []
    for page in pdf.pages:
        for index, piece in enumerate(split_unit([page.text], size, overlap)):
            location = str(page.number)
            chunks.append(
                Chunk(
                    chunk_id=make_chunk_id(company, doc_id, location, index),
                    text=piece.text,
                    company=company,
                    ticker=ticker,
                    doc_id=doc_id,
                    doc_type="pdf",
                    year=year,
                    period_end=period_end,
                    location=location,
                    page=page.number,
                    source_label=f"{doc_id}, p. {page.number}",
                )
            )
    return chunks
