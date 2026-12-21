# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Fake resolver, graph reader and reader opener shared by the graph run tests."""

from __future__ import annotations

from typing import Any

from docpipe.core.assets.derivatives.domain.models.derivative import (
    AclState,
    DocumentSetDerivative,
    GraphResolutionSpec,
    GraphStoreDerivative,
)
from docpipe.core.assets.derivatives.domain.ports.derivative_resolver import DerivativeResolverPort
from docpipe.core.operators.graph.domain.ports.graph_read import GraphReadPort
from docpipe.core.operators.graph.domain.read_contract import (
    CallDeadline,
    ChunkItem,
    ChunkRef,
    EntityId,
    EntityItem,
    FactSelector,
    GraphFact,
    GraphId,
    PathItem,
    ReadEnvelope,
    ReadScope,
    RecordBudget,
)
from docpipe.core.retrieval.application.graph_connections import GraphConnection, GraphConnectionMap
from docpipe.core.retrieval.application.graph_target_resolution import GraphTargetResolver
from docpipe.core.retrieval.domain.embedding_allowlist import EmbeddingAllowlist
from tests.unit.core.retrieval.application.fakes import LOCAL_PRINCIPAL, FakeSourceStore

LIBRARY = "library-1"
NAMESPACE_KB = "kb"
SERVER_CONNECTIONS = {
    "neo4j": {
        "default": {"uri": "bolt://private-host:7687", "username": "svc", "password": "secret-value"},
        "lib-b": {"uri": "bolt://other-host:7687", "username": "svc", "password": "secret-two"},
    },
    "file": {"default": {"storage_path": "/private/path/graph.duckdb"}},
}


def graph_store(
    *, backend: str = "neo4j", connection: str | None = None, namespace: str = NAMESPACE_KB, retrievable: bool = True
) -> GraphStoreDerivative:
    return GraphStoreDerivative(
        backend=backend,
        connection=connection,
        namespace=namespace,
        resolution=GraphResolutionSpec(strategy="lexical", merge_above=0.9),
        retrievable=retrievable,
    )


def derivative(
    set_id: str, *stores: GraphStoreDerivative, acl: AclState = AclState.UNPROTECTED
) -> DocumentSetDerivative:
    return DocumentSetDerivative(document_set_id=set_id, acl_state=acl, graph_stores=list(stores))


class FixedResolver(DerivativeResolverPort):
    """Returns the derivatives it holds now, so a test can change the library between two calls."""

    def __init__(self, *derivatives: DocumentSetDerivative) -> None:
        self.derivatives = list(derivatives)
        self.listed = 0

    def get_for_document_set(self, *, document_set_id: str) -> DocumentSetDerivative:
        raise NotImplementedError

    def list_for_library(self, *, library_id: str) -> list[DocumentSetDerivative]:
        self.listed += 1
        return list(self.derivatives)


class FakeGraphReader(GraphReadPort):
    """Answers every read from ``responses`` by method name and records the scope of each call."""

    def __init__(self, *, probe: ReadEnvelope[bool] | None = None) -> None:
        self.probe = probe if probe is not None else ReadEnvelope(items=(True,), incomplete=False)
        self.responses: dict[str, ReadEnvelope[Any]] = {}
        self.errors: dict[str, Exception] = {}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.closed = False

    def has_authorized_completed_document(
        self, *, scope: ReadScope, deadline: CallDeadline, budget: RecordBudget
    ) -> ReadEnvelope[bool]:
        self.calls.append(("has_authorized_completed_document", {"scope": scope}))
        if "has_authorized_completed_document" in self.errors:
            raise self.errors["has_authorized_completed_document"]
        return self.probe

    def find_entities(self, *, graph_id: GraphId, scope: ReadScope, **kwargs: Any) -> ReadEnvelope[EntityItem]:
        return self._answer(method="find_entities", graph_id=graph_id, scope=scope, **kwargs)

    def expand_entity(
        self, *, graph_id: GraphId, scope: ReadScope, entity_id: EntityId, **kwargs: Any
    ) -> ReadEnvelope[GraphFact]:
        return self._answer(method="expand_entity", graph_id=graph_id, scope=scope, entity_id=entity_id, **kwargs)

    def find_path(self, *, graph_id: GraphId, scope: ReadScope, **kwargs: Any) -> ReadEnvelope[PathItem]:
        return self._answer(method="find_path", graph_id=graph_id, scope=scope, **kwargs)

    def get_facts(
        self, *, graph_id: GraphId, scope: ReadScope, selector: FactSelector, **kwargs: Any
    ) -> ReadEnvelope[GraphFact]:
        return self._answer(method="get_facts", graph_id=graph_id, scope=scope, selector=selector, **kwargs)

    def get_chunk_context(
        self, *, graph_id: GraphId, scope: ReadScope, chunks: tuple[ChunkRef, ...], **kwargs: Any
    ) -> ReadEnvelope[ChunkItem]:
        return self._answer(method="get_chunk_context", graph_id=graph_id, scope=scope, chunks=chunks, **kwargs)

    def close(self) -> None:
        self.closed = True

    def reads(self, *, method: str) -> list[dict[str, Any]]:
        return [kwargs for name, kwargs in self.calls if name == method]

    def _answer(self, *, method: str, **kwargs: Any) -> ReadEnvelope[Any]:
        self.calls.append((method, kwargs))
        if method in self.errors:
            raise self.errors[method]
        return self.responses.get(method, ReadEnvelope(items=(), incomplete=False))


class FakeOpener:
    """Opens the same fake reader for every target and remembers what it was asked to open."""

    def __init__(self, *, reader: FakeGraphReader | None = None, error: Exception | None = None) -> None:
        self.reader = reader or FakeGraphReader()
        self.error = error
        self.opened: list[tuple[GraphConnection, str]] = []
        self.per_target: dict[tuple[str, str], FakeGraphReader] = {}

    def __call__(self, *, connection: GraphConnection, namespace: str) -> GraphReadPort:
        self.opened.append((connection, namespace))
        if self.error is not None:
            raise self.error
        return self.per_target.get((connection.name, namespace), self.reader)


def make_resolver(
    *, resolver: DerivativeResolverPort, store: FakeSourceStore, graph_stores: dict | None = None
) -> GraphTargetResolver:
    return GraphTargetResolver(
        resolver=resolver,
        membership=store,
        connections=GraphConnectionMap(graph_stores=SERVER_CONNECTIONS if graph_stores is None else graph_stores),
        allowlist=EmbeddingAllowlist(),
        reserved_principals=frozenset({LOCAL_PRINCIPAL}),
    )
