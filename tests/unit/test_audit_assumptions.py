"""The accepted ChromaDB advisories (scripts/audit.py, ADR 0011) are about its HTTP server."""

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
