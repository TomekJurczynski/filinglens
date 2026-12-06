"""In-memory registry of ingestion jobs (single process; a restart forgets finished jobs)."""

import threading
import uuid

from filinglens.core.api_schemas import IngestJob


class JobStore:
    def __init__(self) -> None:
        self._jobs: dict[str, IngestJob] = {}
        self._lock = threading.Lock()

    def create(self) -> IngestJob:
        job = IngestJob(job_id=uuid.uuid4().hex[:12], status="queued")
        with self._lock:
            self._jobs[job.job_id] = job
        return job

    def get(self, job_id: str) -> IngestJob | None:
        with self._lock:
            return self._jobs.get(job_id)

    def update(self, job_id: str, **changes: object) -> None:
        with self._lock:
            self._jobs[job_id] = self._jobs[job_id].model_copy(update=changes)
