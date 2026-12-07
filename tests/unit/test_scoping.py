import pytest

from filinglens.core.scoping import companies_in, question_scopes, years_in

INDEXED = ["apple", "costco", "walmart"]
YEARS = {"apple": [2025, 2026], "costco": [2025, 2026], "walmart": [2025, 2026]}


def scopes(question: str, *, per_document: bool) -> list[tuple[str, int | None]]:
    return question_scopes(question, INDEXED, lambda c: YEARS[c], per_document=per_document)


def test_companies_are_found_by_name_or_ticker_and_default_to_all() -> None:
    assert companies_in("What risks does Walmart report?", INDEXED) == ["walmart"]
    assert companies_in("Compare AAPL and COST capex", INDEXED) == ["apple", "costco"]
    assert companies_in("What is the capital of France?", INDEXED) == INDEXED


@pytest.mark.parametrize(
    "question, expected",
    [
        ("What was revenue in fiscal 2025?", [2025]),
        ("Revenue for FY2026 and FY2025?", [2025, 2026]),
        ("What is the main risk?", [2026]),  # no year: the latest
        ("How did revenue change over the last two fiscal years?", [2025, 2026]),
        ("Revenue in 2019?", [2026]),  # a year that is not indexed is ignored
    ],
)
def test_years_come_from_the_question_the_latest_or_all_when_it_speaks_of_change(
    question: str, expected: list[int]
) -> None:
    assert years_in(question, [2025, 2026]) == expected


def test_company_scope_has_one_group_per_company_without_a_year() -> None:
    assert scopes("Compare Apple and Walmart tariffs", per_document=False) == [
        ("apple", None),
        ("walmart", None),
    ]


def test_document_scope_has_one_group_per_company_and_year() -> None:
    result = scopes("How did Apple and Walmart revenue change year over year?", per_document=True)
    assert result == [("apple", 2025), ("apple", 2026), ("walmart", 2025), ("walmart", 2026)]


def test_document_scope_without_indexed_years_falls_back_to_the_company() -> None:
    assert question_scopes("Apple risks", ["apple"], lambda c: [], per_document=True) == [
        ("apple", None)
    ]
