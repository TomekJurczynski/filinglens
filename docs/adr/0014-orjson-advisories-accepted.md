# ADR 0014: four orjson advisories accepted, with conditions

Status: proposed (2026-12-14), accepted only by the owner

## Context

On 2026-12-14 the dependency audit (ADR 0011) turned red on an unrelated pull request: four advisories
for `orjson 3.13.0` were published. orjson is not a direct dependency. It is pulled in by `chromadb`
(hard dependency), `langgraph-sdk` (through `langgraph`) and `langsmith` (through `langchain-core`).

3.13.0 is the latest release and none of the four advisories has a fixed version (checked on PyPI for
all 33 releases from 3.9.14 on).

| ID | CVE | Class | Function | Affected releases |
| --- | --- | --- | --- | --- |
| PYSEC-2026-4403 | CVE-2026-111182 | key hash collision: a value lands on the wrong field | `orjson.loads()` | all from 3.9.14 |
| PYSEC-2026-4404 | CVE-2026-111186 | heap buffer overflow, possible code execution | `orjson.dumps()` of a list or tuple | 3.12.0, 3.13.0 |
| PYSEC-2026-4405 | CVE-2026-111189 | read of freed memory | `orjson.loads()` of a released `memoryview` | all from 3.9.14 |
| PYSEC-2026-4406 | CVE-2026-120506 | heap overflow with nested arrays | `orjson.dumps()` | 3.10.6 to 3.13.0 |

## What reaches orjson (static check of the installed packages, 2026-12-14)

Versions: orjson 3.13.0, chromadb 1.5.9, langgraph 1.2.25, langgraph-sdk 0.4.14, langsmith 0.16.9.

- **FilingLens code:** no module under `src/` imports or calls orjson, langgraph-sdk or langsmith.
  JSON in the project goes through the standard `json` module and pydantic. Model output is parsed by
  pydantic, not by orjson.
- **chromadb:** uses orjson in the HTTP client (`api/fastapi.py`, `api/async_fastapi.py`) and in the HTTP
  server (`server/fastapi`). FilingLens uses the embedded `PersistentClient` only (the same condition as
  ADR 0011), which does not call orjson.
- **langgraph-sdk:** the client of a remote LangGraph server (`RemoteGraph`). FilingLens runs its agent
  graph in process and never talks to such a server. At most the package is imported.
- **langsmith:** `orjson.dumps()` serializes trace runs, and only when tracing is on
  (`LANGSMITH_TRACING` or `LANGCHAIN_TRACING_V2` set to true; the default is off). This is the one path
  where user questions and filing text could be passed to `dumps()` as nested lists, which is what
  4404 and 4406 need. Nothing in the repository, the container files or CI turns tracing on.
- **litellm:** uses orjson only in its proxy server modules, which FilingLens does not run.

| Advisory | Untrusted input can reach it? |
| --- | --- |
| 4403, 4405 (`loads`) | No. Nothing parses untrusted JSON with orjson; nobody passes a `memoryview`. |
| 4404, 4406 (`dumps`) | Only if someone turns on LangSmith tracing, which is off and not configurable from the API. |

## Options considered

1. **Upgrade:** there is no fixed version.
2. **Pin an older orjson:** 3.11.9 is the newest release without 4404 (langgraph-sdk needs 3.11.5 or
   newer), but it is still affected by 4403, 4405 and 4406, so the audit would stay red and the pin would
   only trade one ignored advisory for an override that blocks the real fix when it appears. Not chosen.
3. **Remove the dependency path:** orjson is a hard dependency of chromadb and of langsmith (every
   interpreter but PyPy), so an override cannot remove it.
4. **Accept the four advisories** while the conditions below hold. Chosen.

## Decision

Add the four IDs to `ACCEPTED` in `scripts/audit.py`, each with the package, the reason and a review date
(2027-03-14). The conditions are enforced by code, not only by this text:

- `tests/unit/test_audit_assumptions.py` fails if any module under `src/` mentions orjson, langgraph-sdk,
  `RemoteGraph` or langsmith, or if the source, the Makefile, `.env.example`, the container files or CI
  mention a LangSmith or LangChain tracing setting.
- The audit runs a second pass without the exceptions and **fails when any accepted advisory lists a fixed
  version**: the exception has to go and the dependency has to be upgraded (this also covers the four
  ChromaDB entries of ADR 0011).
- An entry past its review date is printed as `REVIEW OVERDUE` in the audit output (a warning, so that an
  unrelated pull request is not blocked by a date).

## Consequences

- A user who sets `LANGSMITH_TRACING=true` in their own environment for a deployment changes the
  assumption: the heap-overflow advisories (4404, 4406) would then apply to text from user questions and
  filings. The README must not suggest it, and this ADR must be revisited before FilingLens ships a
  tracing integration of that kind (Langfuse has its own exporter and does not use orjson).
- The accepted list now has two groups with different review dates; both are checked on every CI run.
- If the owner prefers defence in depth, `orjson<3.12` in a uv constraint removes 4404 only (the one
  with possible code execution) at the cost described in option 2. Not recommended.
