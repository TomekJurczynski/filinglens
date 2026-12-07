"""Command line interface: `filinglens ingest <folder>`."""

from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer

from filinglens.config import ConfigError, Settings, load_settings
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
    )
    write_manifest(path, manifest)
    for r in results:
        typer.echo(f"{r.doc_id}: {r.chunks} chunks")
    typer.echo(f"{len(results)} documents, {store.count()} chunks in {manifest.collection}")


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
    limit: Annotated[int, typer.Option(help="Only the first N questions (0 = all)")] = 0,
    judge: Annotated[bool, typer.Option(help="Judge the answers (needs JUDGE_MODEL)")] = True,
    max_cost: Annotated[float, typer.Option(help="Hard cost cap in USD for the whole run")] = 1.0,
    tag: Annotated[str, typer.Option(help="Label of the run")] = "",
    out: Annotated[Path, typer.Option(help="Folder for the result files")] = Path("evals/results"),
    final: Annotated[bool, typer.Option(help="Allow the test split (final report only)")] = False,
) -> None:
    """Answer the questions with the real pipeline and judge the answers. COSTS MONEY."""
    import json

    from filinglens.api.deps import Deps
    from filinglens.core.llm import LiteLLMClient
    from filinglens.evals.answers import (
        answers_document,
        answers_markdown,
        run_answers,
    )
    from filinglens.evals.dataset import load_dataset
    from filinglens.evals.runner import git_state

    if split in ("test", "all") and not final:
        typer.echo("The test split is not used for tuning. Pass --final.", err=True)
        raise typer.Exit(code=2)
    settings = _settings()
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
    wanted = {i.strip() for i in ids.split(",") if i.strip()}
    records = [
        r
        for r in load_dataset(dataset)
        if (split == "all" or r.split == split) and (not wanted or r.id in wanted)
    ]
    records = records[:limit] if limit else records
    # no fallback model: a run is never mixed across generators
    generator = LiteLLMClient.from_settings(settings, max_cost_usd=max_cost)
    generator.fallback_model = ""
    judge_llm = (
        LiteLLMClient.judge_from_settings(settings, max_cost_usd=max_cost) if judge else None
    )
    typer.echo(f"{len(records)} questions, generator {generator.model}, cap ${max_cost:.2f}")

    def show(result: "AnswerResult") -> None:
        spent = generator.total_cost_usd + (judge_llm.total_cost_usd if judge_llm else 0.0)
        typer.echo(f"{result.question_id} {result.outcome or result.error[:40]} ${spent:.3f}")
        if spent >= max_cost:  # both clients share one budget
            generator.max_cost_usd = 0.0

    results = run_answers(
        records,
        deps.retriever(manifest),
        generator,
        judge_llm,
        mode=settings.retrieval_mode,
        k=settings.top_k_final,
        min_relevance=settings.min_relevance_score,
        on_result=show,
    )
    document = answers_document(
        results,
        dataset=dataset,
        split=split,
        config={
            "generator": generator.model,
            "judge": judge_llm.model if judge_llm else "",
            "mode": settings.retrieval_mode,
            "k": settings.top_k_final,
            "min_relevance": settings.min_relevance_score,
            "chunk_size": settings.chunk_size,
            "max_cost_usd": max_cost,
            "finished": len(results),
            "requested": len(records),
        },
        tag=tag,
    )
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d")
    name = f"{stamp}_{git_state()['commit']}_answers{'_' + tag if tag else ''}"
    (out / f"{name}.json").write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
    (out / f"{name}.md").write_text(answers_markdown(document), encoding="utf-8")
    typer.echo(answers_markdown(document))


if __name__ == "__main__":
    app()
