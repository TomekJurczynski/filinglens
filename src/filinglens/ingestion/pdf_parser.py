"""Parser for uploaded PDF reports: text and tables page by page, with page numbers."""

from dataclasses import dataclass
from pathlib import Path

import pdfplumber
from pdfplumber.page import Page


class PdfTooLargeError(ValueError):
    """The PDF has more pages than the configured limit."""


@dataclass(frozen=True)
class PdfPage:
    number: int  # 1-based, as printed in citations ("report.pdf, p. 23")
    text: str  # page text followed by its tables as pipe-separated rows


@dataclass(frozen=True)
class ParsedPdf:
    pages: list[PdfPage]

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.pages)


def _render_table(rows: list[list[str | None]]) -> str:
    """Same format as the HTML parser: each non-empty cell is followed by " |"."""
    lines = []
    for row in rows:
        cells = [" ".join((cell or "").split()) for cell in row]
        cells = [c for c in cells if c]
        if cells:
            lines.append(" ".join(f"{c} |" for c in cells))
    return "\n".join(lines)


def _page_text(page: Page) -> str:
    tables = page.find_tables()
    boxes = [t.bbox for t in tables]

    def outside_tables(obj: dict[str, object]) -> bool:
        if "x0" not in obj:
            return True
        x0, x1, top, bottom = (float(obj[k]) for k in ("x0", "x1", "top", "bottom"))  # type: ignore[arg-type]
        return not any(
            x0 >= bx0 - 1 and x1 <= bx1 + 1 and top >= by0 - 1 and bottom <= by1 + 1
            for bx0, by0, bx1, by1 in boxes
        )

    body = (page.filter(outside_tables) if boxes else page).extract_text() or ""
    rendered = [r for t in tables if (r := _render_table(t.extract()))]
    return "\n".join(part for part in [body.strip(), *rendered] if part)


def parse_pdf(source: Path | str, max_pages: int | None = None) -> ParsedPdf:
    """Parse a PDF into pages. Raises PdfTooLargeError above `max_pages`."""
    with pdfplumber.open(source) as pdf:
        if max_pages is not None and len(pdf.pages) > max_pages:
            raise PdfTooLargeError(f"PDF has {len(pdf.pages)} pages; the limit is {max_pages}")
        return ParsedPdf([PdfPage(page.page_number, _page_text(page)) for page in pdf.pages])
