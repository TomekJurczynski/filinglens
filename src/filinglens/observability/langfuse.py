"""Optional Langfuse exporter (disabled by default; ADR 0003).

It posts finished traces to the Langfuse public ingestion API over HTTPS with the keys from the
settings (`LANGFUSE_*` in `.env`), so there is no SDK dependency and no Docker requirement. The
local JSONL sink is the source of truth; this one is best effort and its failures are logged, not
raised (see `Trace.export`).
"""

import uuid
from datetime import datetime, timedelta
from typing import Any

import httpx

from filinglens.observability.tracing import scrub

TIMEOUT_S = 5.0


class LangfuseSink:
    def __init__(
        self,
        host: str,
        public_key: str,
        secret_key: str,
        *,
        client: httpx.Client | None = None,
    ) -> None:
        self._url = host.rstrip("/") + "/api/public/ingestion"
        self._auth = (public_key, secret_key)
        self._client = client or httpx.Client(timeout=TIMEOUT_S)

    @staticmethod
    def trace_url(host: str, trace_id: str) -> str:
        return f"{host.rstrip('/')}/trace/{trace_id}"

    def write(self, trace: dict[str, Any]) -> None:
        started = datetime.fromisoformat(trace["started_at"])
        batch: list[dict[str, Any]] = [
            {
                "id": uuid.uuid4().hex,
                "type": "trace-create",
                "timestamp": trace["started_at"],
                "body": {
                    "id": trace["trace_id"],
                    "name": trace["name"],
                    "timestamp": trace["started_at"],
                    "tags": [f"{k}:{v}" for k, v in trace["tags"].items()],
                    "metadata": scrub({"cost_usd": trace["cost_usd"], "status": trace["status"]}),
                },
            }
        ]
        for span in trace["spans"]:
            begin = started + timedelta(milliseconds=span["started_ms"])
            attributes = span["attributes"]
            is_llm = "prompt_tokens" in attributes
            body: dict[str, Any] = {
                "id": uuid.uuid4().hex,
                "traceId": trace["trace_id"],
                "name": span["name"],
                "startTime": begin.isoformat(timespec="milliseconds"),
                "endTime": (begin + timedelta(milliseconds=span["latency_ms"])).isoformat(
                    timespec="milliseconds"
                ),
                "level": "ERROR" if span["status"] == "error" else "DEFAULT",
                "metadata": scrub(attributes),
            }
            if is_llm:
                body["model"] = attributes.get("model")
                body["usage"] = {
                    "input": attributes.get("prompt_tokens", 0),
                    "output": attributes.get("completion_tokens", 0),
                    "totalCost": attributes.get("cost_usd", 0.0),
                }
            batch.append(
                {
                    "id": uuid.uuid4().hex,
                    "type": "generation-create" if is_llm else "span-create",
                    "timestamp": body["startTime"],
                    "body": body,
                }
            )
        response = self._client.post(self._url, json={"batch": batch}, auth=self._auth)
        response.raise_for_status()
