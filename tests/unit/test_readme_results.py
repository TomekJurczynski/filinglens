"""The results table of the README is generated from evals/results/ and traceable to the history."""

import importlib.util
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text(encoding="utf-8")
HISTORY = (ROOT / "docs" / "eval-history.md").read_text(encoding="utf-8")


def _load():  # type: ignore[no-untyped-def]
    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_file_location(
        "readme_results", ROOT / "scripts" / "readme_results.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


results = _load()


def table_in_readme() -> str:
    start, end = README.index(results.START), README.index(results.END) + len(results.END)
    return README[start:end]


def test_the_readme_table_is_what_the_result_files_say() -> None:
    assert table_in_readme() == results.results_table(), (
        "run: uv run python scripts/readme_results.py --write"
    )


def test_the_headline_numbers_of_the_table_are_in_the_eval_history() -> None:
    rows = {line.split("|")[1].strip(): line for line in table_in_readme().splitlines()[3:-1]}
    dev_metrics = [
        "Hit@5",
        "MRR",
        "Answer correctness",
        "Faithfulness (fraction of supported claims)",
    ]
    for name in dev_metrics:
        cells = [c.strip() for c in rows[name].split("|")]
        dev_value = cells[2]
        assert dev_value in HISTORY, f"{name}: dev {dev_value} is not in docs/eval-history.md"
        test_value = cells[3].split(" ")[0]
        assert test_value in HISTORY, f"{name}: test {test_value} is not in docs/eval-history.md"
    faithful = [c.strip() for c in rows["Answers with no unsupported claim"].split("|")]
    assert faithful[2] in HISTORY


def test_the_readme_does_not_claim_more_than_the_results() -> None:
    lowered = README.lower()
    assert "production-ready" not in lowered and "production ready" not in lowered
    assert "not met" in lowered or "no / no" in lowered  # the missed targets are visible


def test_images_and_links_of_the_readme_exist() -> None:
    for target in re.findall(r"\]\((docs/[^)#]+|evals/[^)#]+)\)", README):
        assert (ROOT / target).exists(), target


def heldout_in_readme() -> str:
    start, end = README.index(results.H_START), README.index(results.H_END) + len(results.H_END)
    return README[start:end]


def test_the_heldout_table_is_what_the_summary_says() -> None:
    assert heldout_in_readme() == results.heldout_table(), (
        "run: uv run python scripts/readme_results.py --write"
    )


def test_the_heldout_numbers_are_in_the_eval_history() -> None:
    data = results.summary()
    for system in ("default", "candidate"):
        s = data[system]
        assert f"{s['correctness'][0]:.3f}" in HISTORY
        assert f"{s['faithful_answers'][0] * 100:.1f}%" in HISTORY
        assert f"{s['generator_usd_per_question']:.5f}" in HISTORY
    p = data["paired"]
    assert f"{p['wins']} / {p['losses']} / {p['ties']}" in HISTORY
    assert data["gate_passed"] is True


def test_the_heldout_summary_holds_numbers_only() -> None:
    def walk(node: object) -> None:
        if isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
        elif isinstance(node, str):
            assert len(node) < 40, "a long text in the summary: it must hold aggregates only"

    walk(results.summary())
