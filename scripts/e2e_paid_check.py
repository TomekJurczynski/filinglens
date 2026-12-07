"""Paid end-to-end check on a few dev questions: real index, real LLM, citation guard, cost.

Usage: uv run python -I -X utf8 scripts/e2e_paid_check.py q016 q024 q011

Keys are read by Settings from .env and never printed. The generator and the judge ping have
separate hard cost caps (together 0.50 USD), computed from response tokens and the price table in
config.py. Questions of the test split are refused.
"""

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

from filinglens.api.deps import Deps
from filinglens.config import load_settings
from filinglens.core.interfaces import Message
from filinglens.core.llm import LiteLLMClient
from filinglens.core.qa import answer_question

ROOT = Path(__file__).resolve().parents[1]
GENERATOR_CAP_USD = 0.40
JUDGE_CAP_USD = 0.10


def main(ids: list[str]) -> None:
    settings = load_settings()
    records = {
        r["id"]: r
        for r in map(
            json.loads, (ROOT / "evals/datasets/qa_v1.jsonl").read_text("utf-8").splitlines()
        )
    }
    deps = Deps(settings)
    manifest = deps.manifest()
    assert manifest is not None, "no index"
    retriever = deps.retriever(manifest)
    generator = LiteLLMClient.from_settings(settings, max_cost_usd=GENERATOR_CAP_USD)
    print(f"generator: {generator.model} (fallback: {generator.fallback_model or 'none'})")
    for rid in ids:
        record = records[rid]
        if record["split"] != "dev":
            raise SystemExit(f"{rid} is in the test split")
        answer, meta = answer_question(
            record["question"],
            company=record["companies"][0],
            retriever=retriever,
            llm=generator,
            mode=settings.retrieval_mode,
            min_relevance=settings.min_relevance_score,
        )
        print("=" * 78)
        print(f"{rid} [{record['category']}] {record['question']}")
        print(f"REFERENCE: {record['reference_answer']}")
        print(f"ANSWER: {answer.answer}")
        print(f"insufficient_evidence={answer.insufficient_evidence}")
        for c in answer.citations:
            print(f"  CITE [{c.source_label}] {c.quote!r}")
        print(
            f"GUARD: dropped_citations={meta.dropped_citations}, kept={len(answer.citations)}, "
            f"latency={meta.latency_ms} ms, cost=${meta.cost_usd:.5f}"
        )
    print("=" * 78)
    print(f"generator total: ${generator.total_cost_usd:.5f} (cap ${GENERATOR_CAP_USD})")

    # one tiny judge call: proves the no-temperature path and the cost computation
    judge = LiteLLMClient.judge_from_settings(settings, max_cost_usd=JUDGE_CAP_USD)
    reply = judge.complete([Message(role="user", content="Reply with the single word: ready")])
    print(
        f"judge {judge.model}: {reply.text.strip()[:40]!r}, tokens in/out "
        f"{reply.prompt_tokens}/{reply.completion_tokens}, cost ${reply.cost_usd:.5f}"
    )
    print(f"TOTAL ${generator.total_cost_usd + judge.total_cost_usd:.5f} (cap 0.50)")


if __name__ == "__main__":
    main(sys.argv[1:])
