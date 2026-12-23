# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Fake resolver, graph reader and reader opener shared by the graph run tests."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from docpipe.core.assets.derivatives.domain.models.derivative import (
    AclState,
    DocumentSetDerivative,
    GraphResolutionSpec,
    GraphStoreDerivative,
)
from docpipe.core.assets.derivatives.domain.ports.derivative_resolver import DerivativeResolverPort
from docpipe.core.operators.graph.domain.ports.graph_read import ChunkBindingVerifier, GraphReadPort
from docpipe.core.operators.graph.domain.read_contract import (
    CallDeadline,
    ChunkItem,
    ChunkRef,
    EntityId,
    EntityItem,
    FactSelector,
    GraphFact,
    GraphId,
    GraphToolName,
    PathItem,
    ReadEnvelope,
    ReadScope,
    RecordBudget,
)
from docpipe.core.retrieval.agent.extension import AgentExtension
from docpipe.core.retrieval.agent.graph_call_executor import GraphCallExecutor
from docpipe.core.retrieval.agent.graph_extension import GraphExtension
from docpipe.core.retrieval.application.chunk_binding import AttachmentChunkBinding
from docpipe.core.retrieval.application.evidence_assembly import EvidenceAssemblyService
from docpipe.core.retrieval.application.graph_connections import GraphConnection, GraphConnectionMap
from docpipe.core.retrieval.application.graph_ledger import GraphLedger
from docpipe.core.retrieval.application.graph_target_initializer import GraphTargetInitializer
from docpipe.core.retrieval.application.graph_target_resolution import GraphTargetResolver
from docpipe.core.retrieval.application.source_recovery import SourceRecoveryService
from docpipe.core.retrieval.domain.embedding_allowlist import EmbeddingAllowlist
from tests.unit.core.operators.graph.domain.boundary_fixtures import make_fact
from tests.unit.core.retrieval.application.fakes import CALLER, LOCAL_PRINCIPAL, FakeDocument, FakeSourceStore

LIBRARY = "library-1"
NAMESPACE_KB = "kb"


def _neo4j_entry(*, host: str, secret: str) -> dict[str, str]:
    return {"uri": f"bolt://{host}:7687", "username": "svc", "password": secret}


SERVER_CONNECTIONS = {
    "neo4j": {
        "default": _neo4j_entry(host="private-host", secret="secret-value"),  # pragma: allowlist secret
        "lib-b": _neo4j_entry(host="other-host", secret="secret-two"),  # pragma: allowlist secret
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

    def search_facts(self, *, graph_id: GraphId, scope: ReadScope, **kwargs: Any) -> ReadEnvelope[GraphFact]:
        return self._answer(method="search_facts", graph_id=graph_id, scope=scope, **kwargs)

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
        answer = self.responses.get(method, ReadEnvelope(items=(), incomplete=False))
        return replace(
            answer, items=tuple(self._stamped(item=item, graph_id=kwargs["graph_id"]) for item in answer.items)
        )

    @staticmethod
    def _stamped(*, item: Any, graph_id: GraphId) -> Any:
        """A real reader stamps the handle it was asked about on every fact, so a run's handle shows up in them."""
        if isinstance(item, GraphFact):
            return replace(item, graph_id=graph_id)
        if isinstance(item, PathItem):
            steps = tuple(replace(step, fact=replace(step.fact, graph_id=graph_id)) for step in item.steps)
            return replace(item, steps=steps)
        if isinstance(item, ChunkItem):
            return replace(item, facts=tuple(replace(fact, graph_id=graph_id) for fact in item.facts))
        return item


class ScopeAwareChunkReader(FakeGraphReader):
    """Reads stored chunks as a real reader does.

    A chunk comes back only when the scope lists its document at the stored revision and the source proof of
    the chunk text passes for the caller, so a revoked caller or a changed revision hides it.
    """

    def __init__(self) -> None:
        super().__init__()
        self._stored: dict[tuple[str, int], tuple[ChunkItem, str]] = {}

    def store(self, *, item: ChunkItem, revision: str) -> None:
        self._stored[(item.document_id, item.chunk_sequence_number)] = (item, revision)

    def get_chunk_context(
        self,
        *,
        graph_id: GraphId,
        scope: ReadScope,
        chunks: tuple[ChunkRef, ...],
        **kwargs: Any,
    ) -> ReadEnvelope[ChunkItem]:
        self.calls.append(("get_chunk_context", {"graph_id": graph_id, "scope": scope, "chunks": chunks, **kwargs}))
        verifier: ChunkBindingVerifier = kwargs["verifier"]
        deadline: CallDeadline = kwargs["deadline"]
        if "get_chunk_context" in self.errors:
            raise self.errors["get_chunk_context"]
        items = []
        for ref in chunks:
            item = self._visible(ref=ref, scope=scope, verifier=verifier, deadline=deadline)
            if item is not None:
                items.append(item)
        return ReadEnvelope(items=tuple(items), incomplete=False)

    def _visible(
        self, *, ref: ChunkRef, scope: ReadScope, verifier: ChunkBindingVerifier, deadline: CallDeadline
    ) -> ChunkItem | None:
        stored = self._stored.get((ref.document_id, ref.chunk_sequence_number))
        if stored is None:
            return None
        item, revision = stored
        for grant in scope.active_grants:
            if grant.documents.get(item.document_id) != revision:
                continue
            proved = verifier.prove_chunk(
                grant=grant,
                document_id=item.document_id,
                source_revision=revision,
                chunk_sequence_number=item.chunk_sequence_number,
                graph_text=GraphWorld.CHUNK_TEXT,
                deadline=deadline,
            )
            if proved is not None:
                return item
        return None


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


class GraphWorld:
    """A library with an open set and a protected set, one graph target, and every part a run needs.

    ``handle`` is the run's handle for the target. The store holds one chunk per document, and the
    reader answers whatever the test puts into ``reader.responses``.
    """

    CHUNK_TEXT = "Acme supplies Northwind."

    def __init__(
        self,
        *,
        protected_users: tuple[str, ...] = (CALLER,),
        backend: str = "neo4j",
        reader: FakeGraphReader | None = None,
    ) -> None:
        self.store = FakeSourceStore()
        self.store.add(set_id="set-open", document_id="doc-open", document=_document(users=None))
        self.store.add(set_id="set-prot", document_id="doc-prot", document=_document(users=protected_users))
        self.resolver = FixedResolver(
            derivative("set-open", graph_store(backend=backend)),
            derivative("set-prot", graph_store(backend=backend), acl=AclState.PROTECTED),
        )
        self.reader = reader or FakeGraphReader()
        self.target_resolver = make_resolver(resolver=self.resolver, store=self.store)
        initialization = GraphTargetInitializer(
            resolver=self.target_resolver, open_reader=FakeOpener(reader=self.reader)
        ).initialize(library_id=LIBRARY, caller=CALLER, deadline=CallDeadline.start())
        self.handles = initialization.handles
        (self.handle,) = initialization.handles.graph_ids()
        self.ledger = GraphLedger()
        reserved = frozenset({LOCAL_PRINCIPAL})
        self.verifier = AttachmentChunkBinding(caller=CALLER, reader=self.store, reserved_principals=reserved)
        self.assembly = EvidenceAssemblyService(
            recovery=SourceRecoveryService(caller=CALLER, reader=self.store, reserved_principals=reserved)
        )
        self.executor = GraphCallExecutor(
            handles=self.handles,
            resolver=self.target_resolver,
            verifier=self.verifier,
            assembly=self.assembly,
            ledger=self.ledger,
            library_id=LIBRARY,
            caller=CALLER,
        )

    def extension(
        self, *, opener: Any = None, max_evidence_chars: int = 30_000, max_result_chars: int = 8_000
    ) -> AgentExtension:
        """The graph arm over this world's store and reader, as the server wires it."""
        return GraphExtension.create(
            resolver=self.target_resolver,
            open_reader=opener or FakeOpener(reader=self.reader),
            source_reader=self.store,
            reserved_principals=frozenset({LOCAL_PRINCIPAL}),
            max_evidence_chars=max_evidence_chars,
            max_result_chars=max_result_chars,
        )

    def fact(self, *, fact_id: str, document_id: str = "doc-open", handle: str | None = None) -> GraphFact:
        revision = "content:h1" if document_id == "doc-open" else "content:h2"
        return make_fact(
            fact_id=fact_id,
            graph_id=GraphId(handle or self.handle),
            document_id=document_id,
            source_revision=revision,
        )

    def run(self, *, tool: GraphToolName, **arguments: Any):
        return self.executor.execute(
            tool=tool, raw_arguments={"graph_id": self.handle, **arguments}, deadline=CallDeadline.start()
        )


def _document(*, users: tuple[str, ...] | None) -> FakeDocument:
    return FakeDocument("h1" if users is None else "h2", users=users, chunks=(GraphWorld.CHUNK_TEXT,))
