"""Check the locked dependencies for known vulnerabilities (pip-audit, ADR 0011).

    uv run python scripts/audit.py

Reads the versions of uv.lock (all groups), asks the PyPI advisory database and fails on any
vulnerability that is not listed below. A line in `ACCEPTED` needs a reason that stays true (the
tests in tests/unit/test_audit_assumptions.py guard the assumptions) and a review date. The audit
also fails when an accepted advisory gets a fixed version: the exception then has to go.
"""

import json
import re
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any, NamedTuple

ROOT = Path(__file__).resolve().parents[1]


class Accepted(NamedTuple):
    package: str
    reason: str
    review_by: date  # an overdue entry is reported, a fixed version makes the audit fail


# ChromaDB 1.5.9, no fixed release on 2026-12-08. All four are in the Chroma HTTP SERVER (its
# /api/v2 endpoints and authorization providers). FilingLens uses the embedded PersistentClient
# only and never starts or exposes that server (ADR 0011).
_CHROMA_REVIEW = date(2027, 3, 8)
# orjson 3.13.0, the latest release, no fixed version on 2026-12-14 (ADR 0014). It reaches the
# project through chromadb, langgraph-sdk and langsmith; no FilingLens code calls it, and the
# paths that do (the Chroma HTTP client, the LangGraph remote client, LangSmith tracing) are not
# used or are off by default.
_ORJSON_REVIEW = date(2027, 3, 14)
ACCEPTED = {
    "PYSEC-2026-311": Accepted(
        "chromadb",
        "server only: code injection before authentication (CVE-2026-45829)",
        _CHROMA_REVIEW,
    ),
    "PYSEC-2026-3813": Accepted(
        "chromadb", "server only: cross-tenant data access (CVE-2026-45830)", _CHROMA_REVIEW
    ),
    "PYSEC-2026-3814": Accepted(
        "chromadb",
        "server only: code injection by an authenticated user (CVE-2026-45833)",
        _CHROMA_REVIEW,
    ),
    "PYSEC-2026-3815": Accepted(
        "chromadb", "server only: RBAC provider ignores the tenant (CVE-2026-45831)", _CHROMA_REVIEW
    ),
    "PYSEC-2026-4403": Accepted(
        "orjson",
        "loads(): key hash collision needs untrusted JSON through orjson.loads (CVE-2026-111182)",
        _ORJSON_REVIEW,
    ),
    "PYSEC-2026-4404": Accepted(
        "orjson",
        "dumps(): heap overflow needs attacker-controlled lists, only LangSmith tracing "
        "(off by default) could pass them (CVE-2026-111186)",
        _ORJSON_REVIEW,
    ),
    "PYSEC-2026-4405": Accepted(
        "orjson",
        "loads(): released memoryview, no caller passes a memoryview (CVE-2026-111189)",
        _ORJSON_REVIEW,
    ),
    "PYSEC-2026-4406": Accepted(
        "orjson",
        "dumps(): nested-array overflow, same exposure as PYSEC-2026-4404 (CVE-2026-120506)",
        _ORJSON_REVIEW,
    ),
}


def fixes_available(report: dict[str, Any], accepted: dict[str, Accepted]) -> list[str]:
    """Accepted advisories for which the (unfiltered) audit report now lists a fixed version."""
    found = []
    for dependency in report.get("dependencies", []):
        for vuln in dependency.get("vulns", []):
            if vuln["id"] in accepted and vuln.get("fix_versions"):
                versions = ", ".join(vuln["fix_versions"])
                found.append(f"{vuln['id']} ({dependency['name']}): fixed in {versions}")
    return found


def overdue(accepted: dict[str, Accepted], today: date) -> list[str]:
    return [
        f"{vuln_id} ({entry.package}): review was due {entry.review_by}"
        for vuln_id, entry in accepted.items()
        if entry.review_by < today
    ]


def public_versions(requirements: str) -> str:
    """ "torch==2.15.0+cpu" -> "torch==2.15.0": the advisory database knows the public version only,
    and pip-audit would skip the CPU build without failing. Hashes are not verified here."""
    return re.sub(r"(?m)^([A-Za-z0-9_.-]+==[^\s;+]+)\+[A-Za-z0-9.]+", r"\g<1>", requirements)


def main() -> int:
    with tempfile.TemporaryDirectory() as folder:
        requirements = Path(folder) / "requirements.txt"
        subprocess.run(
            [
                "uv",
                "export",
                "--locked",
                "--all-groups",
                "--no-emit-project",
                "--format",
                "requirements-txt",
                "--quiet",
                "--output-file",
                str(requirements),
            ],
            cwd=ROOT,
            check=True,
        )
        requirements.write_text(
            public_versions(requirements.read_text(encoding="utf-8")), encoding="utf-8"
        )
        command = [sys.executable, "-m", "pip_audit", "-r", str(requirements)]
        command += ["--require-hashes", "--disable-pip"]
        unfiltered = subprocess.run(
            [*command, "--format", "json"], cwd=ROOT, check=False, capture_output=True, text=True
        )
        for vulnerability in ACCEPTED:
            command += ["--ignore-vuln", vulnerability]
        status = subprocess.run(command, cwd=ROOT, check=False).returncode
    for line in overdue(ACCEPTED, date.today()):
        print(f"REVIEW OVERDUE: {line}", file=sys.stderr)
    try:
        fixed = fixes_available(json.loads(unfiltered.stdout), ACCEPTED)
    except json.JSONDecodeError:
        print(
            "the audit report could not be read: cannot check for fixed versions", file=sys.stderr
        )
        return 1
    for line in fixed:
        print(f"FIX AVAILABLE, remove the exception (ADR 0011, 0014): {line}", file=sys.stderr)
    return 1 if fixed else status


if __name__ == "__main__":
    sys.exit(main())
