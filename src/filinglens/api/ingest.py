"""POST /ingest (upload of an HTML filing or a PDF) and GET /ingest/{job_id}.

The upload is validated first (type, size, name), stored under a name chosen by the server,
and indexed by a background job. Ingestions run one at a time: they write the manifest and
the vector store.
"""

import re
import shutil
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Annotated, Literal

from fastapi import BackgroundTasks, FastAPI, File, Form, Response, UploadFile
from pydantic import BaseModel, Field

from filinglens.agent.tools import IngestOutcome
from filinglens.api.deps import Deps
from filinglens.api.errors import ApiError
from filinglens.core.api_schemas import IngestJob
from filinglens.ingestion.manifest import (
    manifest_path,
    new_manifest,
    write_manifest,
)
from filinglens.ingestion.pipeline import (
    IngestResult,
    company_for,
    ingest_html_text,
    ingest_pdf_file,
    register_results,
)
from filinglens.logging import get_logger

log = get_logger("ingest")

HTML_TYPES = {"text/html"}
PDF_TYPES = {"application/pdf"}
HTML_SUFFIXES = {".html", ".htm"}
CHUNK_BYTES = 1024 * 1024
_TICKER = re.compile(r"^[A-Za-z]{1,6}$")
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")
MAX_NAME = 80

Form10 = Literal["10-K", "10-Q"]


def safe_filename(name: str | None, suffix: str) -> str:
    """A file name that is safe to store and to show: no directories, no odd characters.

    The client's name is only used as a label (the doc_id of a PDF). Files are stored under a
    name the server picks, so a name like `../../etc/passwd.pdf` cannot reach any path.
    """
    base = PureWindowsPath(PurePosixPath(name or "").name).name  # both separators
    stem = _UNSAFE.sub("_", Path(base).stem).strip("._-")[: MAX_NAME - len(suffix)]
    return f"{stem or 'upload'}{suffix}"


def _media_type(upload: UploadFile) -> str:
    return (upload.content_type or "").split(";")[0].strip().lower()


async def _read_limited(upload: UploadFile, limit_bytes: int) -> bytes:
    data = bytearray()
    while chunk := await upload.read(CHUNK_BYTES):
        data.extend(chunk)
        if len(data) > limit_bytes:
            raise ApiError(
                "file_too_large", 413, f"The file is larger than {limit_bytes // 2**20} MB."
            )
    return bytes(data)


class EdgarIngestRequest(BaseModel):
    ticker: str = Field(pattern=r"^[A-Za-z]{1,6}$", description="For example AAPL")
    form: Literal["10-K"] = "10-K"
    year: int | None = Field(default=None, ge=1990, le=2100, description="Fiscal year")


def install_ingest_routes(app: FastAPI, deps: Deps) -> None:
    settings = deps.settings

    def run_job(
        job_id: str,
        *,
        kind: Literal["html", "pdf"],
        payload: Path,
        doc_id: str,
        ticker: str,
        form: str,
        fiscal_year: int,
    ) -> None:
        deps.jobs.update(job_id, status="running")
        try:
            with deps.ingest_lock:
                result = _ingest(kind, payload, doc_id, ticker, form, fiscal_year)
            deps.jobs.update(job_id, status="done", doc_id=result.doc_id, chunks=result.chunks)
            log.info("ingest_done", job_id=job_id, doc_id=result.doc_id, chunks=result.chunks)
        except Exception as error:
            deps.jobs.update(job_id, status="failed", error=str(error) or type(error).__name__)
            log.warning("ingest_failed", job_id=job_id, error=str(error))
        finally:
            shutil.rmtree(payload.parent, ignore_errors=True)

    def _ingest(
        kind: str, payload: Path, doc_id: str, ticker: str, form: str, fiscal_year: int
    ) -> IngestResult:
        path = manifest_path(settings.data_dir)
        manifest = deps.manifest() or new_manifest(
            settings.embed_model,
            settings.embed_model_revision,
            settings.chunk_size,
            settings.chunk_overlap,
            settings.index_schema_version,
        )
        problem = manifest.mismatch(
            settings.embed_model,
            settings.embed_model_revision,
            settings.chunk_size,
            settings.chunk_overlap,
            settings.index_schema_version,
        )
        if problem:
            raise RuntimeError(problem)
        common = {
            "store": deps.store(manifest),
            "embedder": deps.embedder,
            "size": manifest.chunk_size,
            "overlap": manifest.chunk_overlap,
            "batch_size": settings.embed_batch_size,
        }
        if kind == "html":
            result = ingest_html_text(
                payload.read_text(encoding="utf-8"),
                doc_id=doc_id,
                ticker=ticker,
                form=form,
                expected_year=fiscal_year,
                **common,  # type: ignore[arg-type]
            )
        else:
            result = ingest_pdf_file(
                payload,
                doc_id=doc_id,
                ticker=ticker,
                fiscal_year=fiscal_year,
                max_pages=settings.max_pdf_pages,
                **common,  # type: ignore[arg-type]
            )
        register_results(manifest, [result])
        write_manifest(path, manifest)
        return result

    def ingest_edgar(ticker: str, form: str, year: int | None) -> IngestOutcome:
        """Download a 10-K from SEC EDGAR and index it (one at a time, like an upload).

        Used by the endpoint below and by the agent tool `fetch_from_sec_edgar`."""
        client = deps.edgar
        filings = client.list_filings(client.resolve_cik(ticker), form)
        if year is not None:
            filings = [f for f in filings if f.report_date and f.report_date.year == year]
        if not filings:
            wanted = f" for fiscal year {year}" if year else ""
            raise LookupError(f"SEC has no {form} of {ticker.upper()}{wanted}")
        filing = filings[0]
        fiscal_year = (filing.report_date or filing.filing_date).year
        doc_id = f"{ticker.lower()}_{form}_{fiscal_year}"
        known = deps.manifest()
        entry = known.companies.get(company_for(ticker)) if known else None
        if entry is not None and doc_id in entry.doc_ids:
            return IngestOutcome("already_indexed", doc_id, 0)
        html = client.get_filing_html(filing)
        folder = settings.data_dir / "uploads" / f"edgar-{doc_id}"
        folder.mkdir(parents=True, exist_ok=True)
        payload = folder / "filing.html"
        try:
            payload.write_text(html, encoding="utf-8")
            with deps.ingest_lock:
                result = _ingest("html", payload, doc_id, ticker, form, fiscal_year)
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        return IngestOutcome("indexed", result.doc_id, result.chunks)

    deps.edgar_ingester = ingest_edgar

    def run_edgar_job(job_id: str, request: EdgarIngestRequest) -> None:
        deps.jobs.update(job_id, status="running")
        try:
            outcome = ingest_edgar(request.ticker, request.form, request.year)
            deps.jobs.update(
                job_id, status="done", doc_id=outcome.doc_id, chunks=outcome.chunks or None
            )
        except Exception as error:
            deps.jobs.update(job_id, status="failed", error=str(error) or type(error).__name__)
            log.warning("edgar_ingest_failed", job_id=job_id, error=str(error))

    @app.post("/ingest/edgar", status_code=202)
    async def ingest_from_edgar(
        body: EdgarIngestRequest, background: BackgroundTasks
    ) -> dict[str, str]:
        job = deps.jobs.create()
        background.add_task(run_edgar_job, job.job_id, body)
        return {"job_id": job.job_id, "status": job.status}

    @app.post("/ingest", status_code=202)
    async def ingest(
        background: BackgroundTasks,
        response: Response,
        file: Annotated[UploadFile, File()],
        ticker: Annotated[str, Form()],
        fiscal_year: Annotated[int, Form(ge=1990, le=2100)],
        form: Annotated[Form10, Form()] = "10-K",
    ) -> dict[str, str]:
        if not _TICKER.match(ticker):
            raise ApiError("bad_request", 400, "ticker: 1-6 letters, for example AAPL.")
        media = _media_type(file)
        suffix = Path(file.filename or "").suffix.lower()
        if media in HTML_TYPES and suffix in HTML_SUFFIXES:
            kind: Literal["html", "pdf"] = "html"
        elif media in PDF_TYPES and suffix == ".pdf":
            kind = "pdf"
        else:
            raise ApiError(
                "unsupported_media_type",
                415,
                "Only HTML filings (text/html, .html) and PDF files (application/pdf, .pdf) "
                f"are accepted, got '{media or 'no content type'}' for "
                f"'{suffix or 'no extension'}'.",
            )
        data = await _read_limited(file, settings.max_upload_mb * 2**20)
        if not data:
            raise ApiError("bad_request", 400, "The file is empty.")
        if kind == "pdf" and not data.lstrip()[:5] == b"%PDF-":
            raise ApiError("bad_request", 400, "The file is not a valid PDF.")
        if kind == "html":
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:
                raise ApiError("bad_request", 400, "The HTML file is not valid UTF-8.") from None

        job = deps.jobs.create()
        folder = settings.data_dir / "uploads" / job.job_id
        folder.mkdir(parents=True, exist_ok=True)
        payload = folder / ("filing.html" if kind == "html" else "document.pdf")
        payload.write_bytes(data)  # a name chosen by the server, never the client's
        doc_id = (
            f"{ticker.lower()}_{form}_{fiscal_year}"
            if kind == "html"
            else safe_filename(file.filename, ".pdf")
        )
        background.add_task(
            run_job,
            job.job_id,
            kind=kind,
            payload=payload,
            doc_id=doc_id,
            ticker=ticker,
            form=form,
            fiscal_year=fiscal_year,
        )
        return {"job_id": job.job_id, "status": job.status}

    @app.get("/ingest/{job_id}")
    def ingest_status(job_id: str) -> IngestJob:
        job = deps.jobs.get(job_id)
        if job is None:
            raise ApiError("job_not_found", 404, f"No ingestion job '{job_id}'.")
        return job
