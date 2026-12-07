"""Why does an answer score below 1? A classification from SAVED results only (no LLM, no judge).

For every answer of a result file whose judge correctness is below 1 the cause is the first rule
that applies:

    e_unanswerable   the question has no answer in the filings (unanswerable, or an adversarial
                     question whose premise is wrong): a score below 1 is the model answering or
                     the judge's reading, not a retrieval or synthesis failure
    a_retrieval      at least one gold evidence quote is in none of the chunks retrieved for the
                     question (reported as "all" when none of them is, else "some")
    c_guard          the gold evidence was retrieved, but the citation guard replaced the answer
                     with the standard refusal (a guard cause), or the answer was kept with at
                     least one dropped citation
    d_refusal        the gold evidence was retrieved and the answer is a refusal that the model or
                     the relevance gate produced
    b_synthesis      the gold evidence was retrieved, nothing was refused or dropped, and the
                     answer is still wrong or incomplete
    e_no_gold        the question has no gold evidence entry (cannot say)

Usage: uv run python -I -X utf8 scripts/failure_analysis.py RESULT.json [OUT.json]
"""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from filinglens.evals.answers import refusal_cause, result_from_dict
from filinglens.evals.dataset import load_dataset
from filinglens.evals.gold import normalize

ROOT = Path(__file__).resolve().parents[1]
GROUPS = {"multi_hop": "multi_hop", "comparison": "comparison"}
CAUSES = ["a_retrieval", "b_synthesis", "c_guard", "d_refusal", "e_other"]


def gold_found(record: Any, rows: list[dict[str, Any]]) -> tuple[int, int]:
    """(gold evidence entries found in the retrieved chunks, entries)."""
    found = 0
    for evidence in record.gold_evidence:
        quote = normalize(evidence.quote)
        if any(
            row["label"].startswith(evidence.doc_id) and quote in normalize(row["text"])
            for row in rows
        ):
            found += 1
    return found, len(record.gold_evidence)


def classify(row: dict[str, Any], record: Any) -> tuple[str, str]:
    result = result_from_dict(row)
    if not record.answerable:
        return "e_other", "unanswerable"
    found, total = gold_found(record, row["evidence"])
    if total == 0:
        return "e_other", "no_gold"
    if found < total:
        return "a_retrieval", "all" if found == 0 else "some"
    cause = refusal_cause(result)
    if cause and cause.startswith("guard"):
        return "c_guard", f"replaced:{cause}"
    if result.refused:
        return "d_refusal", cause or "refused"
    if row["drop_reasons"]:
        return "c_guard", "citation_dropped"
    return "b_synthesis", ""


def main() -> None:
    document = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    records = {r.id: r for r in load_dataset(ROOT / "evals" / "datasets" / "qa_v1.jsonl")}
    table: dict[str, Counter[str]] = defaultdict(Counter)
    examples: dict[str, list[str]] = defaultdict(list)
    detail: Counter[str] = Counter()
    rows_out = []
    for row in document["questions"]:
        if row["error"] or row["correctness"] is None or row["correctness"] >= 1:
            continue
        record = records[row["question_id"]]
        cause, sub = classify(row, record)
        group = GROUPS.get(row["category"], "others")
        table[group][cause] += 1
        detail[f"{cause}:{sub}"] += 1
        examples[cause].append(row["question_id"])
        rows_out.append(
            {"id": row["question_id"], "category": row["category"], "cause": cause, "sub": sub}
        )
    print("| group | " + " | ".join(CAUSES) + " | total |")
    print("|---|" + "---|" * (len(CAUSES) + 1))
    for group in ("multi_hop", "comparison", "others"):
        counts = table[group]
        cells = " | ".join(str(counts[c]) for c in CAUSES)
        print(f"| {group} | {cells} | {sum(counts.values())} |")
    totals = Counter(c for t in table.values() for c in t.elements())
    print("| all | " + " | ".join(str(totals[c]) for c in CAUSES) + f" | {sum(totals.values())} |")
    print()
    for cause in CAUSES:
        print(f"{cause}: examples {', '.join(examples[cause][:3]) or '-'}")
    print()
    print(", ".join(f"{k} {v}" for k, v in sorted(detail.items())))
    print()
    print("Gold coverage (answerable questions, share of gold quotes in the retrieved chunks):")
    for label, wanted in (("correctness 1", True), ("correctness < 1", False)):
        shares = []
        for row in document["questions"]:
            record = records[row["question_id"]]
            if row["error"] or row["correctness"] is None or not record.answerable:
                continue
            if (row["correctness"] >= 1) is wanted and record.gold_evidence:
                found, total = gold_found(record, row["evidence"])
                shares.append((found / total, found == total, found == 0))
        n = len(shares) or 1
        print(
            f"  {label}: n={len(shares)}, mean coverage {sum(x[0] for x in shares) / n:.2f}, "
            f"all gold found {sum(x[1] for x in shares)}, no gold found {sum(x[2] for x in shares)}"
        )
    if len(sys.argv) > 2:
        Path(sys.argv[2]).write_text(json.dumps(rows_out, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
