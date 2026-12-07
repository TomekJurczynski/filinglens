"""The CI retrieval smoke (scripts/retrieval_smoke.py) runs and reaches its baseline."""

import json
import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_the_smoke_set_reaches_the_committed_baseline() -> None:
    smoke = runpy.run_path(str(ROOT / "scripts" / "retrieval_smoke.py"))
    baseline = json.loads((ROOT / "tests/fixtures/smoke/baseline.json").read_text("utf-8"))
    assert smoke["run"]() >= baseline["hit_at_5"] - smoke["TOLERANCE"]
