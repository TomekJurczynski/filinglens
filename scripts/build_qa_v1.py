"""Build evals/datasets/qa_v1.jsonl from qa_draft.jsonl and qa_batch2.jsonl and mark the test split.

The test split is 20 records chosen at random with a fixed seed, stratified by category in
proportion to the planned category sizes (25/20/20/10/15/10 -> 5/4/4/2/3/2). qa_v1 is frozen after
this: later changes go to qa_v2. Usage: uv run python -I -X utf8 scripts/build_qa_v1.py
"""

import json
import random
from pathlib import Path

from filinglens.evals.dataset import TARGET_COUNTS, load_dataset

ROOT = Path(__file__).resolve().parents[1]
DATASETS = ROOT / "evals" / "datasets"
SEED = 20261206
TEST_SIZE = 20


def main() -> None:
    records = load_dataset(DATASETS / "qa_draft.jsonl") + load_dataset(DATASETS / "qa_batch2.jsonl")
    ids = [r.id for r in records]
    assert len(set(ids)) == len(ids) == 100, f"expected 100 unique ids, got {len(ids)}"
    rng = random.Random(SEED)
    test_ids: set[str] = set()
    for category, target in TARGET_COUNTS.items():
        members = sorted(r.id for r in records if r.category == category)
        test_ids.update(rng.sample(members, round(target * TEST_SIZE / 100)))
    assert len(test_ids) == TEST_SIZE
    lines = []
    for record in sorted(records, key=lambda r: int(r.id[1:])):
        data = record.model_dump(mode="json")
        data["split"] = "test" if record.id in test_ids else "dev"
        lines.append(json.dumps(data, ensure_ascii=False))
    (DATASETS / "qa_v1.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"qa_v1.jsonl: {len(lines)} records, test split: {sorted(test_ids)}")


if __name__ == "__main__":
    main()
