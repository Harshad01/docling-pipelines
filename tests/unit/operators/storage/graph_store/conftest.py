# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Fixtures for the graph_store tests: a store per backend and a publisher wired to a keyword embedder."""

import os
import uuid
from collections.abc import Callable, Iterator

import pytest

from docpipe.core.operators.graph.application.context_scoring import ContextScorer
from docpipe.core.operators.graph.application.document_reader import read_document
from docpipe.core.operators.graph.application.publisher import DocumentPublisher
from docpipe.core.operators.graph.domain.models import PublishCounts, StageTimers
from docpipe.core.operators.graph.domain.ports.graph_store import GraphStorePort
from tests.unit.operators.storage.graph_store.graph_documents import KeywordEmbedder, table_of

NEO4J_ENV = ("KG_TEST_NEO4J_URI", "KG_TEST_NEO4J_USER", "KG_TEST_NEO4J_PASSWORD")


@pytest.fixture(params=["file", "neo4j"])
def make_store(request, tmp_path) -> Iterator[Callable[..., GraphStorePort]]:
    """Return a factory `make_store(namespace)` for one backend. Neo4j runs only when a test server is configured."""
    created: list[GraphStorePort] = []
    namespaces: list[str] = []

    if request.param == "neo4j":
        if not all(os.environ.get(name) for name in NEO4J_ENV):
            pytest.skip("No Neo4j test server configured (KG_TEST_NEO4J_URI, _USER, _PASSWORD)")
        pytest.importorskip("neo4j")
        from docpipe.core.operators.graph.adapters.neo4j.adapter import Neo4jGraphStore

        def build(namespace: str | None = None) -> GraphStorePort:
            namespace = namespace or f"ns-{uuid.uuid4().hex}"
            namespaces.append(namespace)
            store = Neo4jGraphStore(
                uri=os.environ["KG_TEST_NEO4J_URI"],
                username=os.environ["KG_TEST_NEO4J_USER"],
                password=os.environ["KG_TEST_NEO4J_PASSWORD"],
                database=os.environ.get("KG_TEST_NEO4J_DATABASE", "neo4j"),
                namespace=namespace,
            )
            created.append(store)
            return store
    else:
        from docpipe.core.operators.graph.adapters.file.adapter import FileGraphStore

        def build(namespace: str | None = None) -> GraphStorePort:
            store = FileGraphStore(storage_path=str(tmp_path / "graph.duckdb"), namespace=namespace or "library")
            created.append(store)
            return store

    yield build

    for store in created:
        store.close()
    if request.param == "neo4j" and namespaces:
        from neo4j import GraphDatabase

        with GraphDatabase.driver(
            os.environ["KG_TEST_NEO4J_URI"],
            auth=(os.environ["KG_TEST_NEO4J_USER"], os.environ["KG_TEST_NEO4J_PASSWORD"]),
        ) as driver:
            driver.execute_query(
                "MATCH (n) WHERE n.namespace IN $namespaces DETACH DELETE n",
                namespaces=namespaces,
                database_=os.environ.get("KG_TEST_NEO4J_DATABASE", "neo4j"),
            )


class Graph:
    """A store, its publisher and a keyword embedder, with a helper that publishes a table row by row."""

    def __init__(self, *, store: GraphStorePort, embedder: KeywordEmbedder, merge_above: float = 0.88) -> None:
        self.store = store
        self.embedder = embedder
        self.timers = StageTimers()
        self.publisher = DocumentPublisher(
            store=store, scorer=ContextScorer(embedder=embedder, merge_above=merge_above)
        )

    def publish(self, *rows: dict) -> list[PublishCounts]:
        table = table_of(*rows)
        semantic = "kg_entities" in table.column_names
        return [
            self.publisher.publish(document=read_document(row=row, semantic=semantic), timers=self.timers)
            for row in table.to_pylist()
        ]


@pytest.fixture
def make_graph(make_store):
    def build(*keywords: str, namespace: str | None = None, merge_above: float = 0.88) -> Graph:
        return Graph(store=make_store(namespace), embedder=KeywordEmbedder(list(keywords)), merge_above=merge_above)

    return build
