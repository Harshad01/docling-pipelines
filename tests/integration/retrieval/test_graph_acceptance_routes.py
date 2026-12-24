# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The interim agent routes with the real graph arm: submit, poll and the statuses around them.

Everything between the HTTP client and the graph databases is production code: the routes, the job queue, the
wiring that builds the graph arm from ``retrieval`` config, the agent loop, the five tools, the DuckDB source
reader and the real graph readers. Only the chat model is scripted. The route contract itself is pinned in
``tests/unit/api``; these tests prove that the graph fields and the access rules survive the whole path.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Iterator
from functools import partial
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException as StarletteHTTPException

from docpipe.api import retrieval_agent_wiring
from docpipe.api.auth.dependencies import LOCAL_PRINCIPAL_USERNAME
from docpipe.api.auth.jwt_handler import JWTConfig, create_access_token
from docpipe.api.middleware.error_handler import (
    docpipe_exception_handler,
    generic_exception_handler,
    http_exception_handler,
    validation_exception_handler,
)
from docpipe.api.routes import retrieval_agent
from docpipe.api.routes.retrieval_agent import get_library_exists, retrieval_agent_lifespan, retrieval_agent_router
from docpipe.core.adapters.llm_adapter_factory import LLMAdapterFactory
from docpipe.core.retrieval.agent.table_tools import TABLE_TOOL_NAMES
from docpipe.core.retrieval.application.job_queue import SearchJobQueue
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader
from tests.integration.retrieval.acceptance_corpus import World
from tests.integration.retrieval.graph_world import CALLER, EMBEDDINGS, STRANGER
from tests.unit.api.routes.test_retrieval_agent_routes import (
    GENERIC_NOT_FOUND,
    JWT_SECRET,
    POLL,
    SUBMIT,
    assert_error,
)
from tests.unit.core.retrieval.agent.fake_llm import Gate, ScriptedLLM, asks, call, looks_then, says
from tests.unit.core.retrieval.agent.test_graph_arm_run import HandleAwareLLM
from tests.unit.core.retrieval.fake_clock import FakeClock

OPEN_ANSWER = "Acme supplies Northwind [doc:open-1] [chunk:open-1:0]."
TERMINAL_KEYS = {"request_id", "generated_text", "results", "status", "execution_time", "additional_info"}


def read_documents(*documents: str, answer: str, runs: int = 1) -> HandleAwareLLM:
    """For each run: describe the library, read the facts of the named documents, then answer."""
    reads = [
        call("get_facts", arguments={"graph_id": "GRAPH", "document_id": document}, call_id=f"read-{document}")
        for document in documents
    ]
    one_run = [asks(call("describe_library", call_id="describe")), asks(*reads), says(answer)]
    return HandleAwareLLM(*(reply for _ in range(runs) for reply in one_run))


def bearer(*, username: str) -> dict[str, str]:
    token = create_access_token({"username": username, "roles": ["viewer"]}, JWTConfig(jwt_secret_key=JWT_SECRET))
    return {"Authorization": f"Bearer {token}"}


def evidence_facts(body: dict[str, Any]) -> set[str]:
    return {fact["fact_id"] for fact in body["additional_info"]["graph_evidence"]}


@pytest.fixture
def world(build_world: Callable[..., World]) -> World:
    return build_world("open", "protected")


@pytest.fixture
def library_id(world: World) -> str:
    return world.library("open", "protected")


@pytest.fixture
def jwt_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET_KEY", JWT_SECRET)


@pytest.fixture
def make_client(monkeypatch: pytest.MonkeyPatch, world: World, library_id: str) -> Iterator[Callable[..., TestClient]]:
    clients: list[TestClient] = []

    def make(
        *,
        llm: ScriptedLLM,
        graph_tools: bool = True,
        queue: dict[str, Any] | None = None,
        clock: FakeClock | None = None,
        unusable_source_store: bool = False,
    ) -> TestClient:
        retrieval_config = {
            "enabled": True,
            "default_limit": 5,
            "agent": {"enabled": True, "graph_tools": graph_tools},
            "async_queue": queue or {},
            "llm": {"provider": "litellm", "model_id": "chat-1"},
            "embeddings": {"default_provider": "litellm", **EMBEDDINGS},
            "graph_stores": world.graph_stores,
        }
        monkeypatch.setattr(DocpipeConfigLoader, "_config", {"retrieval": retrieval_config})
        monkeypatch.setattr(LLMAdapterFactory, "create_inference_adapter", lambda *_, **__: llm)
        monkeypatch.setattr(retrieval_agent_wiring, "_derivative_resolver", lambda: world.read.resolver)
        monkeypatch.setattr(
            retrieval_agent_wiring,
            "_source_reader",
            _refused_source_store if unusable_source_store else lambda: world.read.source,
        )
        if clock is not None:
            monkeypatch.setattr(retrieval_agent, "SearchJobQueue", partial(SearchJobQueue, clock=clock))

        app = FastAPI(lifespan=retrieval_agent_lifespan)
        app.state.retrieval_agent_run = retrieval_agent_wiring.build_retrieval_agent_run()
        app.include_router(retrieval_agent_router)
        app.add_exception_handler(StarletteHTTPException, http_exception_handler)
        app.add_exception_handler(RequestValidationError, validation_exception_handler)
        app.add_exception_handler(DocpipeException, docpipe_exception_handler)
        app.add_exception_handler(Exception, generic_exception_handler)
        app.dependency_overrides[get_library_exists] = lambda: lambda requested: requested == library_id
        client = TestClient(app, raise_server_exceptions=False)
        client.__enter__()
        clients.append(client)
        return client

    yield make
    for client in clients:
        client.__exit__(None, None, None)


def _refused_source_store() -> None:
    raise ValueError("graph tools need the DuckDB document set store")


def submit(client: TestClient, *, library: str, headers: dict | None = None) -> str:
    response = client.post(
        SUBMIT, json={"document_library_id": library, "query": "Who deals with Northwind?"}, headers=headers
    )
    assert response.status_code == 202, response.text
    return response.json()["query_id"]


def poll_until_finished(client: TestClient, *, query_id: str, headers: dict | None = None):
    deadline = time.monotonic() + 20
    while True:
        response = client.get(f"{POLL}/{query_id}", headers=headers)
        if response.status_code != 202:
            return response
        assert time.monotonic() < deadline, "the run did not finish"
        time.sleep(0.02)


def run_to_the_end(client: TestClient, *, library: str, headers: dict | None = None):
    return poll_until_finished(client, query_id=submit(client, library=library, headers=headers), headers=headers)


class TestTerminalBody:
    def test_the_graph_arm_delivers_typed_evidence_and_coverage_after_submit_and_poll(
        self, make_client, library_id, world
    ):
        client = make_client(llm=read_documents("open-1", answer=OPEN_ANSWER))

        query_id = submit(client, library=library_id)
        response = poll_until_finished(client, query_id=query_id)

        assert response.status_code == 200
        body = response.json()
        assert set(body) == TERMINAL_KEYS
        # The library holds no vector store, so describe_library reports its vector side as incomplete and the
        # run is partial although the graph coverage below is complete.
        assert (body["request_id"], body["status"], body["generated_text"]) == (query_id, "partial", OPEN_ANSWER)
        assert isinstance(body["execution_time"], int)
        info = body["additional_info"]
        assert set(info) == {"agent_trace", "agent_budget", "graph_evidence", "graph_coverage"}
        assert [step["tool"] for step in info["agent_trace"]] == ["describe_library", "get_facts"]
        assert evidence_facts(body) == {"open-fact"}
        assert info["graph_coverage"]["incomplete"] is False
        assert info["graph_coverage"]["reasons"] == []
        assert [entry["tool"] for entry in info["graph_coverage"]["calls"]] == ["get_facts"]
        for fact in info["graph_evidence"]:
            for entry in fact["evidence"]:
                stored = world.read.attachment_chunk(
                    document_set_id=world.set_ids["open"],
                    document_id=entry["document_id"],
                    sequence=entry["chunk_sequence_number"],
                )
                assert entry["source_text"] == stored["chunk"]

    def test_the_baseline_arm_over_the_same_library_has_neither_graph_key(self, make_client, library_id):
        llm = looks_then("No evidence.")
        client = make_client(llm=llm, graph_tools=False)

        response = run_to_the_end(client, library=library_id)

        assert response.status_code == 200
        assert set(response.json()["additional_info"]) == {"agent_trace", "agent_budget"}
        assert "graph_evidence" not in response.text and "graph_coverage" not in response.text
        assert [tool["function"]["name"] for tool in llm.requests[0]["tools"]] == [
            "describe_library",
            "vector_search",
            "list_documents",
            *TABLE_TOOL_NAMES,
        ]

    def test_the_graph_arm_offers_the_five_graph_tools_beside_the_baseline_ones(self, make_client, library_id):
        llm = read_documents("open-1", answer=OPEN_ANSWER)
        client = make_client(llm=llm)

        run_to_the_end(client, library=library_id)

        assert [tool["function"]["name"] for tool in llm.requests[0]["tools"]] == [
            "describe_library",
            "vector_search",
            "list_documents",
            *TABLE_TOOL_NAMES,
            "find_entities",
            "expand_entity",
            "find_path",
            "get_facts",
            "get_chunk_context",
        ]


class TestCallerAccess:
    def test_without_authentication_the_run_is_the_reserved_local_principal_who_reads_open_documents_only(
        self, make_client, library_id
    ):
        client = make_client(llm=read_documents("open-1", "prot-ok", answer=OPEN_ANSWER))

        response = run_to_the_end(client, library=library_id)

        body = response.json()
        assert evidence_facts(body) == {"open-fact"}
        coverage = body["additional_info"]["graph_coverage"]
        assert coverage["incomplete"] is True
        assert "unavailable" in coverage["reasons"]
        assert "ok-fact" not in response.text
        assert LOCAL_PRINCIPAL_USERNAME not in response.text

    def test_a_token_user_who_is_on_the_allow_list_reads_the_protected_document_too(
        self, make_client, library_id, auth_enabled, jwt_secret
    ):
        answer = "Northwind ships through Harbor [doc:prot-ok] [chunk:prot-ok:0]."
        client = make_client(llm=read_documents("open-1", "prot-ok", answer=answer))

        response = run_to_the_end(client, library=library_id, headers=bearer(username=CALLER))

        body = response.json()
        assert response.status_code == 200
        assert evidence_facts(body) == {"open-fact", "ok-fact", "ok-fact-2"}
        assert body["generated_text"] == answer
        assert body["additional_info"]["graph_coverage"]["incomplete"] is False

    def test_a_token_user_who_is_not_on_the_allow_list_gets_the_open_evidence_and_nothing_else(
        self, make_client, library_id, auth_enabled, jwt_secret
    ):
        client = make_client(llm=read_documents("open-1", "prot-ok", "prot-denied", answer=OPEN_ANSWER))

        response = run_to_the_end(client, library=library_id, headers=bearer(username="outsider"))

        body = response.json()
        assert evidence_facts(body) == {"open-fact"}
        assert body["additional_info"]["graph_coverage"]["incomplete"] is True
        assert "Obsidian" not in response.text and "Harbor" not in response.text

    def test_access_follows_the_name_in_the_token(self, make_client, library_id, auth_enabled, jwt_secret):
        client = make_client(llm=read_documents("prot-denied", answer="Obsidian Bank finances Northwind."))

        response = run_to_the_end(client, library=library_id, headers=bearer(username=STRANGER))

        assert evidence_facts(response.json()) == {"denied-fact"}


class TestStatuses:
    def test_a_graph_arm_that_cannot_be_built_keeps_both_routes_on_retrieval_disabled(self, make_client, library_id):
        client = make_client(llm=ScriptedLLM(), unusable_source_store=True)

        submitted = client.post(SUBMIT, json={"document_library_id": library_id, "query": "Who?"})
        polled = client.get(f"{POLL}/{uuid.uuid4()}")

        for response in (submitted, polled):
            assert_error(
                response=response, status_code=503, code="retrieval_disabled", message="Retrieval is not available."
            )

    def test_a_full_queue_refuses_the_next_submit_while_the_graph_run_still_finishes(self, make_client, library_id):
        gate = Gate()
        llm = read_documents("open-1", answer=OPEN_ANSWER)
        llm.on_call = gate
        client = make_client(llm=llm, queue={"max_depth": 1})
        query_id = submit(client, library=library_id)
        assert gate.entered.wait(timeout=10)

        refused = client.post(SUBMIT, json={"document_library_id": library_id, "query": "Who?"})
        running = client.get(f"{POLL}/{query_id}")

        assert_error(
            response=refused, status_code=503, code="queue_full", message="The service is busy, try again later."
        )
        assert (running.status_code, running.json()) == (202, {"query_id": query_id, "status": "pending"})
        gate.open.set()
        finished = poll_until_finished(client, query_id=query_id)
        assert finished.status_code == 200
        assert evidence_facts(finished.json()) == {"open-fact"}

    def test_an_unknown_library_is_the_generic_not_found(self, make_client):
        client = make_client(llm=ScriptedLLM())

        response = client.post(SUBMIT, json={"document_library_id": "no-such-library", "query": "Who?"})

        assert_error(response=response, status_code=404, code="not_found", message=GENERIC_NOT_FOUND)

    def test_unknown_foreign_and_expired_ids_share_one_not_found_body(
        self, make_client, library_id, auth_enabled, jwt_secret
    ):
        clock = FakeClock()
        client = make_client(llm=read_documents("open-1", answer=OPEN_ANSWER, runs=2), clock=clock)
        alice, bob = bearer(username="alice"), bearer(username="bob")
        expired_id = submit(client, library=library_id, headers=alice)
        poll_until_finished(client, query_id=expired_id, headers=alice)
        clock.now += 901
        foreign_id = submit(client, library=library_id, headers=alice)
        poll_until_finished(client, query_id=foreign_id, headers=alice)

        unknown = client.get(f"{POLL}/{uuid.uuid4()}", headers=alice)
        expired = client.get(f"{POLL}/{expired_id}", headers=alice)
        foreign = client.get(f"{POLL}/{foreign_id}", headers=bob)

        for response in (unknown, expired, foreign):
            assert_error(response=response, status_code=404, code="not_found", message=GENERIC_NOT_FOUND)
        owner_reads = client.get(f"{POLL}/{foreign_id}", headers=alice)
        assert owner_reads.status_code == 200
        assert evidence_facts(owner_reads.json()) == {"open-fact"}
