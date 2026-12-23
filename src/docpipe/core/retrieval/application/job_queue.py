# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Bounded in-process queue for submit-and-poll jobs.

Every job belongs to the owner that submitted it. Polling a job that is unknown, expired or
owned by someone else gives the same answer (None), so ids never leak between owners.
"""

import asyncio
import time
import uuid
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum

from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()


class QueueFullError(Exception):
    """Raised by ``submit`` when the pending limit is reached."""


class JobState(StrEnum):
    """Lifecycle of a job. A job is pending until its run returns or raises."""

    PENDING = "pending"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


@dataclass(frozen=True)
class JobSnapshot[ResultT]:
    """What a poll sees. ``run_ms`` counts the run only, not the wait for a free slot."""

    state: JobState
    result: ResultT | None = None
    run_ms: int = 0


@dataclass
class _Job[ResultT]:
    """Mutable record of one submitted run."""

    owner: str
    state: JobState = JobState.PENDING
    result: ResultT | None = None
    run_ms: int = 0
    finished_at: float = 0.0


class SearchJobQueue[RequestT, ResultT]:
    """Runs jobs with bounded concurrency and keeps finished ones for a limited time.

    All state changes happen without an await in between, so one event loop needs no lock.
    Create it and call it from that loop only.
    """

    def __init__(
        self,
        *,
        run: Callable[[RequestT], Awaitable[ResultT]],
        max_pending: int = 100,
        max_concurrent_runs: int = 4,
        result_ttl_seconds: float = 900,
        max_results: int = 2048,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._run = run
        self._max_pending = max_pending
        self._result_ttl_seconds = result_ttl_seconds
        self._max_results = max_results
        self._clock = clock
        self._slots = asyncio.Semaphore(max_concurrent_runs)
        self._jobs: dict[str, _Job[ResultT]] = {}
        # Finished job ids, oldest first, so expiry and eviction only look at the left end.
        self._finished_ids: deque[str] = deque()
        self._pending = 0
        self._tasks: set[asyncio.Task[None]] = set()

    def submit(self, *, owner: str, request: RequestT) -> str:
        """Start a job and return its id.

        Raises:
            QueueFullError: If ``max_pending`` jobs are already pending. Nothing is started.
        """
        if self._pending >= self._max_pending:
            raise QueueFullError
        query_id = str(uuid.uuid4())
        self._jobs[query_id] = _Job(owner=owner)
        self._pending += 1
        task = asyncio.create_task(self._execute(query_id=query_id, request=request))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return query_id

    def poll(self, *, owner: str, query_id: str) -> JobSnapshot[ResultT] | None:
        """Return the job's state, or None if it is unknown, expired or owned by someone else."""
        self._drop_expired()
        job = self._jobs.get(query_id)
        if job is None or job.owner != owner:
            return None
        return JobSnapshot(state=job.state, result=job.result, run_ms=job.run_ms)

    async def shutdown(self) -> None:
        """Cancel running jobs and forget every job."""
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._jobs.clear()
        self._finished_ids.clear()
        self._pending = 0

    async def _execute(self, *, query_id: str, request: RequestT) -> None:
        """Run one job under a concurrency slot and record how it ended."""
        job = self._jobs[query_id]
        started = self._clock()
        try:
            async with self._slots:
                started = self._clock()
                try:
                    job.result = await self._run(request)
                    job.state = JobState.SUCCEEDED
                except Exception as exc:
                    # Only the type is logged: the message may carry a host, path or credential.
                    logger.error("Retrieval agent run failed: %s", type(exc).__name__)
                    job.state = JobState.FAILED
                except BaseException as exc:
                    logger.error("Retrieval agent run failed: %s", type(exc).__name__)
                    job.state = JobState.FAILED
                    raise
        finally:
            job.run_ms = int((self._clock() - started) * 1000)
            job.finished_at = self._clock()
            self._pending -= 1
            self._finished_ids.append(query_id)
            while len(self._finished_ids) > self._max_results:
                del self._jobs[self._finished_ids.popleft()]

    def _drop_expired(self) -> None:
        """Forget finished jobs whose result outlived the TTL."""
        now = self._clock()
        while self._finished_ids:
            oldest = self._finished_ids[0]
            if now - self._jobs[oldest].finished_at <= self._result_ttl_seconds:
                return
            self._finished_ids.popleft()
            del self._jobs[oldest]
