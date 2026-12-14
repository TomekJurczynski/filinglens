"""The accepted ChromaDB advisories (scripts/audit.py, ADR 0011) are about its HTTP server."""

import importlib.util
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVER_USE = ("HttpClient", "AsyncHttpClient", "chromadb.server", "chromadb.app", "chroma run")


def test_no_code_or_container_uses_the_chroma_server() -> None:
    files = [*(ROOT / "src").rglob("*.py"), ROOT / "Makefile"]
    files += [p for p in ROOT.glob("*") if p.name.startswith(("Dockerfile", "docker-compose"))]
    found = [
        f"{path.relative_to(ROOT)}: {marker}"
        for path in files
        for marker in SERVER_USE
        if marker in path.read_text(encoding="utf-8")
    ]
    assert not found, "the accepted advisories apply now; see ADR 0011"


def test_the_audit_checks_cpu_builds_under_their_public_version() -> None:
    # pip-audit cannot look up "2.15.0+cpu" on PyPI and would skip torch without failing.
    spec = importlib.util.spec_from_file_location("audit", ROOT / "scripts" / "audit.py")
    assert spec is not None and spec.loader is not None
    audit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)
    text = "torch==2.15.0+cpu ; sys_platform == 'linux'"
    assert audit.public_versions(text) == "torch==2.15.0 ; sys_platform == 'linux'"


# ADR 0014: the orjson advisories are accepted because nothing of ours reaches them.
ORJSON_USE = ("orjson", "langgraph_sdk", "RemoteGraph", "langsmith")
TRACING_ON = ("LANGSMITH", "LANGCHAIN_TRACING", "LANGCHAIN_API")


def _audit():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("audit", ROOT / "scripts" / "audit.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_no_code_calls_orjson_the_langgraph_remote_client_or_langsmith() -> None:
    found = [
        f"{path.relative_to(ROOT)}: {marker}"
        for path in (ROOT / "src").rglob("*.py")
        for marker in ORJSON_USE
        if marker in path.read_text(encoding="utf-8")
    ]
    assert not found, "the accepted orjson advisories may apply now; see ADR 0014"


def test_nothing_turns_langsmith_tracing_on() -> None:
    files = [*(ROOT / "src").rglob("*.py"), ROOT / "Makefile", ROOT / ".env.example"]
    files += [p for p in ROOT.glob("*") if p.name.startswith(("Dockerfile", "docker-compose"))]
    files += list((ROOT / ".github").rglob("*.yml"))
    found = [
        f"{path.relative_to(ROOT)}: {marker}"
        for path in files
        if path.exists()
        for marker in TRACING_ON
        if marker in path.read_text(encoding="utf-8")
    ]
    assert not found, "tracing would send user text through orjson.dumps; see ADR 0014"


def test_every_accepted_advisory_has_a_reason_and_a_review_date() -> None:
    audit = _audit()
    for vuln_id, entry in audit.ACCEPTED.items():
        assert vuln_id.startswith("PYSEC-") and entry.reason and entry.package
        assert isinstance(entry.review_by, date)
    assert {"PYSEC-2026-4403", "PYSEC-2026-4404", "PYSEC-2026-4405", "PYSEC-2026-4406"} <= set(
        audit.ACCEPTED
    )


def test_a_fixed_version_of_an_accepted_advisory_fails_the_audit() -> None:
    audit = _audit()
    report = {
        "dependencies": [
            {
                "name": "orjson",
                "version": "3.13.0",
                "vulns": [
                    {"id": "PYSEC-2026-4403", "fix_versions": ["3.13.1"]},
                    {"id": "PYSEC-2026-4404", "fix_versions": []},
                    {
                        "id": "PYSEC-2099-1",
                        "fix_versions": ["9.9"],
                    },  # not accepted: pip-audit's job
                ],
            }
        ]
    }
    assert audit.fixes_available(report, audit.ACCEPTED) == [
        "PYSEC-2026-4403 (orjson): fixed in 3.13.1"
    ]
    assert audit.fixes_available({"dependencies": []}, audit.ACCEPTED) == []


def test_an_overdue_review_is_reported() -> None:
    audit = _audit()
    assert audit.overdue(audit.ACCEPTED, date(2026, 12, 14)) == []
    assert (
        len(audit.overdue(audit.ACCEPTED, date(2027, 3, 15))) == 8
    )  # chroma (3-8) and orjson (3-14)
    assert len(audit.overdue(audit.ACCEPTED, date(2027, 3, 9))) == 4  # only the chroma entries
