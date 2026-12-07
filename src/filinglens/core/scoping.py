"""Which documents a question is about, decided by code from the question text (no LLM).

The evaluation of stage 3 scoped retrieval with the periods written in the dataset record (an
oracle: the product does not know them). This module derives the scope from the question and
from what is indexed, so a rung of the ladder can be compared without that advantage:

    company scope    one group per company named in the question (any fiscal year)
    document scope   one group per (company, fiscal year) document

A company is named by its name or ticker. A year is named by "FY2025", "fiscal 2025" or a bare
year that is indexed for the company. A question that names no year uses the latest indexed year of
the company, unless it speaks of change over time ("changed", "year over year", "last two fiscal
years", "compared with") - then every indexed year. A question that names no company is about
every indexed company.
"""

import re
from collections.abc import Callable, Mapping, Sequence

Scope = tuple[str, int | None]  # (company, fiscal year or None for any)

TICKERS = {"apple": "AAPL", "walmart": "WMT", "costco": "COST"}
_YEAR = re.compile(r"(?<!\d)(20\d{2})(?!\d)")
_OVER_TIME = re.compile(
    r"\b(chang(?:e|ed|es)|year[- ]over[- ]year|yoy|grew|grow(?:th|n)?|increas(?:e|ed)|"
    r"decreas(?:e|ed)|declin(?:e|ed)|trend|compared (?:with|to)|versus|vs\.?|"
    r"last (?:two|2|three|3) (?:fiscal )?years|two fiscal years|prior year|previous year|"
    r"between fiscal|from fiscal)\b",
    re.IGNORECASE,
)


def companies_in(question: str, indexed: Sequence[str]) -> list[str]:
    """The indexed companies the question names (by name or ticker); all of them if none."""
    return named_companies(question, indexed) or list(indexed)


def named_companies(question: str, indexed: Sequence[str]) -> list[str]:
    """The indexed companies the question names (by name or ticker); empty if none."""
    found = [
        c
        for c in indexed
        if re.search(rf"\b{re.escape(c)}\b", question, re.IGNORECASE)
        or (c in TICKERS and re.search(rf"\b{TICKERS[c]}\b", question))
    ]
    return found


def years_in(question: str, available: Sequence[int]) -> list[int]:
    """The fiscal years of `available` that the question names, else the latest one, or all of
    them when the question speaks of change over time."""
    ordered = sorted(available)
    if not ordered:
        return []
    named = [int(y) for y in _YEAR.findall(question) if int(y) in ordered]
    if named:
        return sorted(set(named))
    return ordered if _OVER_TIME.search(question) else [ordered[-1]]


def question_scopes(
    question: str,
    indexed: Sequence[str],
    years_of: Callable[[str], Sequence[int]],
    *,
    per_document: bool,
) -> list[Scope]:
    """The retrieval groups of a question: per company, or per (company, fiscal year)."""
    scopes: list[Scope] = []
    for company in companies_in(question, indexed):
        if per_document:
            years = years_in(question, years_of(company))
            scopes += [(company, y) for y in years] or [(company, None)]
        else:
            scopes.append((company, None))
    return scopes


def scope_function(
    indexed: Sequence[str], years_of: Mapping[str, Sequence[int]], *, per_document: bool
) -> Callable[[str], list[Scope]]:
    return lambda question: question_scopes(
        question, indexed, lambda c: years_of.get(c, ()), per_document=per_document
    )
