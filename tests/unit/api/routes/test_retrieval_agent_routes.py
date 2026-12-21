# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Contract smoke tests of the interim retrieval agent submit and poll routes.

The routes run against a fake run callback: no model, vector store or graph is involved.
"""

import threading
import time
import uuid
from contextlib import ExitStack
from functools import partial
from typing import Any
from unittest.mock import Mock

import anyio.to_thread
import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException as StarletteHTTPException

import docpipe.api.main as api_main
from docpipe.api.auth.config import DEFAULT_COOKIE_NAME
from docpipe.api.auth.dependencies import LOCAL_PRINCIPAL_USERNAME, get_current_user
from docpipe.api.auth.jwt_handler import JWTConfig, create_access_token
from docpipe.api.auth.models import User
from docpipe.api.dto.retrieval_dto import AgentAdditionalInfoResponse, AgentBudgetResponse
from docpipe.api.middleware.error_handler import (
    docpipe_exception_handler,
    generic_exception_handler,
    http_exception_handler,
    validation_exception_handler,
)
from docpipe.api.routes import retrieval_agent
from docpipe.api.routes.retrieval_agent import get_library_exists, retrieval_agent_lifespan, retrieval_agent_router
from docpipe.core.assets.document_libraries.application.services.document_library_service import (
    DocumentLibraryService,
)
from docpipe.core.operators.graph.domain.read_contract import GraphId
from docpipe.core.retrieval.application.evidence_assembly import graph_fact_to_public_dict
from docpipe.core.retrieval.application.job_queue import SearchJobQueue
from docpipe.core.retrieval.domain.agent_run import (
    AgentBudget,
    AgentRunRequest,
    AgentRunResult,
    AgentRunStatus,
    AgentTraceStep,
    VectorHit,
    VectorResult,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader
from tests.unit.core.operators.graph.domain.boundary_fixtures import make_fact
from tests.unit.core.retrieval.fake_clock import FakeClock

SUBMIT = "/v2/retrieval/agent/search"
POLL = "/v2/retrieval/agent/search/result"
LIBRARY = "library-1"
ENABLED = {"enabled": True, "agent": {"enabled": True}}
JWT_SECRET = "s" * 40  # pragma: allowlist secret
GENERIC_NOT_FOUND = "The requested resource was not found."


def make_graph_fact_dict() -> dict[str, Any]:
    return graph_fact_to_public_dict(fact=make_fact(fact_id="fact-accepted", graph_id=GraphId("graph-target")))


def finished_result(
    *,
    generated_text: str | None = "The answer.",
    status: AgentRunStatus = AgentRunStatus.SUCCESS,
    graph_evidence: list[dict[str, Any]] | None = None,
    graph_coverage: dict[str, Any] | None = None,
) -> AgentRunResult:
    return AgentRunResult(
        generated_text=generated_text,
        results=[VectorResult(document_set_id="set-1", hits=[VectorHit(document_id="doc-1", text=None, score=0.5)])],
        status=status,
        trace=[AgentTraceStep(step=1, tool="vector_search", item_count=3, incomplete=False, duration_ms=12)],
        budget=AgentBudget(
            llm_calls=2,
            max_llm_calls=8,
            tool_calls=1,
            max_tool_calls=12,
            input_tokens=100,
            output_tokens=20,
            elapsed_ms=300,
            max_elapsed_ms=120_000,
        ),
        graph_evidence=graph_evidence,
        graph_coverage=graph_coverage,
    )


class FakeRun:
    """Run callback that can be held at a gate, with call and overlap counters."""

    def __init__(self, *, result: AgentRunResult | None = None, hold: bool = False, error: Exception | None = None):
        self.result = result or finished_result()
        self.error = error
        self.gate = threading.Event()
        if not hold:
            self.gate.set()
        self.requests: list[AgentRunRequest] = []
        self._lock = threading.Lock()
        self._active = 0
        self.peak_active = 0

    async def __call__(self, request: AgentRunRequest) -> AgentRunResult:
        with self._lock:
            self.requests.append(request)
            self._active += 1
            self.peak_active = max(self.peak_active, self._active)
        try:
            await anyio.to_thread.run_sync(self.gate.wait)
        finally:
            with self._lock:
                self._active -= 1
        if self.error is not None:
            raise self.error
        return self.result

    def wait_for_requests(self, *, count: int) -> None:
        wait_until(lambda: len(self.requests) >= count)


def wait_until(condition, *, seconds: float = 5.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "condition not reached in time"
        time.sleep(0.01)


def poll_until_finished(*, client: TestClient, query_id: str, headers: dict | None = None):
    deadline = time.monotonic() + 5
    while True:
        response = client.get(f"{POLL}/{query_id}", headers=headers)
        if response.status_code != 202:
            return response
        assert time.monotonic() < deadline, "job did not finish in time"
        time.sleep(0.01)


def body_of(*, query: str = "What is it?", library: str = LIBRARY, **extra: Any) -> dict[str, Any]:
    return {"document_library_id": library, "query": query, **extra}


@pytest.fixture
def make_client(monkeypatch):
    """Build a client on a small app with the agent router, the production lifespan and a fake library lookup."""
    stack = ExitStack()

    def make(
        *,
        run: FakeRun | None = None,
        retrieval: dict | None = ENABLED,
        libraries: tuple[str, ...] = (LIBRARY,),
        clock: FakeClock | None = None,
        user: dict[str, User] | None = None,
    ) -> TestClient:
        monkeypatch.setattr(DocpipeConfigLoader, "_config", {} if retrieval is None else {"retrieval": retrieval})
        if clock is not None:
            monkeypatch.setattr(retrieval_agent, "SearchJobQueue", partial(SearchJobQueue, clock=clock))
        app = FastAPI(lifespan=retrieval_agent_lifespan)
        if run is not None:
            app.state.retrieval_agent_run = run
        app.include_router(retrieval_agent_router)
        app.add_exception_handler(StarletteHTTPException, http_exception_handler)
        app.add_exception_handler(RequestValidationError, validation_exception_handler)
        app.add_exception_handler(DocpipeException, docpipe_exception_handler)
        app.add_exception_handler(Exception, generic_exception_handler)
        app.dependency_overrides[get_library_exists] = lambda: lambda library_id: library_id in libraries
        if user is not None:
            app.dependency_overrides[get_current_user] = lambda: user["current"]
        return stack.enter_context(TestClient(app, raise_server_exceptions=False))

    yield make
    stack.close()


@pytest.fixture
def run() -> FakeRun:
    return FakeRun()


def assert_error(*, response, status_code: int, code: str, message: str) -> None:
    assert response.status_code == status_code
    body = response.json()
    assert set(body) == {"errors", "trace", "status_code"}
    assert body["status_code"] == status_code
    assert body["errors"] == [{"code": code, "message": message}]


class TestSubmit:
    def test_valid_request_is_accepted_with_a_pending_body(self, make_client, run):
        client = make_client(run=run)

        response = client.post(SUBMIT, json=body_of())

        assert response.status_code == 202
        body = response.json()
        assert set(body) == {"query_id", "status"}
        assert body["status"] == "pending"
        assert str(uuid.UUID(body["query_id"])) == body["query_id"]

    def test_run_receives_the_request_and_the_owner(self, make_client, run):
        client = make_client(run=run)

        client.post(SUBMIT, json=body_of(query="Who supplies Northwind?"))
        run.wait_for_requests(count=1)

        assert run.requests == [
            AgentRunRequest(
                owner=LOCAL_PRINCIPAL_USERNAME,
                document_library_id=LIBRARY,
                query="Who supplies Northwind?",
                limit=10,
            )
        ]

    @pytest.mark.parametrize("key", ["searchConfig", "search_config"])
    def test_limit_comes_from_the_search_config_under_either_name(self, make_client, run, key):
        client = make_client(run=run)

        client.post(SUBMIT, json={**body_of(), key: {"limit": 25}})
        run.wait_for_requests(count=1)

        assert run.requests[0].limit == 25

    @pytest.mark.parametrize("search_config", [{}, {"limit": None}, None])
    def test_missing_limit_uses_the_configured_default(self, make_client, run, search_config):
        client = make_client(run=run, retrieval={**ENABLED, "default_limit": 7})

        client.post(SUBMIT, json=body_of(searchConfig=search_config))
        run.wait_for_requests(count=1)

        assert run.requests[0].limit == 7

    def test_unknown_fields_are_ignored(self, make_client, run):
        client = make_client(run=run)

        response = client.post(
            SUBMIT, json=body_of(container_id="x", container_type="y", evaluate=True, extra={"a": 1})
        )

        assert response.status_code == 202

    @pytest.mark.parametrize(
        "body",
        [
            body_of(library="a" * 256, query="q" * 2048, searchConfig={"limit": 1}),
            body_of(searchConfig={"limit": 100}),
        ],
    )
    def test_values_at_the_limits_are_accepted(self, make_client, run, body):
        client = make_client(run=run, libraries=(body["document_library_id"],))

        assert client.post(SUBMIT, json=body).status_code == 202

    @pytest.mark.parametrize(
        "body",
        [
            {"query": "q"},
            {"document_library_id": LIBRARY},
            {"document_library_id": "", "query": "q"},
            {"document_library_id": "a" * 257, "query": "q"},
            {"document_library_id": 5, "query": "q"},
            {"document_library_id": LIBRARY, "query": ""},
            {"document_library_id": LIBRARY, "query": "   \n\t"},
            {"document_library_id": LIBRARY, "query": "q" * 2049},
            {"document_library_id": LIBRARY, "query": 123},
            {"document_library_id": LIBRARY, "query": "q", "searchConfig": {"limit": 0}},
            {"document_library_id": LIBRARY, "query": "q", "searchConfig": {"limit": 101}},
            {"document_library_id": LIBRARY, "query": "q", "searchConfig": {"limit": "5"}},
            {"document_library_id": LIBRARY, "query": "q", "searchConfig": {"limit": 2.5}},
            {"document_library_id": LIBRARY, "query": "q", "searchConfig": {"limit": True}},
            {"document_library_id": LIBRARY, "query": "q", "searchConfig": "ten"},
            ["not", "an", "object"],
        ],
    )
    def test_a_body_that_breaks_a_rule_is_invalid_request_and_starts_no_run(self, make_client, run, body):
        client = make_client(run=run)

        response = client.post(SUBMIT, json=body)

        assert_error(response=response, status_code=400, code="invalid_request", message="The request is invalid.")
        assert run.requests == []

    def test_a_body_that_is_not_json_is_invalid_request(self, make_client, run):
        client = make_client(run=run)

        response = client.post(SUBMIT, content=b"{not json", headers={"Content-Type": "application/json"})

        assert_error(response=response, status_code=400, code="invalid_request", message="The request is invalid.")
        assert run.requests == []

    def test_unknown_library_is_not_found_and_starts_no_run(self, make_client, run):
        client = make_client(run=run)

        response = client.post(SUBMIT, json=body_of(library="other-library"))

        assert_error(response=response, status_code=404, code="not_found", message=GENERIC_NOT_FOUND)
        assert run.requests == []

    def test_storage_docpipe_exception_answers_generic_500_without_internal_text(self, make_client, run):
        client = make_client(run=run)

        def raising_exists(_id: str) -> bool:
            raise DocpipeException("duckdb failed at /secret/internal/path.duckdb", status_code=500)

        client.app.dependency_overrides[get_library_exists] = lambda: raising_exists

        response = client.post(SUBMIT, json=body_of())

        assert_error(response=response, status_code=500, code="internal_error", message="The search failed.")
        assert "duckdb" not in response.text
        assert "secret" not in response.text

    def test_a_full_queue_refuses_the_submit_with_queue_full_and_starts_nothing(self, make_client):
        run = FakeRun(hold=True)
        client = make_client(run=run, retrieval={**ENABLED, "async_queue": {"max_depth": 2}})
        client.post(SUBMIT, json=body_of())
        client.post(SUBMIT, json=body_of())

        response = client.post(SUBMIT, json=body_of())

        assert_error(
            response=response, status_code=503, code="queue_full", message="The service is busy, try again later."
        )
        run.wait_for_requests(count=2)
        assert len(run.requests) == 2
        run.gate.set()

    def test_submit_is_accepted_again_after_a_job_finished(self, make_client):
        run = FakeRun(hold=True)
        client = make_client(run=run, retrieval={**ENABLED, "async_queue": {"max_depth": 1}})
        first = client.post(SUBMIT, json=body_of()).json()["query_id"]
        assert client.post(SUBMIT, json=body_of()).status_code == 503

        run.gate.set()
        poll_until_finished(client=client, query_id=first)

        assert client.post(SUBMIT, json=body_of()).status_code == 202


class TestDisabled:
    @pytest.mark.parametrize(
        ("retrieval", "wired"),
        [
            pytest.param(None, True, id="no retrieval block"),
            pytest.param({"enabled": False, "agent": {"enabled": True}}, True, id="retrieval off"),
            pytest.param({"enabled": True, "agent": {"enabled": False}}, True, id="agent off"),
            pytest.param({"enabled": True}, True, id="agent block missing"),
            pytest.param(ENABLED, False, id="no run wired"),
            pytest.param({"enabled": True, "default_limit": 0, "agent": {"enabled": True}}, True, id="invalid setting"),
            pytest.param(True, True, id="retrieval is bool"),
            pytest.param("on", True, id="retrieval is str"),
            pytest.param(100, True, id="retrieval is int"),
            pytest.param([1, 2], True, id="retrieval is list"),
            pytest.param({"enabled": True, "agent": True}, True, id="agent is bool"),
            pytest.param({"enabled": True, "agent": "on"}, True, id="agent is str"),
            pytest.param({"enabled": True, "agent": {"enabled": True}, "async_queue": 100}, True, id="queue is int"),
            pytest.param({"enabled": True, "agent": {"enabled": True}, "async_queue": [1]}, True, id="queue is list"),
        ],
    )
    def test_both_routes_answer_retrieval_disabled(self, make_client, retrieval, wired):
        run = FakeRun()
        client = make_client(run=run if wired else None, retrieval=retrieval)

        submit = client.post(SUBMIT, json=body_of())
        poll = client.get(f"{POLL}/{uuid.uuid4()}")

        for response in (submit, poll):
            assert_error(
                response=response, status_code=503, code="retrieval_disabled", message="Retrieval is not available."
            )
        assert run.requests == []

    def test_disabled_is_answered_before_the_body_is_checked(self, make_client):
        client = make_client(run=FakeRun(), retrieval=None)

        response = client.post(SUBMIT, json={"query": ""})

        assert response.status_code == 503
        assert response.json()["errors"][0]["code"] == "retrieval_disabled"


class TestPoll:
    def test_a_running_job_answers_202_with_the_pending_body(self, make_client):
        run = FakeRun(hold=True)
        client = make_client(run=run)
        query_id = client.post(SUBMIT, json=body_of()).json()["query_id"]

        response = client.get(f"{POLL}/{query_id}")

        assert response.status_code == 202
        assert response.json() == {"query_id": query_id, "status": "pending"}
        run.gate.set()

    def test_a_finished_job_answers_200_with_exactly_the_terminal_fields(self, make_client, run):
        client = make_client(run=run)
        query_id = client.post(SUBMIT, json=body_of()).json()["query_id"]

        response = poll_until_finished(client=client, query_id=query_id)

        assert response.status_code == 200
        body = response.json()
        assert set(body) == {"request_id", "generated_text", "results", "status", "execution_time", "additional_info"}
        assert body["request_id"] == query_id
        assert body["generated_text"] == "The answer."
        assert body["status"] == "success"
        assert isinstance(body["execution_time"], int)
        assert body["execution_time"] >= 0
        assert body["results"] == [
            {
                "source": "vector",
                "data": [{"document_id": "doc-1", "text": None, "score": 0.5}],
                "metadata": {"document_set_id": "set-1"},
            }
        ]

    def test_additional_info_carries_the_trace_and_the_budget_with_their_exact_fields(self, make_client, run):
        client = make_client(run=run)
        query_id = client.post(SUBMIT, json=body_of()).json()["query_id"]

        info = poll_until_finished(client=client, query_id=query_id).json()["additional_info"]

        assert info["agent_trace"] == [
            {"step": 1, "tool": "vector_search", "item_count": 3, "incomplete": False, "duration_ms": 12}
        ]
        assert info["agent_budget"] == {
            "llm_calls": 2,
            "max_llm_calls": 8,
            "tool_calls": 1,
            "max_tool_calls": 12,
            "input_tokens": 100,
            "output_tokens": 20,
            "elapsed_ms": 300,
            "max_elapsed_ms": 120_000,
        }

    def test_baseline_arm_omits_the_graph_fields(self, make_client):
        client = make_client(run=FakeRun(result=finished_result(graph_evidence=None, graph_coverage=None)))
        query_id = client.post(SUBMIT, json=body_of()).json()["query_id"]

        info = poll_until_finished(client=client, query_id=query_id).json()["additional_info"]

        assert set(info) == {"agent_trace", "agent_budget"}

    def test_graph_arm_carries_both_graph_fields_even_when_empty(self, make_client):
        empty_coverage = {"incomplete": False, "reasons": [], "calls": []}
        client = make_client(run=FakeRun(result=finished_result(graph_evidence=[], graph_coverage=empty_coverage)))
        query_id = client.post(SUBMIT, json=body_of()).json()["query_id"]

        info = poll_until_finished(client=client, query_id=query_id).json()["additional_info"]

        assert set(info) == {"agent_trace", "agent_budget", "graph_evidence", "graph_coverage"}
        assert info["graph_evidence"] == []
        assert info["graph_coverage"] == empty_coverage

    def test_graph_arm_passes_evidence_and_partial_status_through(self, make_client):
        evidence = [make_graph_fact_dict()]
        coverage = {"incomplete": True, "reasons": ["fanout_limit"], "calls": []}
        result = finished_result(
            status=AgentRunStatus.PARTIAL, graph_evidence=evidence, graph_coverage=coverage, generated_text=None
        )
        client = make_client(run=FakeRun(result=result))
        query_id = client.post(SUBMIT, json=body_of()).json()["query_id"]

        body = poll_until_finished(client=client, query_id=query_id).json()

        assert body["status"] == "partial"
        assert body["generated_text"] is None
        assert "generated_text" in body
        assert body["additional_info"]["graph_evidence"] == evidence
        assert body["additional_info"]["graph_coverage"] == coverage

    def test_a_run_that_ended_with_status_error_is_a_200(self, make_client):
        client = make_client(run=FakeRun(result=finished_result(status=AgentRunStatus.ERROR, generated_text=None)))
        query_id = client.post(SUBMIT, json=body_of()).json()["query_id"]

        response = poll_until_finished(client=client, query_id=query_id)

        assert response.status_code == 200
        assert response.json()["status"] == "error"

    def test_a_failed_run_answers_a_generic_500(self, make_client):
        failure = RuntimeError("connect to db.internal:5432 failed, password=hunter2")  # pragma: allowlist secret
        client = make_client(run=FakeRun(error=failure))
        query_id = client.post(SUBMIT, json=body_of()).json()["query_id"]

        response = poll_until_finished(client=client, query_id=query_id)

        assert_error(response=response, status_code=500, code="internal_error", message="The search failed.")
        assert "db.internal" not in response.text
        assert "hunter2" not in response.text

    def test_a_run_with_invalid_tool_name_answers_generic_500_without_internal_text(self, make_client):
        bad_step = AgentTraceStep(
            step=1,
            tool="secret_internal_tool_xyz",  # type: ignore[arg-type]
            item_count=1,
            incomplete=False,
            duration_ms=5,
        )
        base = finished_result()
        result = AgentRunResult(
            generated_text=base.generated_text,
            results=base.results,
            status=base.status,
            trace=[bad_step],
            budget=base.budget,
        )
        client = make_client(run=FakeRun(result=result))
        query_id = client.post(SUBMIT, json=body_of()).json()["query_id"]

        response = poll_until_finished(client=client, query_id=query_id)

        assert_error(response=response, status_code=500, code="internal_error", message="The search failed.")
        assert "secret_internal_tool_xyz" not in response.text
        assert "validation error" not in response.text.lower()

    @pytest.mark.parametrize(
        ("evidence", "coverage"),
        [
            ([], None),
            (None, {"incomplete": False, "reasons": [], "calls": []}),
        ],
    )
    def test_half_set_graph_fields_raise_validation_error(self, evidence, coverage):
        with pytest.raises(ValueError, match="graph_evidence and graph_coverage"):
            AgentAdditionalInfoResponse(
                agent_trace=[],
                agent_budget=AgentBudgetResponse(
                    llm_calls=1,
                    max_llm_calls=2,
                    tool_calls=1,
                    max_tool_calls=2,
                    input_tokens=10,
                    output_tokens=10,
                    elapsed_ms=100,
                    max_elapsed_ms=1000,
                ),
                graph_evidence=evidence,
                graph_coverage=coverage,
            )

    def test_execution_time_is_the_run_time_in_whole_milliseconds(self, make_client):
        clock = FakeClock()

        class SlowRun(FakeRun):
            async def __call__(self, request: AgentRunRequest) -> AgentRunResult:
                clock.now += 1.2345
                return await super().__call__(request)

        client = make_client(run=SlowRun(), clock=clock)
        query_id = client.post(SUBMIT, json=body_of()).json()["query_id"]

        body = poll_until_finished(client=client, query_id=query_id).json()

        assert body["execution_time"] == 1234

    def test_unknown_expired_and_foreign_ids_share_one_not_found_body(self, make_client, run):
        clock = FakeClock()
        current = {"current": User(username="alice")}
        client = make_client(run=run, clock=clock, user=current)
        expired_id = client.post(SUBMIT, json=body_of()).json()["query_id"]
        poll_until_finished(client=client, query_id=expired_id)
        clock.now += 901
        foreign_id = client.post(SUBMIT, json=body_of()).json()["query_id"]
        poll_until_finished(client=client, query_id=foreign_id)
        current["current"] = User(username="bob")

        unknown = client.get(f"{POLL}/{uuid.uuid4()}")
        expired = client.get(f"{POLL}/{expired_id}")
        foreign = client.get(f"{POLL}/{foreign_id}")

        for response in (unknown, expired, foreign):
            assert_error(response=response, status_code=404, code="not_found", message=GENERIC_NOT_FOUND)
        current["current"] = User(username="alice")
        assert client.get(f"{POLL}/{foreign_id}").status_code == 200

    def test_a_job_is_still_available_900_seconds_after_it_finished(self, make_client, run):
        clock = FakeClock()
        client = make_client(run=run, clock=clock)
        query_id = client.post(SUBMIT, json=body_of()).json()["query_id"]
        poll_until_finished(client=client, query_id=query_id)

        clock.now += 900

        assert client.get(f"{POLL}/{query_id}").status_code == 200

    def test_poll_is_not_refused_while_the_queue_is_full(self, make_client):
        run = FakeRun(hold=True)
        client = make_client(run=run, retrieval={**ENABLED, "async_queue": {"max_depth": 1}})
        query_id = client.post(SUBMIT, json=body_of()).json()["query_id"]
        assert client.post(SUBMIT, json=body_of()).status_code == 503

        known = client.get(f"{POLL}/{query_id}")
        unknown = client.get(f"{POLL}/{uuid.uuid4()}")

        assert known.status_code == 202
        assert unknown.status_code == 404
        run.gate.set()


class TestConcurrency:
    def test_only_max_concurrent_runs_execute_at_once_and_the_rest_stay_pending(self, make_client):
        run = FakeRun(hold=True)
        client = make_client(run=run, retrieval={**ENABLED, "agent": {"enabled": True, "max_concurrent_runs": 2}})
        ids = [client.post(SUBMIT, json=body_of()).json()["query_id"] for _ in range(5)]
        run.wait_for_requests(count=2)
        time.sleep(0.1)

        assert len(run.requests) == 2
        assert all(client.get(f"{POLL}/{query_id}").status_code == 202 for query_id in ids)

        run.gate.set()
        assert all(poll_until_finished(client=client, query_id=query_id).status_code == 200 for query_id in ids)
        assert len(run.requests) == 5
        assert run.peak_active == 2

    def test_default_is_four_runs_at_once(self, make_client):
        run = FakeRun(hold=True)
        client = make_client(run=run)
        for _ in range(6):
            client.post(SUBMIT, json=body_of())
        run.wait_for_requests(count=4)
        time.sleep(0.1)

        assert len(run.requests) == 4
        run.gate.set()


class TestAuthentication:
    @pytest.fixture
    def jwt_secret(self, monkeypatch):
        monkeypatch.setenv("JWT_SECRET_KEY", JWT_SECRET)

    @staticmethod
    def bearer(*, username: str, roles: list[str] | None = None) -> dict[str, str]:
        data = {"username": username, "roles": roles or ["viewer"]}
        token = create_access_token(data, JWTConfig(jwt_secret_key=JWT_SECRET))
        return {"Authorization": f"Bearer {token}"}

    def test_both_routes_refuse_a_missing_token_with_401_and_start_nothing(
        self, make_client, run, auth_enabled, jwt_secret
    ):
        client = make_client(run=run)

        submit = client.post(SUBMIT, json=body_of())
        poll = client.get(f"{POLL}/{uuid.uuid4()}")

        for response in (submit, poll):
            assert response.status_code == 401
            assert response.json()["errors"][0]["code"] == "unauthorized"
        assert run.requests == []

    def test_an_invalid_token_is_refused_with_401(self, make_client, run, auth_enabled, jwt_secret):
        client = make_client(run=run)
        bad_auth = {"Authorization": "Bearer not-a-token"}

        submit = client.post(SUBMIT, json=body_of(), headers=bad_auth)
        poll = client.get(f"{POLL}/{uuid.uuid4()}", headers=bad_auth)

        for response in (submit, poll):
            assert response.status_code == 401
            assert response.json()["errors"][0]["code"] == "unauthorized"
        assert run.requests == []

    def test_a_viewer_token_can_submit_and_poll_and_owns_the_job(self, make_client, run, auth_enabled, jwt_secret):
        client = make_client(run=run)
        alice = self.bearer(username="alice")
        bob = self.bearer(username="bob")

        query_id = client.post(SUBMIT, json=body_of(), headers=alice).json()["query_id"]
        run.wait_for_requests(count=1)

        assert run.requests[0].owner == "alice"
        assert poll_until_finished(client=client, query_id=query_id, headers=alice).status_code == 200
        assert client.get(f"{POLL}/{query_id}", headers=bob).status_code == 404

    @staticmethod
    def sign_in_with_cookie(*, client: TestClient, username: str) -> None:
        """Make the client hold only the session cookie of ``username``, as a browser tab would."""
        token = create_access_token({"username": username, "roles": ["viewer"]}, JWTConfig(jwt_secret_key=JWT_SECRET))
        client.cookies.clear()
        client.cookies.set(DEFAULT_COOKIE_NAME, token)

    def test_a_cookie_submit_without_the_csrf_header_is_403_and_starts_nothing(
        self, make_client, run, auth_enabled, jwt_secret
    ):
        client = make_client(run=run)
        self.sign_in_with_cookie(client=client, username="alice")

        response = client.post(SUBMIT, json=body_of())

        assert response.status_code == 403
        assert response.json()["errors"][0]["code"] == "forbidden"
        assert run.requests == []

    def test_a_cookie_session_submits_with_the_csrf_header_and_polls_without_it(
        self, make_client, run, auth_enabled, jwt_secret
    ):
        client = make_client(run=run)
        self.sign_in_with_cookie(client=client, username="alice")

        submit = client.post(SUBMIT, json=body_of(), headers={"X-Requested-With": "XMLHttpRequest"})
        poll = poll_until_finished(client=client, query_id=submit.json()["query_id"])

        assert submit.status_code == 202
        assert poll.status_code == 200
        assert [request.owner for request in run.requests] == ["alice"]

    def test_a_cookie_session_cannot_poll_the_job_of_another_session(self, make_client, run, auth_enabled, jwt_secret):
        client = make_client(run=run)
        self.sign_in_with_cookie(client=client, username="alice")
        query_id = client.post(SUBMIT, json=body_of(), headers={"X-Requested-With": "XMLHttpRequest"}).json()[
            "query_id"
        ]
        poll_until_finished(client=client, query_id=query_id)

        self.sign_in_with_cookie(client=client, username="bob")
        foreign = client.get(f"{POLL}/{query_id}")
        self.sign_in_with_cookie(client=client, username="alice")
        own = client.get(f"{POLL}/{query_id}")

        assert_error(response=foreign, status_code=404, code="not_found", message=GENERIC_NOT_FOUND)
        assert own.status_code == 200

    def test_a_bearer_token_wins_over_the_session_cookie_of_another_user(
        self, make_client, run, auth_enabled, jwt_secret
    ):
        client = make_client(run=run)
        self.sign_in_with_cookie(client=client, username="bob")

        response = client.post(SUBMIT, json=body_of(), headers=self.bearer(username="alice"))
        run.wait_for_requests(count=1)

        assert response.status_code == 202
        assert run.requests[0].owner == "alice"

    def test_the_reserved_local_principal_is_the_owner_when_authentication_is_disabled(self, make_client, run):
        client = make_client(run=run)

        query_id = client.post(SUBMIT, json=body_of()).json()["query_id"]
        run.wait_for_requests(count=1)

        assert run.requests[0].owner == LOCAL_PRINCIPAL_USERNAME
        assert poll_until_finished(client=client, query_id=query_id).status_code == 200


class TestWiring:
    def test_the_lifespan_builds_the_host_at_startup_and_removes_it_at_shutdown(self, monkeypatch, run):
        monkeypatch.setattr(DocpipeConfigLoader, "_config", {"retrieval": ENABLED})
        app = FastAPI(lifespan=retrieval_agent_lifespan)
        app.state.retrieval_agent_run = run

        with TestClient(app):
            assert app.state.retrieval_agent_host is not None

        assert app.state.retrieval_agent_host is None

    def test_the_real_app_registers_both_routes_and_answers_disabled_by_default(self, monkeypatch):
        monkeypatch.setattr(DocpipeConfigLoader, "_config", {})
        routes = {
            (method, context.path)
            for context in iter_route_contexts(api_main.app.routes)
            for method in context.methods or ()
        }

        assert ("POST", SUBMIT) in routes
        assert ("GET", f"{POLL}/{{query_id}}") in routes
        client = TestClient(api_main.app, raise_server_exceptions=False)
        assert client.post(SUBMIT, json=body_of()).json()["errors"][0]["code"] == "retrieval_disabled"
        assert client.get(f"{POLL}/{uuid.uuid4()}").json()["errors"][0]["code"] == "retrieval_disabled"

    def test_the_real_lifespan_starts_and_stops_the_agent_host(self, monkeypatch, mocker, tmp_path):
        mocker.patch.object(api_main, "get_default_factory")
        mocker.patch.object(api_main, "_start_bff", return_value=(None, ""))
        mocker.patch("docpipe.integrations.secrets.vault_initializer.initialize_secret_providers")
        mocker.patch("docpipe.utils.infrastructure.filesystem.get_data_path", return_value=str(tmp_path))
        monkeypatch.delenv("BFF_URL", raising=False)
        monkeypatch.delenv("DOCPIPE_EVENT_STREAMING_ENABLED", raising=False)
        monkeypatch.setattr(DocpipeConfigLoader, "_config", {"retrieval": ENABLED})
        app = FastAPI(lifespan=api_main.lifespan)
        app.state.retrieval_agent_run = FakeRun()

        with TestClient(app):
            assert app.state.retrieval_agent_host is not None

        assert app.state.retrieval_agent_host is None


class TestLibraryLookup:
    @staticmethod
    def service_raising(*, status_code: int) -> Mock:
        service = Mock(spec=DocumentLibraryService)
        service.get_library.side_effect = DocpipeException("failed", status_code=status_code)
        return service

    def test_an_existing_library_exists(self):
        assert get_library_exists(Mock(spec=DocumentLibraryService))("any") is True

    @pytest.mark.parametrize("status_code", [404, 400])
    def test_a_missing_or_blank_library_id_does_not_exist(self, status_code):
        assert get_library_exists(self.service_raising(status_code=status_code))("any") is False

    def test_a_storage_failure_is_not_taken_for_a_missing_library(self):
        with pytest.raises(DocpipeException):
            get_library_exists(self.service_raising(status_code=500))("any")
