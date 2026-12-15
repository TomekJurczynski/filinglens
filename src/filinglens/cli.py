"""Command line interface: `filinglens ingest <folder>`."""

from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

import typer

from filinglens.config import ConfigError, Settings, load_settings
from filinglens.core.interfaces import VectorStore
from filinglens.ingestion.embeddings import SentenceTransformerEmbedder
from filinglens.ingestion.manifest import (
    Manifest,
    manifest_path,
    new_manifest,
    read_manifest,
    write_manifest,
)
from filinglens.ingestion.pipeline import ingest_folder
from filinglens.retrieval.vector_store import ChromaVectorStore

if TYPE_CHECKING:
    from filinglens.evals.answers import AnswerResult

app = typer.Typer(help="FilingLens command line tools.", no_args_is_help=True)


def _settings() -> Settings:
    try:
        return load_settings()
    except ConfigError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(code=2) from None


def _manifest_for(settings: Settings) -> tuple[Manifest, Path]:
    path = manifest_path(settings.data_dir)
    existing = read_manifest(path)
    if existing is None:
        return (
            new_manifest(
                settings.embed_model,
                settings.embed_model_revision,
                settings.chunk_size,
                settings.chunk_overlap,
                settings.index_schema_version,
            ),
            path,
        )
    problem = existing.mismatch(
        settings.embed_model,
        settings.embed_model_revision,
        settings.chunk_size,
        settings.chunk_overlap,
        settings.index_schema_version,
    )
    if problem:
        typer.echo(problem, err=True)
        raise typer.Exit(code=3)
    return existing, path


@app.callback()
def main() -> None:
    """FilingLens command line tools."""


@app.command()
def ingest(
    folder: Annotated[
        Path, typer.Argument(help="Folder with filings named like aapl_10-K_2025.html")
    ] = Path("data/raw"),
    table_headers: Annotated[
        bool, typer.Option(help="EXPERIMENT: repeat table header rows in split tables")
    ] = False,
    context_prefix: Annotated[
        bool, typer.Option(help="EXPERIMENT: embed 'company | document | section' before the text")
    ] = False,
) -> None:
    """Index the filings of a folder into the vector store."""
    settings = _settings()
    manifest, path = _manifest_for(settings)
    store = ChromaVectorStore(settings.chroma_dir, manifest.collection)
    embedder = SentenceTransformerEmbedder(
        settings.embed_model, settings.embed_model_revision, settings.embed_batch_size
    )
    results = ingest_folder(
        folder,
        store=store,
        embedder=embedder,
        manifest=manifest,
        batch_size=settings.embed_batch_size,
        table_headers=table_headers,
        context_prefix=context_prefix,
    )
    write_manifest(path, manifest)
    for r in results:
        typer.echo(f"{r.doc_id}: {r.chunks} chunks")
    typer.echo(f"{len(results)} documents, {store.count()} chunks in {manifest.collection}")


@app.command()
def reindex(
    folder: Annotated[Path, typer.Argument(help="Folder with the filings")] = Path("data/raw"),
    dataset: Annotated[Path, typer.Option(help="Questions of the quick check (dev split)")] = Path(
        "evals/datasets/qa_v1.jsonl"
    ),
    min_hit: Annotated[float, typer.Option(help="Lowest accepted Hit@5 of the quick check")] = 0.5,
    check: Annotated[bool, typer.Option(help="Run the quick check on 10 questions")] = True,
    allow_missing: Annotated[
        bool, typer.Option(help="Drop indexed documents that have no file in the folder")
    ] = False,
    keep_old: Annotated[bool, typer.Option(help="Do not remove the old collection")] = False,
) -> None:
    """Rebuild the index beside the working one, check it, then switch (no LLM, no cost).

    Restart the API afterwards if the embedding settings changed."""
    from filinglens.api.deps import Deps
    from filinglens.evals.dataset import load_dataset
    from filinglens.evals.runner import quick_hit_rate
    from filinglens.ingestion.reindex import ReindexError
    from filinglens.ingestion.reindex import reindex as run_reindex

    settings = _settings()
    deps = Deps(settings)

    def quick_check(store: VectorStore, manifest: Manifest) -> float | None:
        indexed = {d for entry in manifest.companies.values() for d in entry.doc_ids}
        hit = quick_hit_rate(
            load_dataset(dataset),
            deps.retriever(manifest),
            store,
            indexed,
            mode=settings.retrieval_mode,
        )
        if hit is None:
            typer.echo("Quick check skipped: no question of the dataset fits these documents.")
        return hit

    if check and not dataset.exists():
        typer.echo(f"Quick check skipped: {dataset} does not exist.")
        check = False
    try:
        result = run_reindex(
            settings,
            folder,
            embedder=deps.embedder,
            check=quick_check if check else None,
            min_hit=min_hit,
            allow_missing=allow_missing,
            keep_old=keep_old,
        )
    except ReindexError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(code=3) from None
    hit = "not run" if result.hit_at_5 is None else f"{result.hit_at_5:.2f}"
    typer.echo(
        f"{result.documents} documents, {result.chunks} chunks in {result.collection} "
        f"(quick check Hit@5: {hit}). Old collection removed: {result.dropped or 'none'}."
    )


DATASET_DEFAULT = Path("evals/datasets/qa_draft.jsonl")


@app.command("check-dataset")
def check_dataset(
    dataset: Annotated[Path, typer.Argument(help="Dataset JSONL file")] = DATASET_DEFAULT,
    raw: Annotated[Path, typer.Option(help="Folder with the filings")] = Path("data/raw"),
) -> None:
    """Validate a dataset: schema, categories, and every quote against the parser output."""
    from collections import Counter

    from filinglens.evals.dataset import DatasetError, category_counts, load_dataset
    from filinglens.evals.gold import multi_section, section_mismatches, unresolved
    from filinglens.ingestion.chunker import chunk_filing
    from filinglens.ingestion.html_parser import parse_10k_html

    settings = _settings()
    try:
        records = load_dataset(dataset)
    except DatasetError as error:
        typer.echo(f"INVALID: {error}", err=True)
        raise typer.Exit(code=1) from None
    docs = sorted({e.doc_id for r in records for e in r.gold_evidence})
    chunks_by_doc = {}
    for doc_id in docs:
        file = raw / f"{doc_id}.html"
        if not file.exists():
            typer.echo(f"INVALID: {file} is missing", err=True)
            raise typer.Exit(code=1)
        chunks_by_doc[doc_id] = chunk_filing(
            parse_10k_html(file.read_text(encoding="utf-8")),
            company=doc_id.split("_")[0],
            doc_id=doc_id,
            size=settings.chunk_size,
            overlap=settings.chunk_overlap,
        )
    problems = unresolved(records, chunks_by_doc) + section_mismatches(records, chunks_by_doc)
    typer.echo(
        f"{dataset.name}: {len(records)} records, "
        f"{sum(len(r.gold_evidence) for r in records)} evidence quotes"
    )
    for category, (have, target) in category_counts(records).items():
        typer.echo(f"  {category:13s} {have:3d} / {target}")
    typer.echo(f"  authors: {dict(Counter(r.author for r in records))}")
    for record_id, sections in multi_section(records, chunks_by_doc).items():
        typer.echo(f"  note: {record_id} quotes occur in several Items ({', '.join(sections)})")
    for problem in problems:
        typer.echo(f"PROBLEM: {problem}", err=True)
    if problems:
        raise typer.Exit(code=1)
    typer.echo("OK: every quote is in the filing, in its declared section and in a chunk.")


@app.command()
def label(
    question: Annotated[str, typer.Argument(help="The question to find evidence for")],
    company: Annotated[list[str], typer.Option(help="Company name, e.g. apple (repeatable)")],
    save: Annotated[Path | None, typer.Option(help="Dataset file to update")] = None,
    record_id: Annotated[str | None, typer.Option("--id", help="Record id to update")] = None,
    k: Annotated[int, typer.Option(help="Number of candidates")] = 10,
) -> None:
    """Find candidate chunks for a question and pick verbatim quotes as gold evidence."""
    import json

    from filinglens.api.deps import Deps
    from filinglens.evals.labeling import candidates, label_session, save_evidence

    settings = _settings()
    deps = Deps(settings)
    manifest = deps.manifest()
    if manifest is None:
        typer.echo("No index yet. Run `filinglens ingest data/raw`.", err=True)
        raise typer.Exit(code=2)
    pool = candidates(deps.retriever(manifest), question, company, k)
    all_chunks = [c for name in company for c in deps.store(manifest).chunks_of({"company": name})]
    chosen = label_session(
        pool, all_chunks, ask=lambda p: typer.prompt(p, default=""), say=typer.echo
    )
    typer.echo(json.dumps([e.model_dump() for e in chosen], ensure_ascii=False, indent=1))
    if save is not None and record_id is not None and chosen:
        save_evidence(save, record_id, chosen)
        typer.echo(f"Saved {len(chosen)} quotes to {record_id} in {save}")


@app.command("eval-retrieval")
def eval_retrieval(
    dataset: Annotated[Path, typer.Option(help="Dataset JSONL file")] = Path(
        "evals/datasets/qa_v1.jsonl"
    ),
    mode: Annotated[str, typer.Option(help="vector, hybrid, hybrid_rerank or all")] = "all",
    split: Annotated[str, typer.Option(help="dev (default), test or all")] = "dev",
    depth: Annotated[int, typer.Option(help="Ranking depth per document")] = 15,
    tag: Annotated[str, typer.Option(help="Label of the run, e.g. size600")] = "",
    out: Annotated[Path, typer.Option(help="Folder for the result files")] = Path("evals/results"),
    final: Annotated[bool, typer.Option(help="Allow the test split (final report only)")] = False,
) -> None:
    """Retrieval metrics (Hit@k, MRR, Recall@k, Precision@k) on the dataset; no LLM, no network."""
    import json

    from filinglens.api.deps import Deps
    from filinglens.evals.dataset import load_dataset
    from filinglens.evals.runner import (
        git_state,
        markdown_table,
        result_document,
        run_config,
        run_retrieval,
    )

    if split in ("test", "all") and not final:
        typer.echo(
            "The test split is not used for tuning. Pass --final for the final report.", err=True
        )
        raise typer.Exit(code=2)
    modes = ["vector", "hybrid", "hybrid_rerank"] if mode == "all" else [mode]
    settings = _settings()
    deps = Deps(settings)
    manifest = deps.manifest()
    if manifest is None:
        typer.echo("No index yet. Run `filinglens ingest data/raw`.", err=True)
        raise typer.Exit(code=2)
    records = [r for r in load_dataset(dataset) if split == "all" or r.split == split]
    retriever, store = deps.retriever(manifest), deps.store(manifest)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d")
    for selected in modes:
        results = run_retrieval(records, retriever, store, mode=selected, depth=depth)  # type: ignore[arg-type]
        document = result_document(
            results,
            dataset=dataset,
            split=split,
            config=run_config(settings, selected, depth),
            tag=tag,
        )
        name = f"{stamp}_{git_state()['commit']}_retrieval_{selected}{'_' + tag if tag else ''}"
        (out / f"{name}.json").write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
        (out / f"{name}.md").write_text(markdown_table(document), encoding="utf-8")
        typer.echo(markdown_table(document))


@app.command("eval-answers")
def eval_answers(
    dataset: Annotated[Path, typer.Option(help="Dataset JSONL file")] = Path(
        "evals/datasets/qa_v1.jsonl"
    ),
    split: Annotated[str, typer.Option(help="dev (default), test or all")] = "dev",
    ids: Annotated[str, typer.Option(help="Comma-separated question ids (default: all)")] = "",
    categories: Annotated[
        str, typer.Option(help="Comma-separated categories, e.g. multi_hop,comparison")
    ] = "",
    two_step: Annotated[
        bool, typer.Option(help="Two-step agent: decompose, retrieve per sub-question, answer")
    ] = False,
    limit: Annotated[int, typer.Option(help="Only the first N questions (0 = all)")] = 0,
    judge: Annotated[bool, typer.Option(help="Judge the answers (needs JUDGE_MODEL)")] = True,
    facts: Annotated[
        bool, typer.Option(help="Pass XBRL facts to the model (prompt qa_v2)")
    ] = False,
    max_cost: Annotated[float, typer.Option(help="Hard cost cap of the generator in USD")] = 1.0,
    judge_budget: Annotated[
        float, typer.Option(help="Hard cost cap of the judge in USD (cache hits are free)")
    ] = 1.5,
    tag: Annotated[str, typer.Option(help="Label of the run")] = "",
    out: Annotated[Path, typer.Option(help="Folder for the result files")] = Path("evals/results"),
    final: Annotated[bool, typer.Option(help="Allow the test split (final report only)")] = False,
    prompt: Annotated[
        str, typer.Option(help="Answer prompt, e.g. qa_v3 (default: qa_v1, or qa_v2 with --facts)")
    ] = "",
    run_id: Annotated[
        str, typer.Option(help="Name of the run and of its journal (default: date_commit_tag)")
    ] = "",
    resume_from: Annotated[
        Path | None,
        typer.Option(help="Journal (.jsonl) or result (.json) of an earlier part of this run"),
    ] = None,
    scoping: Annotated[
        str,
        typer.Option(
            help="oracle: the periods of the dataset record (stage 3); company: one group per "
            "company named in the question; document: one group per company and fiscal year"
        ),
    ] = "oracle",
    k: Annotated[
        int | None,
        typer.Option(
            help="Evidence budget: chunks per retrieval group (company or document). "
            "Default: TOP_K_FINAL (8)"
        ),
    ] = None,
) -> None:
    """Answer the questions with the real pipeline and judge the answers. COSTS MONEY.

    Every finished question is appended to evals/results/journals/<run-id>.jsonl at once. After a
    crash or a rate limit, pass --resume-from with that journal (or with a result file): the
    questions that finished without an error are kept and only the rest are run."""
    import json

    from filinglens.api.deps import Deps
    from filinglens.core.judge_cache import CachedJudge
    from filinglens.core.llm import LiteLLMClient
    from filinglens.evals.answers import (
        answers_document,
        answers_markdown,
        append_result,
        load_previous,
        run_answers,
    )
    from filinglens.evals.dataset import load_dataset
    from filinglens.evals.runner import git_state

    if split in ("test", "all") and not final:
        typer.echo("The test split is not used for tuning. Pass --final.", err=True)
        raise typer.Exit(code=2)
    settings = _settings()
    budget = k if k is not None else settings.top_k_final
    if budget < 1:
        typer.echo("--k must be at least 1.", err=True)
        raise typer.Exit(code=2)
    if not settings.llm_model or (judge and not settings.judge_model):
        typer.echo("LLM_MODEL (and JUDGE_MODEL for judging) must be set in .env.", err=True)
        raise typer.Exit(code=2)
    if judge and settings.judge_model.split("/")[0] == settings.llm_model.split("/")[0]:
        typer.echo("The judge must be a different model family than the generator.", err=True)
        raise typer.Exit(code=2)
    deps = Deps(settings)
    manifest = deps.manifest()
    if manifest is None:
        typer.echo("No index yet. Run `filinglens ingest data/raw`.", err=True)
        raise typer.Exit(code=2)
    if scoping not in ("oracle", "company", "document"):
        typer.echo("--scoping is oracle, company or document.", err=True)
        raise typer.Exit(code=2)
    scope_fn = None
    if scoping != "oracle":
        from filinglens.core.scoping import scope_function

        indexed = sorted(manifest.companies)
        scope_fn = scope_function(
            indexed,
            {c: [y for y, _ in deps.periods_of(manifest, c)] for c in indexed},
            per_document=scoping == "document",
        )
    wanted = {i.strip() for i in ids.split(",") if i.strip()}
    wanted_categories = {c.strip() for c in categories.split(",") if c.strip()}
    records = [
        r
        for r in load_dataset(dataset)
        if (split == "all" or r.split == split)
        and (not wanted or r.id in wanted)
        and (not wanted_categories or r.category in wanted_categories)
    ]
    records = records[:limit] if limit else records
    # no fallback model: a run is never mixed across generators
    generator = LiteLLMClient.from_settings(settings, max_cost_usd=max_cost)
    generator.fallback_model = ""
    judge_llm = (
        CachedJudge(LiteLLMClient.judge_from_settings(settings, max_cost_usd=judge_budget))
        if judge
        else None
    )
    started_at = git_state()  # recorded in the result: the run may outlast later commits
    stamp = datetime.now().strftime("%Y-%m-%d")
    run_id = run_id or f"{stamp}_{started_at['commit']}_{tag or 'run'}"
    journal = out / "journals" / f"{run_id}.jsonl"
    wanted_ids = {r.id for r in records}
    previous = (
        [r for r in load_previous(resume_from) if not r.error and r.question_id in wanted_ids]
        if resume_from
        else []
    )
    if journal.exists() and journal != resume_from:
        typer.echo(f"Journal {journal} exists. Use --resume-from or another --run-id.", err=True)
        raise typer.Exit(code=2)
    if resume_from and journal != resume_from:  # the new journal is complete in itself
        for old in previous:
            append_result(journal, run_id, old)
    done = {r.question_id for r in previous}
    typer.echo(
        f"{len(records)} questions ({len(done)} already done), generator {generator.model}, "
        f"cap ${max_cost:.2f}, judge cap ${judge_budget:.2f}, journal {journal}"
    )

    def show(result: "AnswerResult") -> None:
        append_result(journal, run_id, result)
        spent = generator.total_cost_usd + (judge_llm.total_cost_usd if judge_llm else 0.0)
        typer.echo(f"{result.question_id} {result.outcome or result.error[:40]} ${spent:.3f}")

    stopped: list[str] = []
    planner = None
    if two_step:
        from filinglens.agent.two_step import TwoStepPlanner

        if scope_fn is None:
            typer.echo("--two-step needs --scoping company or document (fallback path).", err=True)
            raise typer.Exit(code=2)
        indexed_companies = sorted(manifest.companies)
        planner = TwoStepPlanner(
            generator,
            indexed_companies,
            {c: [y for y, _ in deps.periods_of(manifest, c)] for c in indexed_companies},
        )
    fresh = run_answers(
        records,
        deps.retriever(manifest),
        generator,
        judge_llm,
        mode=settings.retrieval_mode,
        k=budget,
        min_relevance=settings.min_relevance_score,
        on_result=show,
        facts_of=(lambda company: deps.facts_for(manifest, company)) if facts else None,
        skip=done,
        prompt_version=prompt or None,
        scope_fn=scope_fn,
        stopped=stopped,
        planner=planner,
    )
    by_id = {r.question_id: r for r in [*previous, *fresh]}
    results = [by_id[r.id] for r in records if r.id in by_id]  # dataset order
    document = answers_document(
        results,
        dataset=dataset,
        split=split,
        config={
            "generator": generator.model,
            "judge": judge_llm.model if judge_llm else "",
            "mode": settings.retrieval_mode,
            "k": budget,
            "rerank_blend": settings.rerank_blend,
            "min_relevance": settings.min_relevance_score,
            "facts": facts,
            "scoping": scoping,
            "two_step": two_step,
            "categories": sorted(wanted_categories),
            "prompt": prompt or ("qa_v2" if facts else "qa_v1"),
            "chunk_size": settings.chunk_size,
            "max_cost_usd": max_cost,
            "judge_budget_usd": judge_budget,
            "judge_cache_hits": judge_llm.hits if judge_llm else 0,
            "stopped": stopped,
            "finished": len(results),
            "requested": len(records),
        },
        tag=tag,
        git=started_at,
    )
    out.mkdir(parents=True, exist_ok=True)
    name = f"{stamp}_{started_at['commit']}_answers{'_' + tag if tag else ''}"
    (out / f"{name}.json").write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
    (out / f"{name}.md").write_text(answers_markdown(document), encoding="utf-8")
    typer.echo(answers_markdown(document))
    if stopped:
        typer.echo(
            f"STOPPED: {stopped[0]}. {len(results)} of {len(records)} questions are saved "
            f"(journal {journal}). Fix the cause and resume with --resume-from {journal} "
            f"--run-id {run_id}_b; judged answers come from the cache at no cost.",
            err=True,
        )


@app.command("agent-run")
def agent_run(
    report: Annotated[str, typer.Option(help="Ticker: write a due diligence report")] = "",
    ask: Annotated[str, typer.Option(help="A question for the agent")] = "",
    companies: Annotated[str, typer.Option(help="Companies of the question, comma-separated")] = "",
    subset: Annotated[int, typer.Option(help="Run N stratified dev questions (COSTS MONEY)")] = 0,
    max_cost: Annotated[float, typer.Option(help="Cost cap of one run in USD")] = 0.0,
    hard_plus: Annotated[
        int, typer.Option(help="With --subset: every multi_hop and comparison question plus N")
    ] = -1,
    ids: Annotated[str, typer.Option(help="Run exactly these dev question ids (COSTS MONEY)")] = "",
    judge: Annotated[bool, typer.Option(help="Judge the subset answers too (COSTS MONEY)")] = False,
    out: Annotated[Path, typer.Option(help="JSON file for the subset run")] = Path(
        "evals/agent/agent_inspection.json"
    ),
) -> None:
    """Run the agent: a report, one question, or a stratified subset of dev questions. COSTS MONEY.

    Every run is capped by --max-cost (default MAX_COST_USD) and by the step, time and
    no-progress limits of agent/stop.py. A subset run prints how each run stopped."""
    from filinglens.agent.graph import AgentDeps, run_agent
    from filinglens.agent.runner import (
        distribution,
        dump,
        hard_plus_simple,
        limits_from_settings,
        stratified_subset,
        summary_row,
    )
    from filinglens.api.deps import Deps
    from filinglens.core.llm import LiteLLMClient
    from filinglens.evals.dataset import load_dataset

    settings = _settings()
    deps = Deps(settings)
    manifest = deps.manifest()
    if manifest is None:
        typer.echo("No index yet. Run `filinglens ingest data/raw`.", err=True)
        raise typer.Exit(code=2)
    limits = limits_from_settings(settings)
    if max_cost:
        limits = replace(limits, max_cost_usd=max_cost)

    def agent_deps() -> AgentDeps:
        llm = LiteLLMClient.from_settings(settings, max_cost_usd=limits.max_cost_usd)
        llm.fallback_model = ""  # a run is never mixed across generators
        toolbox = deps.toolbox(manifest)
        from filinglens.agent.tools import build_tools

        return AgentDeps(
            llm,
            build_tools(toolbox),
            limits,
            facts_of=lambda company: deps.facts_for(manifest, company),
            years_of=lambda company: [y for y, _ in deps.periods_of(manifest, company)],
        )

    if report:
        from filinglens.ingestion.pipeline import company_for

        result = run_agent(agent_deps(), "report", [company_for(report)])
        typer.echo(result.result.model_dump_json(indent=1))
        typer.echo(
            f"stopped: {result.stop_reason} after {result.steps} steps, "
            f"${result.cost_usd:.4f}, coverage {result.coverage}"
        )
        typer.echo(f"best cosines {result.best_scores}, llm failures {result.llm_failures}")
        for note in result.guard_notes:
            typer.echo(f"guard: {note}")
    elif ask:
        names = [c.strip() for c in companies.split(",") if c.strip()] or sorted(manifest.companies)
        result = run_agent(agent_deps(), "question", names, ask)
        typer.echo(result.result.model_dump_json(indent=1))
        typer.echo(
            f"stopped: {result.stop_reason} after {result.steps} steps, ${result.cost_usd:.4f}"
        )
    elif subset or ids or hard_plus >= 0:
        records = [r for r in load_dataset(Path("evals/datasets/qa_v1.jsonl")) if r.split == "dev"]
        if ids:
            wanted = {i.strip() for i in ids.split(",") if i.strip()}
            picked = [r for r in records if r.id in wanted]
        elif hard_plus >= 0:
            picked = hard_plus_simple(records, hard_plus)
        else:
            picked = stratified_subset(records, subset)
        rows = []
        for record in picked:
            result = run_agent(
                agent_deps(), "question", sorted({c for c in record.companies}), record.question
            )
            rows.append(summary_row(record, result))
            typer.echo(
                f"{record.id} ({record.category}) {result.stop_reason} steps={result.steps} "
                f"${result.cost_usd:.4f}"
            )
        if judge:
            from filinglens.evals.calibration import rejudge

            judged, judge_cost = rejudge(rows, LiteLLMClient.judge_from_settings(settings))
            rows = [
                {**r, **{k: j[k] for k in ("correctness", "faithfulness", "interpretations")}}
                for r, j in zip(rows, judged, strict=True)
            ]
            typer.echo(f"judge cost ${judge_cost:.4f}")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(dump(rows), encoding="utf-8")
        typer.echo(distribution(rows))
    else:
        typer.echo("Give --report TICKER, --ask QUESTION or --subset N.", err=True)
        raise typer.Exit(code=2)


@app.command("load-facts")
def load_facts(
    tickers: Annotated[str, typer.Argument(help="Comma-separated tickers, e.g. AAPL,WMT,COST")],
) -> None:
    """Download XBRL company facts from SEC EDGAR into the facts database."""
    from filinglens.ingestion.edgar import EdgarClient, EdgarError
    from filinglens.ingestion.facts import FactsStore, load_facts_for
    from filinglens.ingestion.pipeline import company_for

    settings = _settings()
    client = EdgarClient.from_settings(settings)
    store = FactsStore(settings.facts_db)
    for ticker in (t.strip().upper() for t in tickers.split(",") if t.strip()):
        try:
            rows = load_facts_for(store, client, ticker, company_for(ticker))
        except EdgarError as error:
            typer.echo(f"{ticker}: {error}", err=True)
            raise typer.Exit(code=1) from None
        typer.echo(f"{ticker} ({company_for(ticker)}): {rows} annual facts stored")


@app.command("eval-compare")
def eval_compare(
    base: Annotated[str, typer.Option(help="Git ref of the baseline run, e.g. main")] = "main",
    kind: Annotated[str, typer.Option(help="answers or retrieval")] = "answers",
    tag: Annotated[str, typer.Option(help="Only runs with this tag")] = "",
    base_file: Annotated[Path | None, typer.Option(help="Use this result file as base")] = None,
    new_file: Annotated[Path | None, typer.Option(help="Use this result file as new")] = None,
    results: Annotated[Path, typer.Option(help="Folder of result files")] = Path("evals/results"),
) -> None:
    """Compare two runs: metric differences and the questions that got worse."""
    import subprocess

    from filinglens.evals.compare import (
        ComparisonError,
        compare,
        find_result,
        load_result,
        markdown,
    )

    def commit_of(ref: str) -> str:
        done = subprocess.run(
            ["git", "rev-parse", "--short", ref], capture_output=True, text=True, check=False
        )
        if done.returncode != 0:
            typer.echo(f"Unknown git ref '{ref}'.", err=True)
            raise typer.Exit(code=2)
        return done.stdout.strip()

    base_path = base_file or find_result(results, commit_of(base), kind, tag)
    new_path = new_file or find_result(results, commit_of("HEAD"), kind, tag)
    if base_path is None or new_path is None:
        missing = "baseline" if base_path is None else "new"
        typer.echo(f"No {kind} result found for the {missing} run in {results}.", err=True)
        raise typer.Exit(code=2)
    try:
        comparison = compare(load_result(base_path), load_result(new_path))
    except ComparisonError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(code=2) from None
    typer.echo(markdown(comparison))


CALIBRATION_DIR = Path("evals/calibration")


def calibration_file(kind: str, name: str = "") -> Path:
    """`sample.jsonl` / `ratings.jsonl`, or `sample_b.jsonl` for the rating set called `b`."""
    return CALIBRATION_DIR / (f"{kind}_{name}.jsonl" if name else f"{kind}.jsonl")


@app.command("judge-sample")
def judge_sample(
    answers: Annotated[Path, typer.Option(help="answers.json written by eval-answers")],
    n: Annotated[int, typer.Option(help="How many answers to rate by hand")] = 30,
    name: Annotated[str, typer.Option("--set", help="Name of the rating set (default: none)")] = "",
) -> None:
    """Pick the answers the owner rates by hand to calibrate the judges (dev split only)."""
    import json

    from filinglens.evals.calibration import pick_sample, read_jsonl, write_jsonl

    document = json.loads(answers.read_text(encoding="utf-8"))
    if document["dataset"]["split"] != "dev":
        typer.echo("Calibrate on the dev split only.", err=True)
        raise typer.Exit(code=2)
    taken = {
        q["question_id"] for p in CALIBRATION_DIR.glob("sample*.jsonl") for q in read_jsonl(p)
    }  # a new set never repeats an answer that was rated before
    sample = pick_sample(document["questions"], n=n, exclude=taken)
    write_jsonl(calibration_file("sample", name), sample)
    typer.echo(f"{len(sample)} answers saved. Next: filinglens judge-rate")


@app.command("judge-rate")
def judge_rate(
    name: Annotated[str, typer.Option("--set", help="Rating set to work on")] = "",
) -> None:
    """Rate the sampled answers: one key for correctness, one for faithfulness. Resumable."""
    import click

    from filinglens.evals.calibration import (
        needs_faithfulness,
        read_jsonl,
        to_scale,
        write_jsonl,
    )

    sample = read_jsonl(calibration_file("sample", name))
    path = calibration_file("ratings", name)
    ratings = read_jsonl(path)
    done = {r["question_id"] for r in ratings}
    todo = [q for q in sample if q["question_id"] not in done]
    typer.echo(
        f"{len(done)} rated, {len(todo)} to go. Keys: correctness 1 / 5 (half) / 0, q = quit."
    )
    for number, q in enumerate(todo, start=len(done) + 1):
        typer.echo("\n" + "=" * 70)
        typer.echo(f"[{number}/{len(sample)}] {q['question_id']} ({q['category']})")
        typer.echo(f"QUESTION:  {q['question']}")
        typer.echo(f"REFERENCE: {q['reference']}")
        typer.echo(f"ANSWER:    {q['answer']}")
        if q.get("evidence"):
            typer.echo("CITED CHUNKS (full text; the judge reads exactly these):")
            for row in (r for r in q["evidence"] if r["cited"]):
                typer.echo(f"  [{row['label']}]" + chr(10) + f"  {row['text']}" + chr(10))
            others = [r for r in q["evidence"] if not r["cited"]]
            if others:
                typer.echo("OTHER RETRIEVED CHUNKS (the judge reads them in full; start only):")
                for row in others:
                    typer.echo(f"  [{row['label']}] {row['text'][:160]}...")
        else:
            for cited in q["cited"]:
                typer.echo(f"  QUOTE {cited}")
        typer.echo("Is the answer correct compared with the reference? [1 yes / 5 half / 0 no / q]")
        key = click.getchar().lower()
        while key != "q" and to_scale(key) is None:
            key = click.getchar().lower()
        if key == "q":
            break
        faithful: bool | None = None
        if needs_faithfulness(q):
            typer.echo("Is EVERY claim of the answer backed by the quotes shown? [y / n / q]")
            answer_key = click.getchar().lower()
            while answer_key not in ("y", "n", "q"):
                answer_key = click.getchar().lower()
            if answer_key == "q":
                break
            faithful = answer_key == "y"
        ratings.append(
            {"question_id": q["question_id"], "correctness": to_scale(key), "faithful": faithful}
        )
        write_jsonl(path, ratings)  # after every rating: quitting never loses work
    typer.echo(f"\nSaved {len(ratings)} ratings to {path}")


def _rejudge_deps() -> tuple[Any, Any, Any, dict[str, Any]]:
    """Settings, the judge budget helper, the retriever and the dev records by id."""
    from filinglens.api.deps import Deps
    from filinglens.evals.dataset import load_dataset

    settings = _settings()
    if not settings.judge_model:
        typer.echo("JUDGE_MODEL must be set in .env.", err=True)
        raise typer.Exit(code=2)
    deps = Deps(settings)
    manifest = deps.manifest()
    if manifest is None:
        typer.echo("No index yet. Run `filinglens ingest data/raw`.", err=True)
        raise typer.Exit(code=2)
    records = {r.id: r for r in load_dataset(Path("evals/datasets/qa_v1.jsonl"))}
    return settings, deps, manifest, records


@app.command("judge-rejudge")
def judge_rejudge(
    sets: Annotated[str, typer.Option("--sets", help="Rating sets, comma-separated")] = ",b",
    max_cost: Annotated[float, typer.Option(help="Judge cost cap in USD")] = 1.5,
    judge_model: Annotated[str, typer.Option(help="Judge model (default: JUDGE_MODEL)")] = "",
) -> None:
    """Judge the rated answers again with the current judge prompts, per rating set, and compare
    with the ratings. Judge calls only; the evidence of every answer is retrieved again (local).

    A sanity check after a judge prompt change, not a calibration: the ratings were seen when the
    prompt was written."""
    from filinglens.core.judge_cache import CachedJudge
    from filinglens.core.llm import LiteLLMClient
    from filinglens.evals.calibration import (
        agreement,
        attach_evidence,
        read_jsonl,
        rejudge,
        write_jsonl,
    )

    settings, deps, manifest, records = _rejudge_deps()
    judge = CachedJudge(
        LiteLLMClient.judge_from_settings(settings, max_cost_usd=max_cost, model=judge_model)
    )
    retriever = deps.retriever(manifest)
    stopped: list[str] = []
    for name in sets.split(","):
        label = name or "first"
        sample = read_jsonl(calibration_file("sample", name))
        ratings = read_jsonl(calibration_file("ratings", name))
        rated = {r["question_id"] for r in ratings}
        with_evidence, stale = attach_evidence(
            sample,
            records,
            retriever,
            mode=settings.retrieval_mode,
            k=settings.top_k_final,
        )
        write_jsonl(calibration_file("sample", name), with_evidence)  # the rating tool shows it
        again, cost = rejudge(
            [q for q in with_evidence if q["question_id"] in rated], judge, stopped
        )
        write_jsonl(calibration_file("rejudged", name), again)
        if stopped:
            typer.echo(
                f"STOPPED: {stopped[0]}. {len(again)} of {len(rated)} answers saved; run again "
                f"after fixing the cause (judged ones come from the cache at no cost).",
                err=True,
            )
            break
        result = agreement(ratings, again)
        faithful = "n/a" if result.faithfulness is None else f"{result.faithfulness:.0%}"
        typer.echo(f"set {label}: rated {result.n}, judge cost ${cost:.3f}")
        if stale:
            typer.echo(f"  evidence not exactly as at the run (cited quote missing): {stale}")
        typer.echo(
            f"  correctness exact {result.correctness_exact:.0%}, within 0.5 "
            f"{result.correctness_within_half:.0%}; faithfulness (n={result.faithfulness_n}) "
            f"{faithful}; overall {result.overall:.0%}"
        )
        for line in result.disagreements:
            typer.echo(f"  differs: {line}")


@app.command("rejudge-run")
def rejudge_run(
    run: Annotated[Path, typer.Option(help="Result file of an answers run")],
    tag: Annotated[str, typer.Option(help="Tag of the new result file")],
    max_cost: Annotated[float, typer.Option(help="Judge cost cap in USD")] = 1.5,
    judge_model: Annotated[str, typer.Option(help="Judge model (default: JUDGE_MODEL)")] = "",
    out: Annotated[Path, typer.Option(help="Folder for the result files")] = Path("evals/results"),
) -> None:
    """Judge the answers of a finished run again with the current judge prompts. COSTS MONEY.

    No answer is generated again; the evidence is retrieved again with the local models (a cited
    quote that is no longer found is reported). Writes a new result file."""
    import json

    from filinglens.core.judge_cache import CachedJudge
    from filinglens.core.llm import LiteLLMClient
    from filinglens.evals.answers import answers_document, answers_markdown, result_from_dict
    from filinglens.evals.calibration import attach_evidence, rejudge
    from filinglens.evals.runner import git_state

    settings, deps, manifest, records = _rejudge_deps()
    document = json.loads(run.read_text(encoding="utf-8"))
    config = document["config"]
    judge = CachedJudge(
        LiteLLMClient.judge_from_settings(settings, max_cost_usd=max_cost, model=judge_model)
    )
    rows = [q for q in document["questions"] if not q["error"]]
    rows, stale = attach_evidence(
        rows,
        records,
        deps.retriever(manifest),
        mode=config.get("mode", settings.retrieval_mode),
        k=config.get("k", settings.top_k_final),
    )
    if stale:
        typer.echo(f"evidence not exactly as at the run (cited quote missing): {stale}")
    stopped: list[str] = []
    judged, cost = rejudge(rows, judge, stopped)
    if stopped:
        typer.echo(
            f"STOPPED: {stopped[0]}. {len(judged)} of {len(rows)} answers judged and cached; "
            f"no result file written. Run again after fixing the cause: cached ones cost nothing.",
            err=True,
        )
        raise typer.Exit(code=3)
    by_id = {r["question_id"]: r for r in judged}
    results = [result_from_dict(by_id.get(q["question_id"], q)) for q in document["questions"]]
    new = answers_document(
        results,
        dataset=Path("evals/datasets") / document["dataset"]["file"],
        split=document["dataset"]["split"],
        config={
            **{k: v for k, v in config.items() if not k.endswith("_prompt")},
            "judge": judge.model,
            "rejudged_from": run.name,
        },
        tag=tag,
        git=git_state(),
    )
    out.mkdir(parents=True, exist_ok=True)
    name = f"{datetime.now().strftime('%Y-%m-%d')}_{new['git']['commit']}_answers_{tag}"
    (out / f"{name}.json").write_text(json.dumps(new, indent=1) + chr(10), encoding="utf-8")
    (out / f"{name}.md").write_text(answers_markdown(new), encoding="utf-8")
    typer.echo(f"judge cost ${cost:.3f}, stale evidence in {len(stale)} answers")
    typer.echo(answers_markdown(new))


@app.command("judge-agreement")
def judge_agreement(
    name: Annotated[str, typer.Option("--set", help="Rating set to compare")] = "",
) -> None:
    """Compare the manual ratings with the judges (target: at least 85% agreement)."""
    from filinglens.evals.calibration import agreement, read_jsonl

    result = agreement(
        read_jsonl(calibration_file("ratings", name)), read_jsonl(calibration_file("sample", name))
    )
    faithful = "n/a" if result.faithfulness is None else f"{result.faithfulness:.0%}"
    typer.echo(f"rated: {result.n}")
    typer.echo(f"correctness exact:       {result.correctness_exact:.0%}")
    typer.echo(f"correctness within 0.5:  {result.correctness_within_half:.0%}")
    typer.echo(f"faithfulness (n={result.faithfulness_n}): {faithful}")
    typer.echo(f"overall (mean of exact correctness and faithfulness): {result.overall:.0%}")
    for line in result.disagreements:
        typer.echo(f"  differs: {line}")
    typer.echo("PASS (>= 85%)" if result.overall >= 0.85 else "BELOW 85%: improve the judge prompt")


if __name__ == "__main__":
    app()
