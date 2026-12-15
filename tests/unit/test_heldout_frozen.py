"""The held-out set must not change after it was frozen (docs/eval-history.md, 2026-12-15).

The test compares the SHA-256 of the committed bytes with the recorded one. It never shows the
content of the file: on a mismatch only the two hashes are printed.
"""

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HELDOUT = ROOT / "evals" / "datasets" / "heldout_v2.jsonl"
FROZEN_SHA256 = "7d568e11e01f2855456b3230387cb7425a958f2e34414dee9ccd83e37835e082"


def test_the_held_out_set_is_unchanged() -> None:
    digest = hashlib.sha256(HELDOUT.read_bytes()).hexdigest()
    assert digest == FROZEN_SHA256, "heldout_v2.jsonl changed after it was frozen"
