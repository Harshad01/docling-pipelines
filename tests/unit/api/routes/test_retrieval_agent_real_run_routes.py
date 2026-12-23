# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The agent routes with the real run callback: factory, loop, vector adapter, queue and DTOs.

Only the outside world is faked: the chat model, the embedding model, the OpenSearch client and the
derivative resolver. Nothing leaves the process.
"""

import json
import time
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException as StarletteHTTPException

from docpipe.api import retrieval_agent_wiring
from docpipe.api.auth.dependencies import LOCAL_PRINCIPAL_USERNAME
from docpipe.api.middleware.error_handler import (
    docpipe_exception_handler,
    generic_exception_handler,
    http_exception_handler,
    validation_exception_handler,
)
from docpipe.api.routes.retrieval_agent import get_library_exists, retrieval_agent_lifespan, retrieval_agent_router
from docpipe.core.adapters.llm_adapter_factory import LLMAdapterFactory
from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.retrieval.agent.table_tools import TABLE_TOOL_NAMES
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader
from tests.unit.core.retrieval.agent.fake_llm import ScriptedLLM, asks, call, says
from tests.unit.core.retrieval.application.table_fakes import FakeTableStore, grid, library
from tests.unit.core.retrieval.vector_fakes import FakeResolver, derivative, vector_store

SUBMIT = "/v2/retrieval/agent/search"
POLL = "/v2/retrieval/agent/search/result"
OPENSEARCH_CLIENT = "docpipe.core.retrieval.adapters.opensearch_vector_search.OpenSearch"
PASSWORD = "pw-never-shown"  # pragma: allowlist secret
QUESTION = "Who supplies Northwind?"

RETRIEVAL = {
    "enabled": True,
    "default_limit": 5,
    "agent": {"enabled": True},
    "llm": {"provider": "litellm", "model_id": "chat-1"},
    "vector_stores": {"opensearch": {"host": "search.internal", "port": 9200, "password": PASSWORD}},
    "embeddings": {"default_provider": "litellm", "allowed_models": {"litellm": ["embed-1"]}},
}


def row(document_id: str, score: float, text: str) -> dict:
    return {"_source": {"document_id": document_id, "text": text}, "_score": score}


class Backend:
    """The faked outside world of one test, with a record of what reached it."""

    def __init__(self, *, llm: ScriptedLLM, rows: list[dict]) -> None:
        self.llm = llm
        self.opensearch = MagicMock()
        self.opensearch.search.return_value = {"hits": {"hits": rows}}


@pytest.fixture
def make_client(monkeypatch):
    clients: list[TestClient] = []

    def make(
        *, llm: ScriptedLLM, rows=(), derivatives=None, retrieval=RETRIEVAL, tables=None
    ) -> tuple[TestClient, Backend]:
        backend = Backend(llm=llm, rows=list(rows))
        DocpipeConfigLoader._config = {"retrieval": retrieval}
        monkeypatch.setattr(LLMAdapterFactory, "create_inference_adapter", MagicMock(return_value=llm))
        embedding = MagicMock()
        embedding.generate_embeddings.return_value = [0.1, 0.2, 0.3, 0.4]
        monkeypatch.setattr(LLMAdapterFactory, "create_embedding_adapter", MagicMock(return_value=embedding))
        monkeypatch.setattr(OPENSEARCH_CLIENT, MagicMock(return_value=backend.opensearch))
        resolver = FakeResolver(*(derivatives or [derivative(vector_store(), set_id="set-1")]))
        monkeypatch.setattr(retrieval_agent_wiring, "_derivative_resolver", lambda: resolver)
        monkeypatch.setattr(retrieval_agent_wiring, "_source_reader", lambda: tables or FakeTableStore())

        app = FastAPI(lifespan=retrieval_agent_lifespan)
        app.state.retrieval_agent_run = retrieval_agent_wiring.build_retrieval_agent_run()
        app.include_router(retrieval_agent_router)
        app.add_exception_handler(StarletteHTTPException, http_exception_handler)
        app.add_exception_handler(RequestValidationError, validation_exception_handler)
        app.add_exception_handler(DocpipeException, docpipe_exception_handler)
        app.add_exception_handler(Exception, generic_exception_handler)
        app.dependency_overrides[get_library_exists] = lambda: lambda library_id: library_id == "lib-1"
        client = TestClient(app, raise_server_exceptions=False)
        client.__enter__()
        clients.append(client)
        return client, backend

    yield make
    for client in clients:
        client.__exit__(None, None, None)
    DocpipeConfigLoader.reset()


def submit_and_poll(client: TestClient, *, query: str = QUESTION):
    submitted = client.post(SUBMIT, json={"document_library_id": "lib-1", "query": query})
    assert submitted.status_code == 202
    query_id = submitted.json()["query_id"]
    deadline = time.monotonic() + 10
    while True:
        response = client.get(f"{POLL}/{query_id}")
        if response.status_code != 202:
            return query_id, response
        assert time.monotonic() < deadline, "the run did not finish"
        time.sleep(0.01)


def search_then(answer: str) -> ScriptedLLM:
    return ScriptedLLM(asks(call("vector_search", arguments={"query": "supplier of Northwind"})), says(answer))


class TestBaselineArm:
    def test_a_question_is_answered_from_vector_hits_with_the_pinned_terminal_body(self, make_client):
        llm = search_then("Acme supplies Northwind [doc:doc-1].")
        client, backend = make_client(
            llm=llm, rows=[row("doc-1", 0.9, "Acme supplies Northwind."), row("doc-2", 0.4, "Other.")]
        )

        query_id, response = submit_and_poll(client)

        assert response.status_code == 200
        body = response.json()
        assert set(body) == {"request_id", "generated_text", "results", "status", "execution_time", "additional_info"}
        assert body["request_id"] == query_id
        assert (body["generated_text"], body["status"]) == ("Acme supplies Northwind [doc:doc-1].", "success")
        assert isinstance(body["execution_time"], int)
        assert body["results"] == [
            {
                "source": "vector",
                "data": [
                    {"document_id": "doc-1", "text": "Acme supplies Northwind.", "score": 0.9},
                    {"document_id": "doc-2", "text": "Other.", "score": 0.4},
                ],
                "metadata": {"document_set_id": "set-1"},
            }
        ]
        assert backend.opensearch.search.call_args.kwargs["index"] == "index-1"

    def test_the_baseline_arm_omits_the_graph_keys_and_always_has_trace_and_budget(self, make_client):
        client, _ = make_client(llm=search_then("Done."), rows=[row("doc-1", 0.9, "text")])

        _, response = submit_and_poll(client)

        info = response.json()["additional_info"]
        assert set(info) == {"agent_trace", "agent_budget"}
        assert info["agent_trace"] == [
            {
                "step": 1,
                "tool": "vector_search",
                "item_count": 1,
                "incomplete": False,
                "duration_ms": info["agent_trace"][0]["duration_ms"],
            }
        ]
        assert info["agent_budget"] == {
            "llm_calls": 2,
            "max_llm_calls": 16,
            "tool_calls": 1,
            "max_tool_calls": 24,
            "input_tokens": 20,
            "output_tokens": 7,
            "elapsed_ms": info["agent_budget"]["elapsed_ms"],
            "max_elapsed_ms": 120000,
        }

    def test_the_model_is_offered_the_baseline_and_the_table_tools(self, make_client):
        llm = search_then("Done.")
        client, _ = make_client(llm=llm, rows=[row("doc-1", 0.9, "text")])

        submit_and_poll(client)

        assert [tool["function"]["name"] for tool in llm.requests[0]["tools"]] == [
            "describe_library",
            "vector_search",
            "list_documents",
            *TABLE_TOOL_NAMES,
        ]

    def test_a_run_that_used_every_table_tool_can_be_polled(self, make_client):
        prices = FakeTableStore()
        prices.put("doc-1", grid(header=["Item", "Price"], rows=[["Chair", "40"], ["Table", "95"]]))
        layouts = library(store=prices).list_layouts(deadline=CallDeadline.start())
        table_id = layouts.items[1]["table_id"]
        maximum = {"table_id": table_id, "column": "Price", "operation": "maximum"}
        llm = ScriptedLLM(
            asks(call("list_tables")),
            asks(call("read_table_rows", arguments={"table_id": table_id})),
            asks(call("calculate_table_column", arguments=maximum)),
            says("The table costs most, 95 [doc:doc-1]."),
        )
        client, _ = make_client(llm=llm, tables=prices)

        _, response = submit_and_poll(client)

        assert response.status_code == 200
        body = response.json()
        assert (body["generated_text"], body["status"]) == ("The table costs most, 95 [doc:doc-1].", "success")
        assert [step["tool"] for step in body["additional_info"]["agent_trace"]] == list(TABLE_TOOL_NAMES)

    def test_a_run_that_listed_the_documents_can_be_polled(self, make_client):
        documents = FakeTableStore()
        documents.put("doc-1", card={"kind": "Lease", "title": "Clinic lease"})
        llm = ScriptedLLM(asks(call("list_documents", arguments={"kind": "lease"})), says("There is one lease."))
        client, _ = make_client(llm=llm, tables=documents)

        _, response = submit_and_poll(client)

        assert response.status_code == 200
        body = response.json()
        assert (body["generated_text"], body["status"]) == ("There is one lease.", "success")
        assert [step["tool"] for step in body["additional_info"]["agent_trace"]] == ["list_documents"]

    def test_the_caller_name_reaches_a_protected_store_as_the_filter_and_the_local_principal_matches_nothing(
        self, make_client
    ):
        protected = [derivative(vector_store(), set_id="set-1", protected=True)]
        client, backend = make_client(llm=search_then("Done."), rows=[], derivatives=protected)

        submit_and_poll(client)

        knn = backend.opensearch.search.call_args.kwargs["body"]["query"]["knn"]["vector_embeddings"]
        assert knn["filter"] == {"bool": {"must_not": [{"match_all": {}}]}}
        assert LOCAL_PRINCIPAL_USERNAME not in json.dumps(knn["filter"])

    def test_an_invented_citation_is_removed_and_the_status_is_partial(self, make_client):
        client, _ = make_client(
            llm=search_then("Acme [doc:doc-1] and Zeta [doc:doc-404]."), rows=[row("doc-1", 0.9, "text")]
        )

        _, response = submit_and_poll(client)

        assert (response.json()["generated_text"], response.json()["status"]) == (
            "Acme [doc:doc-1] and Zeta.",
            "partial",
        )

    def test_an_unreachable_store_is_partial_and_names_nothing(self, make_client):
        client, backend = make_client(llm=search_then("I could not search."))
        backend.opensearch.search.side_effect = RuntimeError(f"cannot reach search.internal with {PASSWORD}")

        _, response = submit_and_poll(client)

        body = response.json()
        assert (body["status"], body["results"]) == ("partial", [])
        assert body["additional_info"]["agent_trace"][0]["incomplete"] is True
        assert PASSWORD not in response.text and "search.internal" not in response.text

    def test_a_failed_model_call_is_an_error_status_not_a_server_error(self, make_client):
        client, _ = make_client(llm=ScriptedLLM(RuntimeError("model host down")))

        _, response = submit_and_poll(client)

        body = response.json()
        assert (response.status_code, body["status"], body["generated_text"]) == (200, "error", None)
        assert "model host down" not in response.text

    def test_the_public_trace_and_response_hold_no_arguments_or_connection_values(self, make_client):
        client, _ = make_client(llm=search_then("Done."), rows=[row("doc-1", 0.9, "text")])

        _, response = submit_and_poll(client)

        trace = json.dumps(response.json()["additional_info"])
        assert "supplier of Northwind" not in trace and QUESTION not in trace
        assert PASSWORD not in response.text and "search.internal" not in response.text


class TestHostState:
    def test_the_routes_answer_retrieval_disabled_when_the_agent_has_no_model(self, make_client):
        client, _ = make_client(llm=ScriptedLLM(), retrieval={**RETRIEVAL, "llm": {}})

        response = client.post(SUBMIT, json={"document_library_id": "lib-1", "query": QUESTION})

        assert (response.status_code, response.json()["errors"][0]["code"]) == (503, "retrieval_disabled")

    def test_the_configured_budgets_reach_the_terminal_body(self, make_client):
        retrieval = {
            **RETRIEVAL,
            "agent": {"enabled": True, "max_llm_calls": 3, "max_tool_calls": 2, "max_elapsed_ms": 90_000},
        }
        client, _ = make_client(llm=search_then("Done."), rows=[row("doc-1", 0.9, "text")], retrieval=retrieval)

        _, response = submit_and_poll(client)

        budget = response.json()["additional_info"]["agent_budget"]
        assert (budget["max_llm_calls"], budget["max_tool_calls"], budget["max_elapsed_ms"]) == (3, 2, 90_000)
