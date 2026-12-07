"""Financial facts from SEC's XBRL `companyfacts`, in a small SQLite store (docs/03, 7.1).

Numbers are read exactly, never by similarity and never computed by a model. Three rules decide
which value answers "revenue of the fiscal year that ended on DATE":

1. Only facts of a 10-K with `fp == "FY"` are stored.
2. `fy` and `fp` describe the REPORT, not the period of the number (the three years of an income
   statement all carry the report's `fy`), so the period is found by its dates: a flow (revenue,
   income, capex) must END on the period end and last 350-380 days; a balance (cash, debt) must
   be reported "at" the period end, without a start date.
3. When the same period was reported several times (a comparative year in later reports) the
   fact with the newest `filed` date wins.

A company that uses another tag for the same thing is handled by candidate lists: the first tag
with a value for the period is used, and the result says which one. A metric that is not
reported gives `ok=False` with the reason, never a zero.

The only arithmetic is `percent_change`, done here in code and marked `derived=True` together with
its inputs.
"""

import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal

FLOW_DAYS = (350, 380)  # a fiscal year; 52/53-week years differ by a few days


@dataclass(frozen=True)
class Metric:
    name: str
    kind: Literal["flow", "balance"]
    tags: tuple[str, ...]  # us-gaap candidates, best first
    description: str


# docs/03, 7.1. `total_revenues` is an addition: Walmart reports net sales under the first tag
# (706,413 million) and total revenues, with membership and other income, under `Revenues`
# (713,163 million); both are numbers an analyst may mean by "revenue".
METRICS: dict[str, Metric] = {
    m.name: m
    for m in (
        Metric(
            "revenue",
            "flow",
            (
                "RevenueFromContractWithCustomerExcludingAssessedTax",
                "Revenues",
                "SalesRevenueNet",
            ),
            "Revenue",
        ),
        Metric("total_revenues", "flow", ("Revenues",), "Total revenues"),
        Metric("operating_income", "flow", ("OperatingIncomeLoss",), "Operating income"),
        Metric("net_income", "flow", ("NetIncomeLoss",), "Net income"),
        Metric(
            "cash",
            "balance",
            ("CashAndCashEquivalentsAtCarryingValue",),
            "Cash and cash equivalents",
        ),
        Metric(
            "long_term_debt",
            "balance",
            ("LongTermDebtNoncurrent", "LongTermDebt"),
            "Long-term debt excluding the current portion",
        ),
        Metric(
            "long_term_debt_current",
            "balance",
            ("LongTermDebtCurrent",),
            "Current portion of long-term debt",
        ),
        Metric(
            "capex",
            "flow",
            ("PaymentsToAcquirePropertyPlantAndEquipment",),
            "Capital expenditures (property, plant and equipment)",
        ),
    )
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS facts (
    cik INTEGER NOT NULL, tag TEXT NOT NULL, unit TEXT NOT NULL,
    start TEXT, end TEXT NOT NULL, val REAL NOT NULL,
    accn TEXT NOT NULL, fy INTEGER, fp TEXT, form TEXT NOT NULL, filed TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS facts_lookup ON facts (cik, tag, end);
"""


@dataclass(frozen=True)
class Fact:
    metric: str
    tag: str  # the XBRL tag that was used
    value: float  # in the unit of the filing: US dollars
    unit: str
    start: date | None
    end: date
    filed: date
    accession: str
    derived: bool = False


@dataclass(frozen=True)
class MetricResult:
    ok: bool
    metric: str
    fact: Fact | None = None
    reason: str = ""  # why a metric is missing


@dataclass(frozen=True)
class Derived:
    """A value computed by code from facts; `derived` is always True."""

    metric: str
    value: float | None
    formula: str
    inputs: tuple[Fact, Fact]
    ok: bool = True
    reason: str = ""
    derived: bool = True

    @property
    def display(self) -> str:
        return "n/a" if self.value is None else f"{self.value:+.1f}%"


class FactsStore:
    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path))
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        self._db.close()

    def load_company_facts(self, cik: int, data: Mapping[str, Any]) -> int:
        """Replace the stored facts of a company with the 10-K annual facts of `data`.

        Returns the number of rows stored. Loading the same data twice gives the same rows.
        """
        rows = list(_annual_rows(cik, data))
        with self._db:  # one transaction: a reader never sees a company half loaded
            self._db.execute("DELETE FROM facts WHERE cik = ?", (cik,))
            self._db.executemany("INSERT INTO facts VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
        return len(rows)

    def count(self, cik: int | None = None) -> int:
        if cik is None:
            return int(self._db.execute("SELECT COUNT(*) FROM facts").fetchone()[0])
        return int(
            self._db.execute("SELECT COUNT(*) FROM facts WHERE cik = ?", (cik,)).fetchone()[0]
        )

    def get_metric(self, cik: int, metric: str, period_end: date) -> MetricResult:
        """The value of `metric` for the fiscal period that ends on `period_end`."""
        spec = METRICS[metric]
        for tag in spec.tags:
            best = self._pick(cik, metric, tag, spec.kind, period_end)
            if best is not None:
                return MetricResult(True, metric, best)
        tried = ", ".join(spec.tags)
        return MetricResult(
            False,
            metric,
            reason=f"No 10-K fact for {metric} (tags tried: {tried}) for the period ending "
            f"{period_end.isoformat()}",
        )

    def _pick(self, cik: int, metric: str, tag: str, kind: str, period_end: date) -> Fact | None:
        rows = self._db.execute(
            "SELECT unit, start, end, val, accn, filed FROM facts "
            "WHERE cik = ? AND tag = ? AND end = ? AND unit = 'USD' ORDER BY filed DESC, accn DESC",
            (cik, tag, period_end.isoformat()),
        ).fetchall()
        for unit, start, end, val, accn, filed in rows:
            if kind == "flow":
                if start is None:
                    continue
                days = (date.fromisoformat(end) - date.fromisoformat(start)).days
                if not FLOW_DAYS[0] <= days <= FLOW_DAYS[1]:
                    continue  # a quarter or a cumulative period, not the fiscal year
            elif start is not None:
                continue  # a balance is a point in time
            return Fact(
                tag=tag,
                metric=metric,
                value=float(val),
                unit=unit,
                start=date.fromisoformat(start) if start else None,
                end=date.fromisoformat(end),
                filed=date.fromisoformat(filed),
                accession=accn,
            )
        return None


def _annual_rows(cik: int, data: Mapping[str, Any]) -> Iterable[tuple[Any, ...]]:
    for tag, body in data.get("facts", {}).get("us-gaap", {}).items():
        for unit, entries in body.get("units", {}).items():
            for e in entries:
                if e.get("form") != "10-K" or e.get("fp") != "FY":
                    continue
                yield (
                    cik,
                    tag,
                    unit,
                    e.get("start"),
                    e["end"],
                    e["val"],
                    e["accn"],
                    e.get("fy"),
                    e.get("fp"),
                    e["form"],
                    e["filed"],
                )


def percent_change(old: Fact, new: Fact) -> Derived:
    """Change from `old` to `new` in percent, computed in code and marked as derived.

    Only two facts of the same XBRL tag can be compared. A zero or negative starting value has
    no meaningful percentage, so the result is `ok=False` instead of a misleading number.
    """
    formula = "(new - old) / old * 100"
    inputs = (old, new)
    if old.tag != new.tag:
        return Derived(old.metric, None, formula, inputs, False, "the two facts use different tags")
    if old.value <= 0:
        return Derived(
            old.metric, None, formula, inputs, False, "the starting value is not positive"
        )
    return Derived(old.metric, (new.value - old.value) / old.value * 100, formula, inputs)
