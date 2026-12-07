"""The eight fixed analysis areas of the baseline report (docs/03, chapter 7).

The baseline (no agent) uses the FIRST query of every area, so a report costs one search per area.
`risks` are the areas 2-7 and `growth_opportunities` the areas 1, 2 and 8; an area can feed both.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Area:
    id: str
    title: str
    queries: tuple[str, ...]
    needs_facts: bool
    risk: bool
    growth: bool


AREAS: tuple[Area, ...] = (
    Area(
        "business_model",
        "Business model and segments",
        ("principal products and services", "reportable segments revenue"),
        True,
        False,
        True,
    ),
    Area(
        "financial_performance",
        "Financial performance",
        ("revenue growth drivers", "gross margin change"),
        True,
        True,
        True,
    ),
    Area(
        "liquidity_debt",
        "Liquidity and debt",
        ("liquidity and capital resources", "debt maturities", "credit facility"),
        True,
        True,
        False,
    ),
    Area(
        "regulatory_legal",
        "Regulation and legal proceedings",
        ("regulatory risk", "legal proceedings", "investigation"),
        False,
        True,
        False,
    ),
    Area(
        "competition_market",
        "Competition and market position",
        ("competition", "market share", "pricing pressure"),
        False,
        True,
        False,
    ),
    Area(
        "concentration",
        "Concentration and supply chain",
        (
            "single source suppliers",
            "customer concentration",
            "China",
            "supply chain disruption, business interruption",
        ),
        False,
        True,
        False,
    ),
    Area(
        "governance_controls",
        "Governance and internal control",
        ("material weakness", "internal control over financial reporting"),
        False,
        True,
        False,
    ),
    Area(
        "growth_opportunities",
        "Investments and growth plans",
        ("investments in", "new markets", "capital expenditures"),
        True,
        False,
        True,
    ),
)

AREA_IDS = tuple(a.id for a in AREAS)


def select_areas(ids: list[str] | None) -> list[Area]:
    """All areas, or the named ones in the standard order; an unknown id is an error."""
    if not ids:
        return list(AREAS)
    unknown = set(ids) - set(AREA_IDS)
    if unknown:
        raise ValueError(f"unknown area ids: {sorted(unknown)}; valid: {list(AREA_IDS)}")
    return [a for a in AREAS if a.id in ids]
