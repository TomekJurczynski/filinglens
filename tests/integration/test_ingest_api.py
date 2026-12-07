import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from filinglens.api.deps import Deps
from filinglens.api.ingest import safe_filename
from filinglens.api.main import create_app
from filinglens.config import Settings
from filinglens.ingestion.manifest import manifest_path, new_manifest, read_manifest, write_manifest
from filinglens.retrieval.vector_store import ChromaVectorStore
from tests.fakes import FakeLLM, FakeReranker, HashingEmbedder
from tests.integration.test_api import answer_json, make_settings

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
HTML = (FIXTURES / "mini_10k.html").read_bytes()
PDF = (FIXTURES / "mini_report.pdf").read_bytes()
EMBEDDER = HashingEmbedder()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return make_settings(tmp_path)


def client(settings: Settings, llm: FakeLLM | None = None) -> TestClient:
    deps = Deps(
        settings,
        embedder_factory=lambda: EMBEDDER,
        llm_factory=lambda: llm or FakeLLM([]),
        reranker_factory=FakeReranker,
    )
    return TestClient(create_app(deps), raise_server_exceptions=False)


def upload(
    api: TestClient,
    content: bytes = HTML,
    *,
    name: str = "mini_10-K_2026.html",
    media: str = "text/html",
    ticker: str = "MINI",
    fiscal_year: str = "2026",
    form: str = "10-K",
):  # type: ignore[no-untyped-def]
    return api.post(
        "/ingest",
        files={"file": (name, content, media)},
        data={"ticker": ticker, "fiscal_year": fiscal_year, "form": form},
    )


def finished(api: TestClient, job_id: str) -> dict[str, object]:
    response = api.get(f"/ingest/{job_id}")
    assert response.status_code == 200
    body: dict[str, object] = response.json()
    return body


def test_html_upload_is_accepted_and_the_job_ends_done(settings: Settings) -> None:
    api = client(settings)
    response = upload(api)
    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    job = finished(api, response.json()["job_id"])
    assert job["status"] == "done"
    assert job["doc_id"] == "mini_10-K_2026"
    assert isinstance(job["chunks"], int) and job["chunks"] > 0
    assert job["error"] is None


def test_an_uploaded_filing_can_be_asked_about_straight_away(settings: Settings) -> None:
    quote = "Cybersecurity incidents could disrupt operations."
    api = client(settings)
    assert finished(api, upload(api).json()["job_id"])["status"] == "done"
    assert api.get("/ready").status_code == 200
    companies = api.get("/companies").json()
    assert [c["ticker"] for c in companies] == ["MINI"]
    assert companies[0]["documents"] == ["mini_10-K_2026"]

    manifest = read_manifest(manifest_path(settings.data_dir))
    assert manifest is not None
    store = ChromaVectorStore(settings.chroma_dir, manifest.collection)
    target = next(c for c in store.chunks_of({"company": "mini"}) if quote in c.text)
    asked = client(settings, FakeLLM([answer_json(target.chunk_id, quote)])).post(
        "/ask",
        json={
            "ticker": "MINI",
            "question": "Could cybersecurity incidents disrupt?",
            "mode": "hybrid",
        },
    )
    assert asked.status_code == 200, asked.text
    assert asked.json()["answer"]["citations"][0]["quote"] == quote


def test_uploading_the_same_document_again_replaces_it(settings: Settings) -> None:
    api = client(settings)
    first = finished(api, upload(api).json()["job_id"])
    second = finished(api, upload(api).json()["job_id"])
    assert second["chunks"] == first["chunks"]
    info = api.get("/companies").json()[0]
    assert info["chunks"] == first["chunks"]  # replaced, not doubled
    assert info["index_version"] == 2  # the BM25 index of the company is rebuilt


def test_pdf_upload_is_indexed_under_its_sanitised_name(settings: Settings) -> None:
    api = client(settings)
    response = upload(api, PDF, name="Q3 report (final).pdf", media="application/pdf")
    assert response.status_code == 202
    job = finished(api, response.json()["job_id"])
    assert job["status"] == "done", job
    assert job["doc_id"] == "Q3_report_final.pdf"


def test_uploaded_files_are_removed_after_the_job(settings: Settings) -> None:
    api = client(settings)
    finished(api, upload(api).json()["job_id"])
    uploads = settings.data_dir / "uploads"
    assert not [p for p in uploads.rglob("*") if p.is_file()]


@pytest.mark.parametrize(
    ("kwargs"),
    [
        {"name": "notes.txt", "media": "text/plain"},
        {"name": "data.json", "media": "application/json"},
        {"name": "image.png", "media": "image/png"},
        {"name": "filing.html", "media": "application/pdf"},  # type and extension disagree
        {"name": "report.pdf", "media": "text/html"},
        {"name": "filing.exe", "media": "text/html"},
        {"name": "noextension", "media": "text/html"},
    ],
)
def test_unsupported_types_are_415(settings: Settings, kwargs: dict[str, str]) -> None:
    response = upload(client(settings), b"whatever", **kwargs)
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "unsupported_media_type"


def test_oversized_file_is_413(settings: Settings) -> None:
    small = settings.model_copy(update={"max_upload_mb": 1})
    response = upload(client(small), b"a" * (2**20 + 1))
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "file_too_large"
    assert not (small.data_dir / "uploads").exists()  # nothing was stored


def test_file_at_the_limit_is_accepted(settings: Settings) -> None:
    small = settings.model_copy(update={"max_upload_mb": 1})
    padded = HTML + b" " * (2**20 - len(HTML))
    assert len(padded) == 2**20
    assert upload(client(small), padded).status_code == 202


@pytest.mark.parametrize(
    ("content", "kwargs"),
    [
        (b"", {}),
        (b"this is not a pdf", {"name": "x.pdf", "media": "application/pdf"}),
        (b"\xff\xfe binary \x00 data", {}),
        (HTML, {"ticker": "../etc"}),
        (HTML, {"ticker": "TOOLONGTICKER"}),
    ],
)
def test_bad_content_is_400(settings: Settings, content: bytes, kwargs: dict[str, str]) -> None:
    response = upload(client(settings), content, **kwargs)
    assert response.status_code == 400, response.text
    assert response.json()["error"]["code"] == "bad_request"


@pytest.mark.parametrize(
    "kwargs", [{"fiscal_year": "abc"}, {"fiscal_year": "1800"}, {"form": "8-K"}, {"ticker": ""}]
)
def test_invalid_form_fields_are_422(settings: Settings, kwargs: dict[str, str]) -> None:
    response = upload(client(settings), **kwargs)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_a_missing_file_is_422(settings: Settings) -> None:
    response = client(settings).post("/ingest", data={"ticker": "MINI", "fiscal_year": "2026"})
    assert response.status_code == 422


@pytest.mark.parametrize(
    "name",
    [
        "../../evil.pdf",
        "..\\..\\evil.pdf",
        "/etc/cron.d/evil.pdf",
        "C:\\Windows\\evil.pdf",
        "a/b/../../../evil.pdf",
    ],
)
def test_path_traversal_in_the_file_name_cannot_leave_the_upload_folder(
    settings: Settings, tmp_path: Path, name: str
) -> None:
    api = client(settings)
    response = upload(api, PDF, name=name, media="application/pdf")
    assert response.status_code == 202
    job = finished(api, response.json()["job_id"])
    assert job["status"] == "done", job
    assert job["doc_id"] == "evil.pdf"
    assert not list(tmp_path.parent.glob("evil*"))
    assert not list(tmp_path.rglob("evil*"))  # only the label survives, never a file


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("report.pdf", "report.pdf"),
        ("My Report 2025.PDF", "My_Report_2025.pdf"),
        ("../../x.pdf", "x.pdf"),
        ("..\\..\\x.pdf", "x.pdf"),
        ("...pdf", "upload.pdf"),
        ("", "upload.pdf"),
        (None, "upload.pdf"),
        ("ünïcode name.pdf", "n_code_name.pdf"),
        ("a" * 300 + ".pdf", "a" * 76 + ".pdf"),
        ("con\x00trol\n.pdf", "con_trol.pdf"),
    ],
)
def test_safe_filename(name: str | None, expected: str) -> None:
    assert safe_filename(name, ".pdf") == expected


def test_declared_fiscal_year_must_match_the_filing(settings: Settings) -> None:
    api = client(settings)
    job = finished(api, upload(api, fiscal_year="2024").json()["job_id"])
    assert job["status"] == "failed"
    assert "fiscal_year is 2024" in str(job["error"])
    assert api.get("/companies").status_code == 503  # nothing was indexed


def test_an_oversized_pdf_fails_the_job_with_a_message(settings: Settings) -> None:
    api = client(settings.model_copy(update={"max_pdf_pages": 1}))
    job = finished(api, upload(api, PDF, name="r.pdf", media="application/pdf").json()["job_id"])
    assert job["status"] == "failed"
    assert "limit is 1" in str(job["error"])


def test_ingestion_into_an_index_built_with_other_settings_fails(settings: Settings) -> None:
    write_manifest(manifest_path(settings.data_dir), new_manifest("other/model", "x", 900, 120, 1))
    api = client(settings)
    job = finished(api, upload(api).json()["job_id"])
    assert job["status"] == "failed"
    assert "make reindex" in str(job["error"])


def test_unknown_job_is_404(settings: Settings) -> None:
    response = client(settings).get("/ingest/doesnotexist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "job_not_found"


def test_error_format_is_the_unified_one(settings: Settings) -> None:
    response = upload(client(settings), b"x", name="a.txt", media="text/plain")
    error = response.json()["error"]
    assert set(error) == {"code", "message", "request_id"}
    assert error["request_id"] == response.headers["X-Request-ID"]
    json.dumps(error)


# --- POST /ingest/edgar ----------------------------------------------------------------------


class FakeEdgar:
    """Stands in for EdgarClient: one filing of MINI, fiscal year 2026."""

    def __init__(self) -> None:
        from datetime import date

        from filinglens.ingestion.edgar import Filing

        self.filing = Filing(
            cik=1,
            accession_number="0000000001-26-000001",
            form="10-K",
            filing_date=date(2026, 3, 1),
            report_date=date(2026, 1, 31),
            primary_document="mini.htm",
            is_inline_xbrl=True,
        )
        self.downloads = 0

    def resolve_cik(self, ticker: str) -> int:
        return 1

    def list_filings(self, cik: int, form: str = "10-K") -> list[object]:
        return [self.filing]

    def get_filing_html(self, filing: object) -> str:
        self.downloads += 1
        return HTML.decode("utf-8")


def edgar_client(settings: Settings, edgar: FakeEdgar) -> TestClient:
    deps = Deps(
        settings,
        embedder_factory=lambda: EMBEDDER,
        llm_factory=lambda: FakeLLM([]),
        reranker_factory=FakeReranker,
        edgar_factory=lambda: edgar,  # type: ignore[arg-type,return-value]
    )
    return TestClient(create_app(deps), raise_server_exceptions=False)


def test_a_10k_from_edgar_is_downloaded_indexed_and_not_downloaded_twice(
    settings: Settings,
) -> None:
    edgar = FakeEdgar()
    api = edgar_client(settings, edgar)
    first = api.post("/ingest/edgar", json={"ticker": "MINI", "year": 2026})
    assert first.status_code == 202
    job = finished(api, first.json()["job_id"])
    assert job["status"] == "done" and job["doc_id"] == "mini_10-K_2026" and job["chunks"]
    second = finished(api, api.post("/ingest/edgar", json={"ticker": "MINI"}).json()["job_id"])
    assert second["status"] == "done" and second["doc_id"] == "mini_10-K_2026"
    assert edgar.downloads == 1  # the second request found the document in the manifest


def test_edgar_ingest_of_a_year_with_no_filing_fails_with_a_clear_message(
    settings: Settings,
) -> None:
    api = edgar_client(settings, FakeEdgar())
    job = finished(
        api, api.post("/ingest/edgar", json={"ticker": "MINI", "year": 1999}).json()["job_id"]
    )
    assert job["status"] == "failed" and "no 10-K of MINI for fiscal year 1999" in str(job["error"])


def test_edgar_ingest_rejects_a_bad_ticker_and_form(settings: Settings) -> None:
    api = edgar_client(settings, FakeEdgar())
    assert api.post("/ingest/edgar", json={"ticker": "../x"}).status_code == 422
    assert api.post("/ingest/edgar", json={"ticker": "MINI", "form": "10-Q"}).status_code == 422


def test_the_agent_tool_indexes_a_filing_through_the_same_function(settings: Settings) -> None:
    from filinglens.agent.tools import FetchFromSecEdgar

    edgar = FakeEdgar()
    deps = Deps(
        settings,
        embedder_factory=lambda: EMBEDDER,
        llm_factory=lambda: FakeLLM([]),
        reranker_factory=FakeReranker,
        edgar_factory=lambda: edgar,  # type: ignore[arg-type,return-value]
    )
    create_app(deps)  # installs the router, which provides the ingester
    assert deps.edgar_ingester is not None
    manifest = new_manifest(
        settings.embed_model,
        settings.embed_model_revision,
        settings.chunk_size,
        settings.chunk_overlap,
        settings.index_schema_version,
    )
    result = FetchFromSecEdgar(deps.toolbox(manifest))({"ticker": "MINI", "year": 2026})
    assert result.ok and "indexed: mini_10-K_2026" in result.note
