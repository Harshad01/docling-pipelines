# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the bounded owner-scoped job queue of the interim retrieval agent host."""

import asyncio

import pytest

from docpipe.core.retrieval.application.job_queue import JobState, QueueFullError, SearchJobQueue
from tests.unit.core.retrieval.fake_clock import FakeClock

OWNER = "alice"


class GatedRun:
    """Run callback that waits for ``gate`` and records how many runs overlap."""

    def __init__(self) -> None:
        self.gate = asyncio.Event()
        self.started = 0
        self.active = 0
        self.peak_active = 0
        self.cancelled = 0

    async def __call__(self, request: str) -> str:
        self.started += 1
        self.active += 1
        self.peak_active = max(self.peak_active, self.active)
        try:
            await self.gate.wait()
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        finally:
            self.active -= 1
        return f"answer to {request}"


async def settle() -> None:
    for _ in range(10):
        await asyncio.sleep(0)


async def finish(*, run: GatedRun) -> None:
    run.gate.set()
    await settle()


async def instant_run(request: str) -> str:
    return f"answer to {request}"


async def failing_run(request: str) -> str:
    msg = f"db.internal refused {request}"
    raise RuntimeError(msg)


async def test_submit_returns_a_pending_job_until_the_run_finishes():
    run = GatedRun()
    queue = SearchJobQueue(run=run)

    query_id = queue.submit(owner=OWNER, request="q")
    await settle()
    pending = queue.poll(owner=OWNER, query_id=query_id)
    await finish(run=run)
    done = queue.poll(owner=OWNER, query_id=query_id)

    assert pending is not None
    assert pending.state is JobState.PENDING
    assert pending.result is None
    assert done is not None
    assert done.state is JobState.SUCCEEDED
    assert done.result == "answer to q"


async def test_each_submit_gets_its_own_id():
    queue = SearchJobQueue(run=instant_run)

    ids = {queue.submit(owner=OWNER, request="q") for _ in range(5)}

    assert len(ids) == 5


async def test_poll_of_an_unknown_id_is_none():
    queue = SearchJobQueue(run=instant_run)

    assert queue.poll(owner=OWNER, query_id="missing") is None


async def test_poll_by_another_owner_is_none_like_an_unknown_id():
    queue = SearchJobQueue(run=instant_run)
    query_id = queue.submit(owner=OWNER, request="q")
    await settle()

    assert queue.poll(owner="bob", query_id=query_id) is None
    assert queue.poll(owner=OWNER, query_id=query_id) is not None


async def test_failed_run_is_a_failed_job_without_result(caplog):
    queue = SearchJobQueue(run=failing_run)
    query_id = queue.submit(owner=OWNER, request="q")
    await settle()

    snapshot = queue.poll(owner=OWNER, query_id=query_id)

    assert snapshot is not None
    assert snapshot.state is JobState.FAILED
    assert snapshot.result is None
    assert "db.internal" not in caplog.text


class CustomBaseException(BaseException):
    """Custom non-Exception base error for failure-path tests."""


async def base_exception_failing_run(request: str) -> str:
    msg = f"fatal base signal on {request}"
    raise CustomBaseException(msg)


async def test_failed_run_with_base_exception_marks_job_failed_and_clears_pending(caplog):
    queue = SearchJobQueue(run=base_exception_failing_run)
    query_id = queue.submit(owner=OWNER, request="q")
    await settle()

    snapshot = queue.poll(owner=OWNER, query_id=query_id)

    assert snapshot is not None
    assert snapshot.state is JobState.FAILED
    assert snapshot.result is None
    assert queue._pending == 0


async def test_submit_is_refused_when_max_pending_jobs_are_pending():
    run = GatedRun()
    queue = SearchJobQueue(run=run, max_pending=2, max_concurrent_runs=1)
    queue.submit(owner=OWNER, request="a")
    queue.submit(owner=OWNER, request="b")
    await settle()

    with pytest.raises(QueueFullError):
        queue.submit(owner=OWNER, request="c")

    await finish(run=run)
    assert run.started == 2


async def test_submit_works_again_once_a_pending_job_has_finished():
    run = GatedRun()
    queue = SearchJobQueue(run=run, max_pending=1)
    queue.submit(owner=OWNER, request="a")
    await finish(run=run)

    assert queue.submit(owner=OWNER, request="b")


async def test_poll_is_never_refused_while_the_queue_is_full():
    run = GatedRun()
    queue = SearchJobQueue(run=run, max_pending=1)
    query_id = queue.submit(owner=OWNER, request="a")
    await settle()

    snapshot = queue.poll(owner=OWNER, query_id=query_id)

    assert snapshot is not None
    assert snapshot.state is JobState.PENDING
    await finish(run=run)


async def test_runs_are_limited_to_max_concurrent_runs_and_the_rest_stay_pending():
    run = GatedRun()
    queue = SearchJobQueue(run=run, max_concurrent_runs=2)
    ids = [queue.submit(owner=OWNER, request=str(n)) for n in range(5)]
    await settle()

    assert run.started == 2
    assert all(queue.poll(owner=OWNER, query_id=i).state is JobState.PENDING for i in ids)

    await finish(run=run)

    assert run.started == 5
    assert run.peak_active == 2
    assert all(queue.poll(owner=OWNER, query_id=i).state is JobState.SUCCEEDED for i in ids)


async def test_run_time_excludes_the_wait_for_a_free_slot():
    clock = FakeClock()
    first_gate = asyncio.Event()
    second_gate = asyncio.Event()
    gates = {"first": first_gate, "second": second_gate}

    async def run(request: str) -> str:
        await gates[request].wait()
        return request

    queue = SearchJobQueue(run=run, max_concurrent_runs=1, clock=clock)
    first = queue.submit(owner=OWNER, request="first")
    second = queue.submit(owner=OWNER, request="second")
    await settle()
    clock.advance(seconds=10)
    first_gate.set()
    await settle()
    clock.advance(seconds=2.5)
    second_gate.set()
    await settle()

    assert queue.poll(owner=OWNER, query_id=first).run_ms == 10_000
    assert queue.poll(owner=OWNER, query_id=second).run_ms == 2_500


async def test_finished_job_is_kept_for_the_ttl_and_then_dropped():
    clock = FakeClock()
    queue = SearchJobQueue(run=instant_run, result_ttl_seconds=900, clock=clock)
    query_id = queue.submit(owner=OWNER, request="q")
    await settle()

    clock.advance(seconds=900)
    assert queue.poll(owner=OWNER, query_id=query_id) is not None

    clock.advance(seconds=0.1)
    assert queue.poll(owner=OWNER, query_id=query_id) is None


async def test_ttl_counts_from_the_end_of_the_run_not_from_the_submit():
    clock = FakeClock()
    run = GatedRun()
    queue = SearchJobQueue(run=run, result_ttl_seconds=900, clock=clock)
    query_id = queue.submit(owner=OWNER, request="q")
    await settle()
    clock.advance(seconds=5_000)

    assert queue.poll(owner=OWNER, query_id=query_id).state is JobState.PENDING

    await finish(run=run)
    clock.advance(seconds=899)

    assert queue.poll(owner=OWNER, query_id=query_id).state is JobState.SUCCEEDED


async def test_only_max_results_finished_jobs_are_kept_oldest_dropped_first():
    clock = FakeClock()
    queue = SearchJobQueue(run=instant_run, max_results=2, clock=clock)
    ids = []
    for n in range(3):
        ids.append(queue.submit(owner=OWNER, request=str(n)))
        await settle()
        clock.advance(seconds=1)

    assert queue.poll(owner=OWNER, query_id=ids[0]) is None
    assert queue.poll(owner=OWNER, query_id=ids[1]) is not None
    assert queue.poll(owner=OWNER, query_id=ids[2]) is not None


async def test_pending_jobs_do_not_count_against_max_results():
    run = GatedRun()
    queue = SearchJobQueue(run=run, max_results=1, max_concurrent_runs=1)
    ids = [queue.submit(owner=OWNER, request=str(n)) for n in range(3)]
    await settle()

    assert all(queue.poll(owner=OWNER, query_id=i) is not None for i in ids)
    await finish(run=run)


async def test_shutdown_cancels_running_jobs_and_forgets_every_job():
    run = GatedRun()
    queue = SearchJobQueue(run=run)
    query_id = queue.submit(owner=OWNER, request="q")
    await settle()

    await queue.shutdown()

    assert run.cancelled == 1
    assert queue.poll(owner=OWNER, query_id=query_id) is None
