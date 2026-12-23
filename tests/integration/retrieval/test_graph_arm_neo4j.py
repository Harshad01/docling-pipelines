# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The graph arm over a live Neo4j: real reader, real evidence proof, scripted model and fake source store.

Runs only when KG_TEST_NEO4J_URI, KG_TEST_NEO4J_USER and KG_TEST_NEO4J_PASSWORD point at a test server and the
neo4j driver is installed. Each run writes into its own namespace and removes it afterwards.
"""

from __future__ import annotations

import asyncio
import os
from dataclasses import replace
from uuid import uuid4

import pytest

from docpipe.core.operators.graph.application.context_scoring import ContextScorer
from docpipe.core.operators.graph.application.publisher import DocumentPublisher
from docpipe.core.operators.graph.domain.models import StageTimers
from docpipe.core.retrieval.agent.agent_runner import RetrievalAgentRunner
from docpipe.core.retrieval.agent.graph_extension import GraphExtension
from docpipe.core.retrieval.application.graph_connections import GraphConnectionMap
from docpipe.core.retrieval.application.graph_target_resolution import GraphTargetResolver
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.agent_run import AgentRunRequest, AgentRunStatus
from docpipe.core.retrieval.domain.embedding_allowlist import EmbeddingAllowlist
from docpipe.core.retrieval.factories.graph_reader_factory import open_graph_reader
from tests.unit.core.operators.graph.domain.identity_fixtures import identity_documents
from tests.unit.core.retrieval.agent.fake_llm import asks, call, limits, says
from tests.unit.core.retrieval.agent.test_graph_arm_run import HandleAwareLLM
from tests.unit.core.retrieval.application.fakes import LOCAL_PRINCIPAL, FakeDocument, FakeSourceStore
from tests.unit.core.retrieval.application.graph_run_fakes import FixedResolver, derivative, graph_store
from tests.unit.core.retrieval.vector_fakes import (
    FakeEmbedder,
    FakeResolver,
    FakeSearcher,
    allowlist,
    connections,
    vector_store,
)
from tests.unit.core.retrieval.vector_fakes import derivative as vector_derivative
from tests.unit.operators.storage.graph_store.conftest import NEO4J_ENV
from tests.unit.operators.storage.graph_store.graph_documents import KeywordEmbedder

REASON = "No Neo4j test server configured (KG_TEST_NEO4J_URI, KG_TEST_NEO4J_USER, KG_TEST_NEO4J_PASSWORD)"
pytestmark = pytest.mark.skipif(not all(os.environ.get(name) for name in NEO4J_ENV), reason=REASON)

LIBRARY = "library-live"
CALLER = "reader"
# The identity fixtures use a short envelope; the read side requires all three diagnostic arrays.
ENVELOPE = (
    '{"literals":{},"time":null,"diagnostics":{"rejected_roles":[],"value_checks":[],"conflicting_proposals":[]}}'
)


def shipment_document():
    document = identity_documents()[0]
    return replace(document, facts=tuple(replace(fact, attributes_json=ENVELOPE) for fact in document.facts))


@pytest.fixture
def seeded_namespace():
    pytest.importorskip("neo4j", reason="The neo4j driver is not installed")
    from neo4j import GraphDatabase

    from docpipe.core.operators.graph.adapters.neo4j.adapter import Neo4jGraphStore

    uri, username, password = (os.environ[name] for name in NEO4J_ENV)
    database = os.environ.get("KG_TEST_NEO4J_DATABASE", "neo4j")
    namespace = f"arm-{uuid4().hex}"
    store = Neo4jGraphStore(uri=uri, username=username, password=password, database=database, namespace=namespace)
    publisher = DocumentPublisher(
        store=store, scorer=ContextScorer(embedder=KeywordEmbedder(["Acme"]), merge_above=0.9)
    )
    publisher.publish(document=shipment_document(), timers=StageTimers())
    yield namespace
    store.close()
    with GraphDatabase.driver(uri, auth=(username, password)) as driver:
        driver.execute_query("MATCH (n) WHERE n.namespace = $ns DETACH DELETE n", ns=namespace, database_=database)


def test_a_cited_graph_answer_over_a_live_neo4j_carries_proved_evidence(seeded_namespace):
    document = shipment_document()
    chunks = ["unused"] * 12
    chunks[3], chunks[11] = "Shipping record", "Acme ships steel freight to Vendor A."
    source = FakeSourceStore()
    source.add(
        set_id="set-live",
        document_id=document.document_id,
        document=FakeDocument(document.source_revision.removeprefix("content:"), users=None, chunks=tuple(chunks)),
    )
    uri, username, password = (os.environ[name] for name in NEO4J_ENV)
    server = {
        "neo4j": {
            "default": {
                "uri": uri,
                "username": username,
                "password": password,
                "database": os.environ.get("KG_TEST_NEO4J_DATABASE", "neo4j"),
            }
        }
    }
    resolver = GraphTargetResolver(
        resolver=FixedResolver(derivative("set-live", graph_store(namespace=seeded_namespace))),
        membership=source,
        connections=GraphConnectionMap(graph_stores=server),
        allowlist=EmbeddingAllowlist(),
        reserved_principals=frozenset({LOCAL_PRINCIPAL}),
    )
    extension = GraphExtension.create(
        resolver=resolver,
        open_reader=open_graph_reader,
        source_reader=source,
        reserved_principals=frozenset({LOCAL_PRINCIPAL}),
        max_evidence_chars=30_000,
        max_result_chars=8_000,
    )
    retriever = VectorRetriever(
        resolver=FakeResolver(vector_derivative(vector_store(), set_id="set-live")),
        connections=connections(),
        allowlist=allowlist(),
        embedder=FakeEmbedder(),
        searchers={"opensearch": FakeSearcher(hits={"index-1": []})},
    )
    chunk = {"document_id": document.document_id, "chunk_sequence_number": 11}
    llm = HandleAwareLLM(
        asks(call("describe_library", call_id="1")),
        asks(call("get_chunk_context", arguments={"graph_id": "GRAPH", "chunks": [chunk]}, call_id="2")),
        says(f"Acme ships to Vendor A [doc:{document.document_id}] [chunk:{document.document_id}:11]."),
    )
    request = AgentRunRequest(owner=CALLER, document_library_id=LIBRARY, query="Who ships to Vendor A?", limit=2)

    result = asyncio.run(
        RetrievalAgentRunner(llm=llm, retriever=retriever, limits=limits(), extension=extension)(request)
    )

    assert result.status == AgentRunStatus.SUCCESS
    (fact,) = result.graph_evidence
    assert fact["fact_id"] == "vendor-shipment"
    assert fact["evidence"][0]["chunk_sequence_number"] == 11
    assert fact["evidence"][0]["source_text"] == "Acme ships steel freight to Vendor A."
    assert result.graph_coverage["incomplete"] is False
    assert result.graph_coverage["calls"][0]["tool"] == "get_chunk_context"
