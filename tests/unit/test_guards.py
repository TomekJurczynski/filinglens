from dataclasses import dataclass
from datetime import date

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from rapidfuzz import fuzz

from filinglens.core.guards import (
    DropReason,
    check_citation,
    claimed_numbers,
    guard_findings,
    normalize_ws,
    number_tokens,
    quote_in_text,
    unsupported_numbers,
    verify_text,
)
from filinglens.core.schemas import Chunk, Citation, Finding

TEXT = (
    "Operating income | $ | 29,825 | $ | 29,348 |\n"
    "Total net sales were $416,161 million in fiscal 2025, an increase of 6% compared to 2024. "
    "The Company's supply chain depends on single source suppliers located in Asia."
)


def make_chunk(chunk_id: str = "c1", text: str = TEXT, *, company: str = "apple") -> Chunk:
    return Chunk(
        chunk_id=chunk_id,
        text=text,
        company=company,
        doc_id=f"{company}_10-K_2025",
        doc_type="10-K",
        year=2025,
        period_end=date(2025, 9, 27),
        location="Item 7:1",
        section="Item 7",
        paragraph=1,
        source_label=f"{company}_10-K_2025, Item 7, para 1",
    )


@dataclass(frozen=True)
class Cite:
    chunk_id: str
    quote: str


EVIDENCE = {"c1": make_chunk()}


def reason(chunk_id: str, quote: str) -> DropReason | None:
    return check_citation(Cite(chunk_id, quote), EVIDENCE)


# --- chunk id --------------------------------------------------------------------------------


def test_invented_chunk_id_is_dropped() -> None:
    assert reason("zzz", "single source suppliers located in Asia") is DropReason.UNKNOWN_CHUNK


def test_a_chunk_that_exists_elsewhere_but_is_not_evidence_is_dropped() -> None:
    other_company = make_chunk("w9", company="walmart")  # in the index, not in this request
    assert other_company.chunk_id not in EVIDENCE
    assert reason("w9", "single source suppliers") is DropReason.UNKNOWN_CHUNK


# --- quotes ----------------------------------------------------------------------------------


def test_exact_quote_passes() -> None:
    assert reason("c1", "single source suppliers located in Asia") is None


def test_whitespace_differences_are_ignored() -> None:
    assert reason("c1", "single  source\n suppliers\xa0located in Asia") is None


def test_quote_from_a_table_row_passes() -> None:
    assert reason("c1", "Operating income | $ | 29,825 | $ | 29,348 |") is None


def test_fuzzy_match_tolerates_punctuation_and_case() -> None:
    assert reason("c1", "The Companys supply chain depends on single source suppliers") is None
    assert reason("c1", "total net sales were $416,161 million in fiscal 2025") is None


def test_a_quote_that_is_not_in_the_chunk_is_dropped() -> None:
    assert reason("c1", "The Company plans to acquire a competitor next year") is (
        DropReason.QUOTE_NOT_FOUND
    )


def test_quote_with_one_swapped_digit_is_dropped_although_the_ratio_is_high() -> None:
    quote = "Total net sales were $416,161 million in fiscal 2025, an increase of 6% compared"
    swapped = quote.replace("416,161", "416,191")
    assert fuzz.partial_ratio(swapped, TEXT) >= 90  # fuzzy matching alone would accept it
    assert reason("c1", quote) is None
    assert reason("c1", swapped) is DropReason.QUOTE_NOT_FOUND


def test_quote_with_a_changed_percentage_is_dropped() -> None:
    quote = "an increase of 6% compared to 2024. The Company's supply chain depends on single"
    assert reason("c1", quote) is None
    assert reason("c1", quote.replace("6%", "8%")) is DropReason.QUOTE_NOT_FOUND


def test_quote_shorter_than_ten_characters_is_dropped() -> None:
    assert reason("c1", "the") is DropReason.QUOTE_TOO_SHORT
    assert reason("c1", "  Asia.   ") is DropReason.QUOTE_TOO_SHORT


def test_quote_longer_than_the_chunk_is_dropped() -> None:
    assert reason("c1", TEXT + " and a lot more text that is not there") is (
        DropReason.QUOTE_NOT_FOUND
    )


def test_quote_in_text_helpers() -> None:
    assert normalize_ws("  a \xa0 b\n") == "a b"
    assert number_tokens("$29,825 and 1,234.5 and 6%") == ["29825", "1234.5", "6"]
    assert quote_in_text("Asia", "single source suppliers located in Asia")


# --- numbers ---------------------------------------------------------------------------------


def numbers(text: str) -> list[str]:
    return unsupported_numbers(text, [make_chunk()])


def test_numbers_found_in_the_chunk_are_supported() -> None:
    assert numbers("Net sales were $416,161 million, up 6%.") == []
    assert numbers("Operating income was $29,825 million versus 29,348.") == []


def test_a_number_that_is_nowhere_in_the_chunk_is_unsupported() -> None:
    assert numbers("Net sales were $416,162 million.") == ["416162"]


def test_numbers_are_compared_exactly_without_rounding_or_unit_conversion() -> None:
    assert numbers("Operating income was about 29.8 billion.") == ["29.8"]
    assert numbers("Net sales were $416.2 billion.") == ["416.2"]
    assert numbers("Net sales grew 6.0%.") == ["6.0"]


def test_a_number_computed_by_the_model_is_unsupported() -> None:
    assert numbers("Operating income rose by 477 million.") == ["477"]  # 29,825 - 29,348


def test_numbers_from_chunks_that_were_not_cited_do_not_count() -> None:
    cited = make_chunk("c1", "Revenue was 100 million.")
    uncited_text = "Revenue was 999 million."
    assert unsupported_numbers("Revenue was 999 million.", [cited]) == ["999"]
    assert uncited_text not in cited.text


@pytest.mark.parametrize(
    "text",
    [
        "As described in Item 1A and Items 7 and 7A, sales rose.",
        "According to the Form 10-K and the 10-Q, sales rose.",
        "In FY2025 and Q3 the Company grew.",
        "1. First, sales rose.\n2) Second, margins held.",
        "Sales rose (1) due to volume.",
        "For the year ended September 27, 2025 sales rose; fiscal 2025 was strong.",
        "Period end 2025-09-27 and year 2025.",
        "Ended 2025-09-27, as stated in the metadata.",
    ],
)
def test_non_factual_numbers_are_ignored(text: str) -> None:
    assert claimed_numbers(text, [make_chunk()]) == []


def test_the_year_of_an_iso_date_is_still_a_claim() -> None:
    assert claimed_numbers("Ended 2019-01-31.", [make_chunk()]) == ["2019"]


def test_other_years_are_claims() -> None:
    assert claimed_numbers("Sales were up in 2019.", [make_chunk()]) == ["2019"]


# --- whole claims ----------------------------------------------------------------------------


def test_verify_text_keeps_valid_citations_and_reports_the_dropped() -> None:
    citations = [
        Cite("c1", "single source suppliers located in Asia"),
        Cite("zzz", "invented chunk id"),
        Cite("c1", "something the filing never said at all"),
    ]
    result = verify_text("Suppliers are in Asia.", citations, EVIDENCE)
    assert result.kept == [citations[0]]
    assert [d.reason for d in result.dropped] == [
        DropReason.UNKNOWN_CHUNK,
        DropReason.QUOTE_NOT_FOUND,
    ]
    assert result.ok


def test_a_claim_without_any_valid_citation_is_not_ok() -> None:
    result = verify_text("Suppliers are in Asia.", [Cite("zzz", "invented chunk id")], EVIDENCE)
    assert not result.ok


def test_a_claim_with_an_unsupported_number_is_not_ok() -> None:
    result = verify_text(
        "Net sales were $500 million.", [Cite("c1", "single source suppliers")], EVIDENCE
    )
    assert result.unsupported_numbers == ["500"]
    assert not result.ok


def finding(title: str, explanation: str, *quotes: tuple[str, str]) -> Finding:
    return Finding(
        title=title,
        severity="High",
        explanation=explanation,
        citations=[Citation(chunk_id=i, source_label="x", quote=q) for i, q in quotes],
    )


def test_guard_findings_drops_findings_without_a_source_and_counts_them() -> None:
    good = finding(
        "Supplier concentration", "Single source suppliers.", ("c1", "single source suppliers")
    )
    mixed = finding(
        "Asia exposure",
        "Suppliers are in Asia.",
        ("c1", "single source suppliers located in Asia"),
        ("zzz", "invented chunk id"),
    )
    invented = finding("Invented risk", "Nothing here.", ("zzz", "invented chunk id"))
    wrong_number = finding("Sales claim", "Sales were 7,777.", ("c1", "single source suppliers"))
    seen: list[str] = []
    kept, dropped = guard_findings(
        [good, mixed, invented, wrong_number], EVIDENCE, lambda f, _r: seen.append(f.title)
    )
    assert [f.title for f in kept] == ["Supplier concentration", "Asia exposure"]
    assert [c.chunk_id for c in kept[1].citations] == ["c1"]  # the invented one was removed
    assert dropped == 2
    assert seen == ["Invented risk", "Sales claim"]


# --- properties ------------------------------------------------------------------------------

words = st.text(alphabet="abcdefghij ", min_size=0, max_size=300)


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(words, st.integers(0, 250), st.integers(10, 80))
def test_any_long_enough_substring_of_the_chunk_passes(text: str, start: int, length: int) -> None:
    chunk = make_chunk("p", text)
    piece = text[start : start + length]
    if len(normalize_ws(piece)) >= 10:
        assert check_citation(Cite("p", piece), {"p": chunk}) is None


# --- ADR 0006: a number may come from any chunk of this query's evidence --------------------

OTHER = make_chunk("c2", "Membership fee income was 4,580 million in fiscal 2025.")
TWO = {"c1": make_chunk(), "c2": OTHER}
CITE_C1 = [Cite("c1", "single source suppliers located in Asia")]


def test_a_number_from_an_uncited_chunk_of_the_evidence_is_supported_and_reported() -> None:
    result = verify_text("Suppliers are in Asia; fees were $4,580 million.", CITE_C1, TWO)
    assert result.ok and result.unsupported_numbers == []
    assert result.numbers_from_uncited == {"4580": ["c2"]}


def test_a_number_in_a_cited_chunk_is_not_reported_as_uncited() -> None:
    result = verify_text("Net sales were $416,161 million.", CITE_C1, TWO)
    assert result.ok and result.numbers_from_uncited == {}


def test_a_number_in_no_chunk_of_the_evidence_is_still_unsupported() -> None:
    result = verify_text("Suppliers are in Asia; fees were $4,581 million.", CITE_C1, TWO)
    assert result.unsupported_numbers == ["4581"] and not result.ok


def test_a_supported_number_does_not_replace_the_need_for_a_valid_citation() -> None:
    result = verify_text("Fees were $4,580 million.", [Cite("c2", "this quote is nowhere")], TWO)
    assert result.unsupported_numbers == [] and not result.ok  # no kept citation


def test_numbers_written_in_the_question_are_not_claims() -> None:
    text = "Not 75%: Walmart U.S. was 68% of sales."
    cites = [Cite("c1", "single source suppliers located in Asia")]
    assert verify_text(text, cites, TWO, question="Is it 75% of sales?").unsupported_numbers == [
        "68"
    ]
    assert "75" in verify_text(text, cites, TWO).unsupported_numbers


def test_the_plural_of_10_k_is_not_a_number() -> None:
    assert numbers("The 10-Ks and the 10-K show the same.") == []
