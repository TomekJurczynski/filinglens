"""Rules of the free hypotheses of stage 7 (pre-registered in docs/eval-history.md)."""

import importlib.util
import sys
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "model_experiment", ROOT / "scripts" / "model_experiment.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["model_experiment"] = module
    spec.loader.exec_module(module)
    return module


exp = _load()


class RecordingEmbedder:
    model_name = "fake"
    revision = "0"

    def __init__(self) -> None:
        self.seen: list[str] = []

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.seen += list(texts)
        return [[1.0] for _ in texts]


def test_the_query_instruction_is_put_in_front() -> None:
    inner = RecordingEmbedder()
    exp.InstructedEmbedder(inner).embed(["risk of tariffs?"])
    assert inner.seen == [
        "Represent this sentence for searching relevant passages: risk of tariffs?"
    ]


def test_the_threshold_stays_when_it_separates_the_groups() -> None:
    assert exp.relevance_threshold([0.5, 0.6], [0.63, 0.8]) == 0.63


def test_the_threshold_moves_to_the_middle_of_the_gap() -> None:
    assert exp.relevance_threshold([0.5, 0.66], [0.72, 0.8]) == 0.69


def test_overlapping_groups_give_no_threshold() -> None:
    assert exp.relevance_threshold([0.7], [0.65, 0.8]) is None


def test_a_step_changes_one_thing() -> None:
    today = exp.Setup()
    assert exp.change(today, "h8") == exp.Setup("small", True, "l6")
    assert exp.change(today, "h6") == exp.Setup("base", False, "l6")
    assert exp.change(exp.Setup("base"), "h6-large") == exp.Setup("large", False, "l6")
    assert exp.change(today, "h7") == exp.Setup("small", False, "l12")
