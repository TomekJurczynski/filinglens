"""Check the locked dependencies for known vulnerabilities (pip-audit, ADR 0011).

    uv run python scripts/audit.py

Reads the versions of uv.lock (all groups), asks the PyPI advisory database and fails on any
vulnerability that is not listed below. A line in `ACCEPTED` needs a reason that stays true; the
test tests/unit/test_audit_assumptions.py guards the one used today.
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# ChromaDB 1.5.9, no fixed release on 2026-12-08. All four are in the Chroma HTTP SERVER (its
# /api/v2 endpoints and authorization providers). FilingLens uses the embedded PersistentClient
# only and never starts or exposes that server.
ACCEPTED = {
    "PYSEC-2026-311": "server only: code injection before authentication (CVE-2026-45829)",
    "PYSEC-2026-3813": "server only: cross-tenant data access (CVE-2026-45830)",
    "PYSEC-2026-3814": "server only: code injection by an authenticated user (CVE-2026-45833)",
    "PYSEC-2026-3815": "server only: RBAC provider ignores the tenant (CVE-2026-45831)",
}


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
        for vulnerability in ACCEPTED:
            command += ["--ignore-vuln", vulnerability]
        return subprocess.run(command, cwd=ROOT, check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
