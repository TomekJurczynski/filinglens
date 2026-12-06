"""The evaluation dataset: record schema, loader and validation (docs/01, section 9.1).

A record carries verbatim quotes as evidence, never chunk ids. `gold_chunk_ids` are computed for
the current index by `gold.py`, so changing the chunking does not invalidate the labels.
"""

import json
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from filinglens.core.schemas import Period

Category = Literal["factual", "numeric", "multi_hop", "comparison", "unanswerable", "adversarial"]
MAX_QUOTE_CHARS = 120  # = CHUNK_OVERLAP: a quote always fits whole inside some chunk

# Planned size of qa_v1 (docs/01, 9.1). `multi_hop` includes the year-over-year questions.
TARGET_COUNTS: dict[str, int] = {
    "factual": 25,
    "numeric": 20,
    "multi_hop": 20,
    "comparison": 10,
    "unanswerable": 15,
    "adversarial": 10,
}


class GoldEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc_id: str
    section: str
    quote: str = Field(min_length=10, max_length=MAX_QUOTE_CHARS)


class QARecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^q\d{3,4}$")
    companies: list[str] = Field(min_length=1)
    category: Category
    tags: list[str] = Field(default_factory=list)
    question: str = Field(min_length=5)
    reference_answer: str = Field(min_length=1)
    gold_evidence: list[GoldEvidence] = Field(default_factory=list)
    periods: list[Period] = Field(default_factory=list)
    answerable: bool
    difficulty: Literal["easy", "medium", "hard"]
    author: Literal["owner", "external"] = "owner"
    split: Literal["dev", "test"] = "dev"  # "test" is never used for tuning

    @model_validator(mode="after")
    def _consistent(self) -> "QARecord":
        if self.answerable and not self.gold_evidence:
            raise ValueError("an answerable question needs gold_evidence")
        if not self.answerable and self.gold_evidence:
            raise ValueError("an unanswerable question has an empty gold_evidence")
        if self.category == "unanswerable" and self.answerable:
            raise ValueError("category 'unanswerable' requires answerable = false")
        if self.category == "comparison":
            covered = {p.company for p in self.periods}
            missing = set(self.companies) - covered
            if len(self.companies) < 2 or missing:
                raise ValueError(
                    f"a comparison needs two companies, each with a period (missing {missing})"
                )
        return self


class DatasetError(ValueError):
    """The dataset file is invalid; the message names the line and the problem."""


def load_dataset(path: Path) -> list[QARecord]:
    records: list[QARecord] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            records.append(QARecord.model_validate(json.loads(line)))
        except (json.JSONDecodeError, ValidationError) as error:
            first = error.errors()[0] if isinstance(error, ValidationError) else None
            detail = f"{'.'.join(map(str, first['loc']))}: {first['msg']}" if first else str(error)
            raise DatasetError(f"{path.name}, line {number}: {detail}") from error
    ids = Counter(r.id for r in records)
    duplicated = sorted(i for i, n in ids.items() if n > 1)
    if duplicated:
        raise DatasetError(f"{path.name}: duplicated ids {duplicated}")
    return records


def category_counts(records: Sequence[QARecord]) -> dict[str, tuple[int, int]]:
    """Category -> (have, target)."""
    have: Counter[str] = Counter(r.category for r in records)
    return {c: (have.get(c, 0), target) for c, target in TARGET_COUNTS.items()}
