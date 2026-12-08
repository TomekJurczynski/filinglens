"""FastAPI application: health, readiness, companies, ask, report and compare."""

import asyncio
import tempfile
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool

from filinglens import __version__
from filinglens.api.deps import Deps
from filinglens.api.errors import (
    REQUEST_ID_HEADER,
    TRACE_ID_HEADER,
    ApiError,
    install_error_handlers,
)
from filinglens.api.ingest import install_ingest_routes
from filinglens.api.security import install_security
from filinglens.baseline.areas import select_areas
from filinglens.baseline.compare import build_comparison
from filinglens.baseline.report import build_report
from filinglens.config import Settings, get_settings
from filinglens.core.api_schemas import (
    AskRequest,
    AskResponse,
    CompanyInfo,
    CompareRequest,
    CompareResponse,
    ReportRequest,
    ReportResponse,
    RunMeta,
)
from filinglens.core.qa import answer_question
from filinglens.core.schemas import Chunk
from filinglens.ingestion.manifest import Manifest
from filinglens.ingestion.pipeline import company_for, ticker_for
from filinglens.logging import bind_request_id, clear_request_id, configure_logging, get_logger
from filinglens.observability.langfuse import LangfuseSink
from filinglens.observability.tracing import Trace

log = get_logger("api")


def create_app(deps: Deps) -> FastAPI:
    settings = deps.settings
    startup_problems: list[str] = []

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        startup_problems.clear()
        try:
            await run_in_threadpool(deps.warm_up)
        except Exception as error:  # the server still starts: /ready says what is wrong
            startup_problems.append(f"The models failed to load: {error}")
            log.error("warm_up_failed", error=str(error))
        yield

    app = FastAPI(title="FilingLens", version=__version__, lifespan=lifespan)
    install_error_handlers(app)
    install_ingest_routes(app, deps)
    install_security(app, settings)  # before the request id middleware, which then wraps it

    @app.middleware("http")
    async def request_id_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get(REQUEST_ID_HEADER) or uuid.uuid4().hex[:12]
        request.state.request_id = request_id
        bind_request_id(request_id)
        try:
            response = await call_next(request)
        finally:
            clear_request_id()
        response.headers[REQUEST_ID_HEADER] = request_id
        return response

    def start_trace(name: str, request: Request, **tags: object) -> Trace:
        if deps.sink is None:
            return Trace.disabled()
        tags = {"model": settings.llm_model, **tags}
        return Trace(request.state.request_id, name, tags=tags, debug=settings.trace_debug)

    def finish_trace(
        trace: Trace, response: Response | None, meta: RunMeta | None, error: BaseException | None
    ) -> RunMeta | None:
        """Close and export the trace; add the trace id header and the Langfuse link if enabled."""
        if not trace.enabled:
            return meta
        if error is None:
            trace.finish(cost_usd=meta.cost_usd if meta else None)
        else:
            trace.finish(status="error", error=f"{type(error).__name__}: {str(error)[:200]}")
        trace.export(deps.sink)
        if response is not None:
            response.headers[TRACE_ID_HEADER] = trace.trace_id
        if meta is not None and settings.langfuse_enabled:
            meta = meta.model_copy(
                update={"trace_url": LangfuseSink.trace_url(settings.langfuse_host, trace.trace_id)}
            )
        return meta

    def ready_manifest() -> Manifest:
        manifest = deps.manifest()
        if manifest is None:
            raise ApiError("not_ready", 503, "No index yet. Run `filinglens ingest`.")
        problem = manifest.mismatch(
            settings.embed_model,
            settings.embed_model_revision,
            settings.chunk_size,
            settings.chunk_overlap,
            settings.index_schema_version,
        )
        if problem:
            raise ApiError("not_ready", 503, problem)
        return manifest

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    def readiness_problems(manifest: Manifest) -> list[str]:
        """Everything besides the manifest that would make requests fail."""
        problems = list(startup_problems)
        if not settings.llm_model:
            problems.append("LLM_MODEL is not set.")
        try:
            with tempfile.TemporaryFile(dir=settings.data_dir):
                pass
        except OSError as error:
            problems.append(f"DATA_DIR is not writable: {error.strerror}.")
        if not manifest.companies:
            problems.append("The index has no documents. Run `filinglens ingest`.")
        store = deps.store(manifest)
        empty = [c for c in sorted(manifest.companies) if store.count({"company": c}) == 0]
        if empty:
            problems.append(f"The index has no chunks for {', '.join(empty)}. Run `make reindex`.")
        return problems

    @app.get("/ready")
    def ready() -> dict[str, object]:
        manifest = ready_manifest()
        problems = readiness_problems(manifest)
        if problems:
            raise ApiError("not_ready", 503, " ".join(problems))
        return {
            "status": "ready",
            "embed_model": manifest.embed_model,
            "index_schema": manifest.index_schema_version,
            "companies": len(manifest.companies),
        }

    @app.get("/companies")
    def companies() -> list[CompanyInfo]:
        manifest = ready_manifest()
        store = deps.store(manifest)
        return [
            CompanyInfo(
                ticker=ticker_for(name),
                name=name,
                documents=entry.doc_ids,
                chunks=store.count({"company": name}),
                index_version=entry.index_version,
            )
            for name, entry in sorted(manifest.companies.items())
        ]

    @app.get("/chunks/{chunk_id}")
    def chunk(chunk_id: str) -> Chunk:
        """The full chunk behind a citation (text and metadata)."""
        found = deps.store(ready_manifest()).get(chunk_id)
        if found is None:
            raise ApiError("chunk_not_found", 404, f"No chunk '{chunk_id}' in the index.")
        return found

    def company_for_ticker(manifest: Manifest, ticker: str) -> str:
        # The company comes from the ticker, as at ingestion; a PDF's doc_id is its file name
        # and says nothing about the ticker.
        name = company_for(ticker)
        if name in manifest.companies:
            return name
        raise ApiError(
            "company_not_found",
            404,
            f"No documents for '{ticker}'. Ingest a filing first or use /ingest/edgar.",
        )

    @app.post("/ask")
    async def ask(body: AskRequest, request: Request, response: Response) -> AskResponse:
        if body.use_agent:
            raise ApiError("validation_error", 422, "use_agent: the agent is not available yet")
        manifest = ready_manifest()
        company = company_for_ticker(manifest, body.ticker)
        if not settings.llm_model:
            raise ApiError("config_error", 500, "LLM_MODEL is not set. Add it to .env.")
        retriever = deps.retriever(manifest)
        llm = deps.llm
        trace = start_trace(
            "ask", request, company=company, mode=body.mode, question_chars=len(body.question)
        )
        try:
            answer, meta = await asyncio.wait_for(
                run_in_threadpool(
                    answer_question,
                    body.question,
                    company=company,
                    retriever=retriever,
                    llm=llm,
                    mode=body.mode,
                    min_relevance=settings.min_relevance_score,
                    k=settings.top_k_final,
                    request_id=request.state.request_id,
                    facts=deps.facts_for(manifest, company),
                    trace=trace,
                ),
                timeout=settings.request_timeout_s,
            )
        except TimeoutError:
            finish_trace(trace, None, None, TimeoutError("timeout"))
            raise ApiError("timeout", 504, "The request took too long.") from None
        except Exception as error:
            finish_trace(trace, None, None, error)
            raise
        meta = finish_trace(trace, response, meta, None) or meta
        response.headers["X-Cost-USD"] = f"{meta.cost_usd:.6f}"
        log.info(
            "ask",
            company=company,
            mode=body.mode,
            cost_usd=meta.cost_usd,
            latency_ms=meta.latency_ms,
        )
        return AskResponse(answer=answer, meta=meta)

    @app.post("/report")
    async def report(body: ReportRequest, request: Request, response: Response) -> ReportResponse:
        if body.use_agent:
            raise ApiError("validation_error", 422, "use_agent: the agent is not available yet")
        try:
            areas = select_areas(body.areas)
        except ValueError as error:
            raise ApiError("validation_error", 422, str(error)) from None
        manifest = ready_manifest()
        company = company_for_ticker(manifest, body.ticker)
        if not settings.llm_model:
            raise ApiError("config_error", 500, "LLM_MODEL is not set. Add it to .env.")
        trace = start_trace("report", request, company=company, areas=len(areas))
        try:
            built, meta = await asyncio.wait_for(
                run_in_threadpool(
                    build_report,
                    company,
                    areas=areas,
                    retriever=deps.retriever(manifest),
                    llm=deps.llm,
                    mode=settings.retrieval_mode,
                    k=settings.top_k_final,
                    min_relevance=settings.min_relevance_score,
                    facts=deps.facts_for(manifest, company),
                    max_cost_usd=settings.max_cost_usd,
                    request_id=request.state.request_id,
                    trace=trace,
                ),
                timeout=settings.request_timeout_s,
            )
        except TimeoutError:
            finish_trace(trace, None, None, TimeoutError("timeout"))
            raise ApiError("timeout", 504, "The request took too long.") from None
        except Exception as error:
            finish_trace(trace, None, None, error)
            raise
        meta = finish_trace(trace, response, meta, None) or meta
        response.headers["X-Cost-USD"] = f"{meta.cost_usd:.6f}"
        log.info("report", company=company, cost_usd=meta.cost_usd, dropped=built.dropped_findings)
        return ReportResponse(report=built, meta=meta)

    @app.post("/compare")
    async def compare(
        body: CompareRequest, request: Request, response: Response
    ) -> CompareResponse:
        """Two companies on one aspect: per-company retrieval, one synthesis, the same guard."""
        manifest = ready_manifest()
        if len({t.lower() for t in body.tickers}) != len(body.tickers):
            raise ApiError("validation_error", 422, "tickers: the two tickers must differ")
        companies = [company_for_ticker(manifest, t) for t in body.tickers]
        if not settings.llm_model:
            raise ApiError("config_error", 500, "LLM_MODEL is not set. Add it to .env.")
        # Read in this thread: the facts store is a SQLite connection bound to the thread that
        # created it, and build_comparison runs in a worker thread.
        facts = {company: deps.facts_for(manifest, company) for company in companies}
        trace = start_trace("compare", request, companies=",".join(companies))
        try:
            result = await asyncio.wait_for(
                run_in_threadpool(
                    build_comparison,
                    companies,
                    body.aspect,
                    retriever=deps.retriever(manifest),
                    llm=deps.llm,
                    mode=settings.retrieval_mode,
                    k=settings.top_k_final,
                    min_relevance=settings.min_relevance_score,
                    facts_of=lambda company: facts[company],
                    request_id=request.state.request_id,
                    trace=trace,
                ),
                timeout=settings.request_timeout_s,
            )
        except TimeoutError:
            finish_trace(trace, None, None, TimeoutError("timeout"))
            raise ApiError("timeout", 504, "The request took too long.") from None
        except Exception as error:
            finish_trace(trace, None, None, error)
            raise
        meta = finish_trace(trace, response, result.meta, None) or result.meta
        result = result.model_copy(update={"meta": meta})
        response.headers["X-Cost-USD"] = f"{meta.cost_usd:.6f}"
        log.info(
            "compare",
            companies=companies,
            cost_usd=meta.cost_usd,
            dropped=result.dropped_findings,
        )
        return result

    return app


def build_app() -> FastAPI:
    """Factory used by `make api` (uvicorn --factory)."""
    settings: Settings = get_settings()
    configure_logging(settings.log_level, json_output=settings.app_env != "local")
    return create_app(Deps(settings))
