# ADR 0013: image build and scan with Trivy

Status: accepted (2026-12-09)

## Context

`pip-audit` (ADR 0011) sees the Python packages only. The image also holds Debian packages, and a
change can break the Dockerfile without any test noticing.

## Decision

The CI job `image` builds the image (no push), starts it without a network and waits for the
healthcheck (so the models inside it load offline), and scans it with Trivy: vulnerabilities of
severity HIGH and CRITICAL that have a fix, and secrets.

Trivy's ecosystem was compromised in March 2026 (GHSA-69fq-xp46-6x23: moved action tags, a
malicious release). Therefore the action is pinned to a commit SHA (v0.36.0; its nested actions are
pinned by SHA too) and the Trivy version is set explicitly (v0.77.0), because the default of the
action (v0.70.0) has later advisories. The job has read-only permissions and no secrets.

## Consequences

- Vulnerabilities without a fixed version do not fail the job (`ignore-unfixed`), so the report is
  not a statement that the image has none.
- A new advisory with a fix can turn CI red on an unrelated change: update the base image digest or
  the lock file.
- The first scan found 7 HIGH findings in the pinned base image (OpenSSL, zstd) with fixes in
  Debian, so the runtime stage runs `apt-get upgrade`. The digest pins the starting point only: two
  builds on different days can hold different Debian packages.
- Updating Trivy or the action means checking their releases and advisories first.
