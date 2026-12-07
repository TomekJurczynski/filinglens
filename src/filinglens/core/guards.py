"""Citation guard: a rule in code that removes claims without a real source (spec 8.3).

The model proposes citations (a chunk id and a quote) and writes an explanation. Code decides
what survives. Three checks, in this order:

1. **Chunk id.** The id must belong to the evidence of this request. An id that exists in the
   index but was not retrieved (for example another company's chunk) is as invalid as an
   invented one.
2. **Quote.** After whitespace normalisation the quote must occur in the text of that chunk.
   If it does not, a fuzzy match (rapidfuzz, similarity >= 0.9) is tried, because models drop
   a comma or change a quotation mark. Fuzzy matching is for whitespace and punctuation, never
   for digits: the numbers inside the quote must be identical to the numbers inside the
   matching window of the chunk. A quote shorter than 10 characters proves nothing and is
   rejected.
3. **Numbers in the explanation** (`unsupported_numbers`). Every number in the text must occur
   in a chunk that survived checks 1 and 2. Numbers are compared EXACTLY: no rounding and no
   unit conversion ("29.8 billion" does not match "29,825" million), because a number the model
   computed is not evidence. Only the thousands separator is formatting (29,825 == 29825).
   Numbers that are not claims about the world are ignored: list markers ("1."), "Item 1A",
   form names (10-K), fiscal labels (FY2026, Q3), the fiscal year and period end taken from
   the metadata of the cited chunks, and the month and day of an ISO date (2025-01-31; its
   year is still a claim).

Everything here is a pure function: no network, no model.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from rapidfuzz import fuzz

from filinglens.core.schemas import Chunk, Citation, Finding

MIN_QUOTE_CHARS = 10
FUZZY_THRESHOLD = 90.0  # rapidfuzz scale 0-100, i.e. similarity >= 0.9


class DropReason(StrEnum):
    UNKNOWN_CHUNK = "unknown_chunk"
    QUOTE_TOO_SHORT = "quote_too_short"
    QUOTE_NOT_FOUND = "quote_not_found"


class Cited(Protocol):
    chunk_id: str
    quote: str


@dataclass(frozen=True)
class Dropped:
    chunk_id: str
    quote: str
    reason: DropReason


@dataclass(frozen=True)
class GuardResult[C2: Cited]:
    kept: list[C2]
    dropped: list[Dropped] = field(default_factory=list)
    unsupported_numbers: list[str] = field(default_factory=list)
    # numbers that no cited chunk contains but other chunks of the same evidence do:
    # number -> ids of those chunks (kept visible so a wrong company or year can be found)
    numbers_from_uncited: dict[str, list[str]] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        """The text may be shown: it keeps a citation and every number in it is sourced."""
        return bool(self.kept) and not self.unsupported_numbers


# --- text helpers ----------------------------------------------------------------------------

_CHUNK_ID = re.compile(r"(?<![0-9A-Za-z])[0-9a-f]{16}(?![0-9A-Za-z])")  # make_chunk_id
_NUMBER = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")
_NON_FACTUAL = [
    re.compile(p, re.IGNORECASE | re.MULTILINE)
    for p in (
        r"\bitems?\s+\d{1,2}[a-c]?(?:\s*(?:,|and|or|through|to|-)\s*\d{1,2}[a-c]?)*",
        r"\bforms?\s+\d{1,2}(?:-[a-z])?\b",
        r"\b\d{1,2}-[kq]s?\b",  # 10-K, 10-Q, 8-K and their plurals
        r"\b(?:fy|q)\s?\d{1,4}\b",  # FY2026, Q3
        r"^\s*\(?\d{1,2}[.)]\s",  # list markers at the start of a line
        r"\(\d{1,2}\)",  # (1) footnote or list marker
    )
]


_ISO_DATE = re.compile(r"\b(\d{4})-\d{2}-\d{2}\b")


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def number_tokens(text: str) -> list[str]:
    """Numbers as comparable strings: thousands separators removed, nothing else changed."""
    return [m.replace(",", "") for m in _NUMBER.findall(text)]


def _date_strings(chunk: Chunk) -> list[str]:
    end = chunk.period_end
    if end is None:
        return []
    return [f"{end:%B} {end.day}, {end.year}", end.isoformat(), f"{end:%B} {end.day} {end.year}"]


def claimed_numbers(text: str, chunks: Sequence[Chunk]) -> list[str]:
    """Numbers of `text` that are claims: non-factual numbers and metadata years are removed."""
    cleaned = _CHUNK_ID.sub(" ", text)  # an id the model wrote into the text is not a claim
    for chunk in chunks:
        for date_string in _date_strings(chunk):
            cleaned = re.sub(re.escape(date_string), " ", cleaned, flags=re.IGNORECASE)
    cleaned = _ISO_DATE.sub(r"\1", cleaned)  # 2025-01-31: only the year is a claim
    for pattern in _NON_FACTUAL:
        cleaned = pattern.sub(" ", cleaned)
    years = {str(c.year) for c in chunks} | {str(c.period_end.year) for c in chunks if c.period_end}
    return [n for n in number_tokens(cleaned) if n not in years]


def unsupported_numbers(
    text: str, sources: Sequence[Chunk], ignore: Sequence[str] = ()
) -> list[str]:
    """Numbers claimed in `text` that occur in none of the `sources` (exact comparison).

    `ignore` lists numbers that are not claims here: those the user wrote in the question, which an
    answer repeats in order to correct them ("not 75%, but 68%")."""
    available = {n for c in sources for n in number_tokens(c.text)} | set(ignore)
    missing = [n for n in claimed_numbers(text, sources) if n not in available]
    return list(dict.fromkeys(missing))  # each once, in order of appearance


# --- quotes ----------------------------------------------------------------------------------


def _expand_to_words(text: str, start: int, end: int) -> tuple[int, int]:
    """Widen a window so that it does not cut a word or a number in half."""
    while start > 0 and not text[start - 1].isspace():
        start -= 1
    while end < len(text) and not text[end].isspace():
        end += 1
    return start, end


def quote_in_text(quote: str, text: str) -> bool:
    """True when `quote` is in `text`: exactly (whitespace-normalised) or by a fuzzy match whose
    numbers are identical to the numbers of the matching window."""
    needle, haystack = normalize_ws(quote), normalize_ws(text)
    if needle in haystack:
        return True
    needle, haystack = needle.lower(), haystack.lower()
    if len(needle) > len(haystack):
        return False
    match = fuzz.partial_ratio_alignment(needle, haystack, score_cutoff=FUZZY_THRESHOLD)
    if match is None:
        return False
    start, end = _expand_to_words(haystack, match.dest_start, match.dest_end)
    return number_tokens(needle) == number_tokens(haystack[start:end])


def check_citation(citation: Cited, evidence: Mapping[str, Chunk]) -> DropReason | None:
    """None when the citation is valid, otherwise the reason it is dropped."""
    chunk = evidence.get(citation.chunk_id)
    if chunk is None:
        return DropReason.UNKNOWN_CHUNK
    if len(normalize_ws(citation.quote)) < MIN_QUOTE_CHARS:
        return DropReason.QUOTE_TOO_SHORT
    if not quote_in_text(citation.quote, chunk.text):
        return DropReason.QUOTE_NOT_FOUND
    return None


# --- results ---------------------------------------------------------------------------------


def verify_text[C: Cited](
    text: str,
    citations: Sequence[C],
    evidence: Mapping[str, Chunk],
    extra_sources: Sequence[Chunk] = (),
    question: str = "",
) -> GuardResult[C]:
    """Run all three checks for one claim (an answer or a finding explanation).

    A number of the text must occur exactly in a chunk of this query's evidence (not only in a
    cited one: ADR 0006), or in `extra_sources`, the XBRL facts block that the prompt gave the
    model. Numbers written in the `question` are not claims. The claim still needs a valid
    citation, and `numbers_from_uncited` lists the numbers that rest on an uncited chunk."""
    kept: list[C] = []
    dropped: list[Dropped] = []
    for citation in citations:
        reason = check_citation(citation, evidence)
        if reason is None:
            kept.append(citation)
        else:
            dropped.append(Dropped(citation.chunk_id, citation.quote, reason))
    cited = [*{c.chunk_id: evidence[c.chunk_id] for c in kept}.values(), *extra_sources]
    sources = [*evidence.values(), *extra_sources]
    asked = number_tokens(question)
    unsupported = unsupported_numbers(text, sources, asked)
    from_cited = {n for c in cited for n in number_tokens(c.text)} | set(asked)
    uncited = {
        n: [c.chunk_id for c in evidence.values() if n in number_tokens(c.text)]
        for n in claimed_numbers(text, sources)
        if n not in from_cited and n not in unsupported
    }
    return GuardResult(kept, dropped, unsupported, uncited)


def guard_findings(
    findings: Sequence[Finding],
    evidence: Mapping[str, Chunk],
    on_drop: Callable[[Finding, GuardResult[Citation]], None] | None = None,
    extra_sources: Sequence[Chunk] = (),
) -> tuple[list[Finding], int]:
    """Keep the findings that pass the guard (with only their valid citations).

    Returns the kept findings and how many were dropped; the count goes to
    `Report.dropped_findings` and to the metrics (a rise after a prompt change is a regression).
    """
    kept: list[Finding] = []
    dropped = 0
    for finding in findings:
        result = verify_text(
            f"{finding.title} {finding.explanation}", finding.citations, evidence, extra_sources
        )
        if result.ok:
            kept.append(finding.model_copy(update={"citations": result.kept}))
        else:
            dropped += 1
            if on_drop is not None:
                on_drop(finding, result)
    return kept, dropped
