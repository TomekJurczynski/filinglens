# ADR 0011: dependency audit with pip-audit

Status: accepted (2026-12-08)

## Context

Stage 5 asks for a basic security check of the dependencies. The project already scans commits for
secrets (gitleaks, detect-secrets), but nothing looked for known vulnerabilities.

## Decision

`pip-audit` (PyPA, free, no account) is a dev dependency, pinned in `uv.lock`. `scripts/audit.py`
(`make audit`) audits the versions of the lock file, all groups, and runs in the CI `checks` job,
so a known vulnerability blocks a merge.

Accepted for now: four advisories of ChromaDB 1.5.9 (CVE-2026-45829, -45830, -45831, -45833), the
latest release, with no fixed version. They are in Chroma's HTTP server and its authorization
providers. FilingLens uses the embedded `PersistentClient` and never starts that server;
`tests/unit/test_audit_assumptions.py` fails if code, Makefile or container files start using it.

## Consequences

- A newly published advisory can turn CI red on an unrelated change. That is intended: upgrade,
  or add the advisory to `ACCEPTED` with a reason that stays true.
- The accepted list must be reviewed when ChromaDB releases a new version.
- The audit asks the PyPI advisory service, so it needs the network (CI has it); the tests do not.
