"""The accepted ChromaDB advisories (scripts/audit.py, ADR 0011) are about its HTTP server."""

import importlib.util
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
