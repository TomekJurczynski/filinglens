"""Parser for 10-K filings downloaded from SEC EDGAR (inline XBRL HTML).

Rules come from docs/edgar-notes.md: skip hidden XBRL content, never insert spaces at inline
element boundaries, drop repeating page headers and footers, recognise Item headings in several
formats, and ignore the table of contents.
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime

from selectolax.lexbor import LexborHTMLParser, LexborNode

# Elements that start a new paragraph. Everything else (span, a, ix:*, b, i...) is inline.
BLOCK_TAGS = frozenset(
    {"div", "p", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "table", "tr", "br", "body"}
)
HEADING_MAX_CHARS = 250  # Costco appends a units note to the Item 7 heading
TOC_MIN_ENTRIES = (
    8  # a run of at least this many Item headings close together is a table of contents
)
TOC_MAX_GAP = 6  # blocks between two neighbouring entries of one table of contents
RUNNING_HEADER_MIN_REPEATS = 5

# Items of a 10-K in their canonical order.
ITEM_ORDER = (
    "1", "1A", "1B", "1C", "2", "3", "4", "5", "6", "7", "7A", "8",
    "9", "9A", "9B", "9C", "10", "11", "12", "13", "14", "15", "16",
)  # fmt: skip
_ITEM_RANK = {item: rank for rank, item in enumerate(ITEM_ORDER)}
_HEADING = re.compile(r"^item\s*(\d{1,2}[A-C]?)\b\s*[.:\u2014\u2013-]?\s*(.*)$", re.IGNORECASE)
_PAGE_NUMBER = re.compile(r"^\d{1,3}$")
FRONT = "Front"


@dataclass(frozen=True)
class Section:
    name: str  # "Item 1A", or "Front" for everything before the first Item
    title: str
    paragraphs: list[str]  # paragraph number n is paragraphs[n - 1]

    @property
    def text(self) -> str:
        return "\n".join(self.paragraphs)


@dataclass(frozen=True)
class ParsedFiling:
    fiscal_year: int | None
    period_end: date | None
    sections: list[Section] = field(default_factory=list)

    def section(self, name: str) -> Section | None:
        return next((s for s in self.sections if s.name == name), None)

    @property
    def text(self) -> str:
        return "\n".join(s.text for s in self.sections)


def parse_10k_html(html: str) -> ParsedFiling:
    tree = LexborHTMLParser(html)
    fiscal_year = _fiscal_year(tree)
    period_end = _period_end(tree)
    blocks = _drop_page_furniture(_blocks(tree))
    return ParsedFiling(fiscal_year, period_end, _split_sections(blocks))


# --- text extraction -------------------------------------------------------------------------


def _blocks(tree: LexborHTMLParser) -> list[str]:
    blocks: list[str] = []
    buffer: list[str] = []
    if tree.body is not None:
        _walk(tree.body, buffer, blocks)
    _flush(buffer, blocks)
    return blocks


def _is_hidden(node: LexborNode) -> bool:
    if node.tag == "ix:header":
        return True
    style = (node.attributes.get("style") or "").replace(" ", "").lower()
    return "display:none" in style


def _walk(node: LexborNode, buffer: list[str], blocks: list[str]) -> None:
    for child in node.iter(include_text=True):
        if child.tag == "-text":
            buffer.append(child.text_content or "")
        elif _is_hidden(child):
            continue
        elif child.tag == "table":
            _flush(buffer, blocks)
            blocks.extend(_render_table(child))
        elif child.tag in BLOCK_TAGS:
            _flush(buffer, blocks)
            _walk(child, buffer, blocks)
            _flush(buffer, blocks)
        else:
            _walk(child, buffer, blocks)  # inline: no spaces added


def _cell_text(cell: LexborNode) -> str:
    blocks: list[str] = []
    buffer: list[str] = []
    _walk(cell, buffer, blocks)
    _flush(buffer, blocks)
    return " ".join(blocks)


def _render_table(table: LexborNode) -> list[str]:
    """Render a table as one paragraph of pipe-separated rows.

    Each non-empty cell is followed by " |", so a row reads
    "Operating income | $ | 29,825 | $ | 29,348 |". Empty cells are skipped and the cells that
    only hold "$" or "%" stay separate, exactly as the filing lays them out. A table with a
    single column is only a layout wrapper: its rows become ordinary paragraphs.
    """
    rows: list[list[str]] = []
    for row in table.css("tr"):
        cells = [_cell_text(c) for c in row.iter() if c.tag in ("td", "th")]
        cells = [c for c in cells if c]
        if cells:
            rows.append(cells)
    if not rows:
        return []
    if max(len(r) for r in rows) == 1:
        return [r[0] for r in rows]
    lines = [" ".join(f"{c} |" for c in r) for r in rows]
    return ["\n".join(lines)]


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def _flush(buffer: list[str], blocks: list[str]) -> None:
    text = _clean("".join(buffer))
    buffer.clear()
    if text:
        blocks.append(text)


# --- page headers and footers ----------------------------------------------------------------


def _drop_page_furniture(blocks: list[str]) -> list[str]:
    shapes = [re.sub(r"\d+", "#", b) for b in blocks]
    counts: dict[str, int] = {}
    for shape in shapes:
        counts[shape] = counts.get(shape, 0) + 1

    def is_furniture(block: str, shape: str) -> bool:
        if _PAGE_NUMBER.match(block) or block.lower() == "table of contents":
            return True
        running_header = "form #-k" in shape.lower() or "form 10-k" in shape.lower()
        return running_header and counts[shape] >= RUNNING_HEADER_MIN_REPEATS

    return [b for b, s in zip(blocks, shapes, strict=True) if not is_furniture(b, s)]


# --- sections --------------------------------------------------------------------------------


def _heading(block: str) -> tuple[str, str] | None:
    if len(block) > HEADING_MAX_CHARS:
        return None
    match = _HEADING.match(block)
    if not match:
        return None
    item = match.group(1).upper()
    return (item, match.group(2).strip()) if item in _ITEM_RANK else None


def _split_sections(blocks: list[str]) -> list[Section]:
    candidates = _without_toc([(i, h) for i, b in enumerate(blocks) if (h := _heading(b))])
    chosen = _choose_headings(candidates, len(blocks))
    sections: list[Section] = []
    starts = [i for i, _ in chosen] + [len(blocks)]
    first = starts[0] if chosen else len(blocks)
    if first > 0:
        sections.append(Section(FRONT, "", blocks[:first]))
    for (index, (item, title)), end in zip(chosen, starts[1:], strict=True):
        sections.append(Section(f"Item {item}", title, blocks[index + 1 : end]))
    return sections


def _without_toc(
    candidates: list[tuple[int, tuple[str, str]]],
) -> list[tuple[int, tuple[str, str]]]:
    """Drop runs of Item headings that look like a table of contents.

    A table of contents is a run of at least TOC_MIN_ENTRIES headings that sit close together
    in canonical Item order AND whose Items all come back later as real headings. The second
    condition matters: the Part III headings at the end of a filing (Items 9 to 15) also sit
    close together, but they are real and appear only once.
    """
    runs: list[list[tuple[int, tuple[str, str]]]] = []
    for candidate in candidates:
        previous = runs[-1][-1] if runs else None
        # a run continues while headings stay close together and in canonical Item order
        if (
            previous
            and candidate[0] - previous[0] <= TOC_MAX_GAP
            and _ITEM_RANK[candidate[1][0]] > _ITEM_RANK[previous[1][0]]
        ):
            runs[-1].append(candidate)
        else:
            runs.append([candidate])

    kept: list[tuple[int, tuple[str, str]]] = []
    for run in runs:
        later = {h[0] for i, h in candidates if i > run[-1][0]}
        returns = sum(1 for _, h in run if h[0] in later)
        is_toc = len(run) >= TOC_MIN_ENTRIES and returns * 2 >= len(run)
        if not is_toc:
            kept.extend(run)
    return kept


def _choose_headings(
    candidates: list[tuple[int, tuple[str, str]]], total: int
) -> list[tuple[int, tuple[str, str]]]:
    """Pick one heading per Item (the one followed by the most text, so a repeated page
    header such as "Item 1A. Risk Factors (continued)" loses), then keep canonical Item order."""
    ends = [c[0] for c in candidates[1:]] + ([total] if candidates else [])
    best: dict[str, tuple[int, int, tuple[str, str]]] = {}
    for (index, heading), end in zip(candidates, ends, strict=True):
        size = end - index
        if heading[0] not in best or size > best[heading[0]][0]:
            best[heading[0]] = (size, index, heading)
    ordered = sorted((index, heading) for _, index, heading in best.values())
    chosen: list[tuple[int, tuple[str, str]]] = []
    for index, heading in ordered:
        if not chosen or _ITEM_RANK[heading[0]] > _ITEM_RANK[chosen[-1][1][0]]:
            chosen.append((index, heading))
    return chosen


# --- fiscal period from dei fields -----------------------------------------------------------


def _dei_text(tree: LexborHTMLParser, name: str) -> str | None:
    node = tree.css_first(f'[name="{name}"]')
    return _clean(node.text()) if node is not None else None


def _fiscal_year(tree: LexborHTMLParser) -> int | None:
    value = _dei_text(tree, "dei:DocumentFiscalYearFocus")
    return int(value) if value and value.isdigit() else None


def _period_end(tree: LexborHTMLParser) -> date | None:
    value = _dei_text(tree, "dei:DocumentPeriodEndDate")
    if not value:
        return None
    for pattern in ("%B %d, %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, pattern).date()
        except ValueError:
            continue
    return None
