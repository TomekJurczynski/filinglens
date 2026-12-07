"""Gold-evidence coverage of the generator's context as a function of the evidence budget.

For every dev question the rung 1 way (one retrieval group per company named in the question, any
fiscal year, hybrid_rerank), with k = 6 (the current budget), 10 and 15 chunks PER COMPANY. The
retriever reranks a pool of max(RERANK_CANDIDATES, k) = 15 candidates, so the k = 6 and k = 10
results are prefixes of the k = 15 ranking and one retrieval per company gives all three.

Coverage = the share of the question's gold quotes that occur in the text of the chunks given to
the generator (the same test as scripts/failure_analysis.py). Also: the characters of those
chunks (about 4 per token) and what they cost as generator input at the price table of
config.py. No LLM, no judge, no network (local models only).

Usage: uv run python -I -X utf8 scripts/budget_coverage.py OUT.json
"""

import json
import os
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

from filinglens.api.deps import Deps
from filinglens.config import MODEL_PRICES_USD_PER_MTOK, load_settings
from filinglens.core.scoping import scope_function
from filinglens.evals.dataset import load_dataset
from filinglens.evals.gold import normalize

ROOT = Path(__file__).resolve().parents[1]
BUDGETS = (6, 10, 15)
CHARS_PER_TOKEN = 4


def covered(quote: str, texts: list[str]) -> bool:
    wanted = normalize(quote)
    return any(wanted in normalize(t) for t in texts)


def main() -> None:
    settings = load_settings()
    deps = Deps(settings)
    manifest = deps.manifest()
    assert manifest is not None, "no index"
    retriever = deps.retriever(manifest)
    indexed = sorted(manifest.companies)
    scope = scope_function(
        indexed,
        {c: [y for y, _ in deps.periods_of(manifest, c)] for c in indexed},
        per_document=False,
    )
    rows: list[dict[str, Any]] = []
    for record in load_dataset(ROOT / "evals" / "datasets" / "qa_v1.jsonl"):
        if record.split != "dev":
            continue
        companies = list(dict.fromkeys(c for c, _ in scope(record.question)))
        ranked = {
            c: retriever.retrieve(
                record.question, company=c, k=max(BUDGETS), mode="hybrid_rerank"
            ).chunks
            for c in companies
        }
        row: dict[str, Any] = {
            "id": record.id,
            "category": record.category,
            "answerable": record.answerable,
            "companies": len(companies),
            "gold": [(e.doc_id, e.quote) for e in record.gold_evidence],
            "budgets": {},
        }
        for k in BUDGETS:
            chunks = [h.chunk for c in companies for h in ranked[c][:k]]
            texts = [c.text for c in chunks]
            per_doc: dict[str, list[bool]] = defaultdict(list)
            for e in record.gold_evidence:
                same_doc = [c.text for c in chunks if c.doc_id == e.doc_id]
                per_doc[e.doc_id].append(covered(e.quote, same_doc))
            row["budgets"][k] = {
                "chunks": len(chunks),
                "chars": sum(len(t) for t in texts),
                "found": [covered(q, texts) for _, q in row["gold"]],
                "per_doc": {d: sum(v) / len(v) for d, v in per_doc.items()},
            }
        rows.append(row)
    Path(sys.argv[1]).write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")

    price_in = MODEL_PRICES_USD_PER_MTOK[settings.llm_model][0] if settings.llm_model else 0.0
    groups = {
        "all answerable": lambda r: r["answerable"] and r["gold"],
        "multi_hop + comparison": lambda r: (
            r["answerable"] and r["gold"] and r["category"] in ("multi_hop", "comparison")
        ),
        "others": lambda r: (
            r["answerable"] and r["gold"] and r["category"] not in ("multi_hop", "comparison")
        ),
    }
    print("| group | n | k per company | mean coverage | all gold found | no gold found |")
    print("|---|---|---|---|---|---|")
    for name, pick in groups.items():
        sel = [r for r in rows if pick(r)]
        for k in BUDGETS:
            cov = [sum(r["budgets"][k]["found"]) / len(r["gold"]) for r in sel]
            full = sum(1 for r in sel if all(r["budgets"][k]["found"]))
            none = sum(1 for r in sel if not any(r["budgets"][k]["found"]))
            print(f"| {name} | {len(sel)} | {k} | {statistics.mean(cov):.3f} | {full} | {none} |")
    print()
    print("Per document (each gold document of each answerable question; mean share of its gold")
    print("quotes found in the chunks of that document; questions whose every gold document has")
    print("at least one quote found):")
    print("| group | k | (question, document) pairs | mean coverage | questions, every doc hit |")
    print("|---|---|---|---|---|")
    for name, pick in groups.items():
        sel = [r for r in rows if pick(r)]
        for k in BUDGETS:
            pairs = [v for r in sel for v in r["budgets"][k]["per_doc"].values()]
            every = sum(1 for r in sel if all(v > 0 for v in r["budgets"][k]["per_doc"].values()))
            print(f"| {name} | {k} | {len(pairs)} | {statistics.mean(pairs):.3f} | {every} |")
    print()
    print("Context size per question (all dev questions, mean) and generator input cost:")
    print("| k per company | chunks | characters | tokens (est.) | input USD per question |")
    print("|---|---|---|---|---|")
    base = None
    for k in BUDGETS:
        chunks = statistics.mean(r["budgets"][k]["chunks"] for r in rows)
        chars = statistics.mean(r["budgets"][k]["chars"] for r in rows)
        tokens = chars / CHARS_PER_TOKEN
        cost = tokens * price_in / 1_000_000
        base = cost if base is None else base
        print(f"| {k} | {chunks:.1f} | {chars:,.0f} | {tokens:,.0f} | {cost:.5f} |")


if __name__ == "__main__":
    main()
