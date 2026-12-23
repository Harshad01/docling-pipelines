# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Read-only graph retrieval from the Neo4j writer's stored evidence."""

from collections.abc import Callable, Iterable
from itertools import islice

from neo4j import READ_ACCESS, GraphDatabase
from neo4j.exceptions import DriverError, Neo4jError

from docpipe.core.operators.graph.adapters.neo4j import read_queries as cypher
from docpipe.core.operators.graph.adapters.neo4j.read_facts import ReadFacts
from docpipe.core.operators.graph.adapters.neo4j.read_identity import ReadIdentity
from docpipe.core.operators.graph.adapters.neo4j.read_session import ReadSession, backend_reason
from docpipe.core.operators.graph.adapters.neo4j.read_traversal import chunk_context, paths
from docpipe.core.operators.graph.domain.ports.graph_read import ChunkBindingVerifier, GraphReadPort
from docpipe.core.operators.graph.domain.read_contract import (
    DEFAULT_CHUNK_NEIGHBORS,
    DEFAULT_EXPAND_ENTITY_LIMIT,
    DEFAULT_FIND_ENTITIES_LIMIT,
    DEFAULT_FIND_PATH_LIMIT,
    MAX_CHUNK_NEIGHBORS,
    MAX_CHUNK_REFS_INPUT,
    MAX_EXPAND_ENTITY_LIMIT,
    MAX_FACT_SEARCH_LIMIT,
    MAX_FIND_ENTITIES_LIMIT,
    MAX_FIND_PATH_LIMIT,
    MAX_GET_FACTS_LIMIT,
    CallDeadline,
    ChunkItem,
    ChunkRef,
    DocumentId,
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


def _limit[T](*, call: ReadSession, items: Iterable[T], limit: int) -> list[T]:
    """Use one additional eligible item to distinguish a full result from truncation."""
    result = list(islice(items, limit + 1))
    if len(result) > limit:
        call.reasons.append("result_limit")
    return result[:limit]


class Neo4jGraphReader(GraphReadPort):
    """Query one configured Neo4j namespace without running writer initialization."""

    def __init__(self, *, uri: str, username: str, password: str, namespace: str, database: str = "neo4j") -> None:
        self._namespace = namespace
        self._database = database
        self._driver = GraphDatabase.driver(
            uri,
            auth=(username, password),
            connection_timeout=1,
            connection_acquisition_timeout=1,
            notifications_min_severity="OFF",
        )

    def has_authorized_completed_document(
        self, *, scope: ReadScope, deadline: CallDeadline, budget: RecordBudget
    ) -> ReadEnvelope[bool]:
        """Check completion against the caller's current revision allowlist."""
        return self._read(scope=scope, deadline=deadline, budget=budget, operation=self._probe)

    def find_entities(
        self,
        *,
        graph_id: GraphId,
        scope: ReadScope,
        name: str,
        entity_type: str | None = None,
        limit: int = DEFAULT_FIND_ENTITIES_LIMIT,
        verifier: ChunkBindingVerifier,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> ReadEnvelope[EntityItem]:
        """Return distinct entities supported by visible name or alias evidence."""

        def lookup(call: ReadSession) -> list[EntityItem]:
            """Apply the item cap after resolving scoped identities."""
            items = ReadIdentity(call).lookup(name=name, entity_type=entity_type)
            return _limit(call=call, items=items, limit=min(limit, MAX_FIND_ENTITIES_LIMIT))

        return self._read(scope=scope, deadline=deadline, budget=budget, verifier=verifier, operation=lookup)

    def expand_entity(
        self,
        *,
        graph_id: GraphId,
        scope: ReadScope,
        entity_id: EntityId,
        relation: str | None = None,
        limit: int = DEFAULT_EXPAND_ENTITY_LIMIT,
        verifier: ChunkBindingVerifier,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> ReadEnvelope[GraphFact]:
        """Expand roles from a projected entity and retain each fact's evidence."""

        def expand(call: ReadSession) -> list[GraphFact]:
            """Resolve an opaque ID to its current local group before querying roles."""
            identity = ReadIdentity(call)
            identity.locate({entity_id})
            if not identity.members(entity_id):
                if not call.reasons:
                    call.reasons.append("unavailable")
                return []
            facts = ReadFacts(session=call, identity=identity, graph_id=graph_id)
            items = facts.expand(entity_id=entity_id, relation=relation)
            return _limit(call=call, items=items, limit=min(limit, MAX_EXPAND_ENTITY_LIMIT))

        return self._read(scope=scope, deadline=deadline, budget=budget, verifier=verifier, operation=expand)

    def find_path(
        self,
        *,
        graph_id: GraphId,
        scope: ReadScope,
        start_entity_id: EntityId,
        end_entity_id: EntityId,
        limit: int = DEFAULT_FIND_PATH_LIMIT,
        verifier: ChunkBindingVerifier,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> ReadEnvelope[PathItem]:
        """Search one- and two-fact role paths between distinct projected entities."""
        if start_entity_id == end_entity_id:
            raise ValueError("Path endpoints must be distinct")
        return self._read(
            scope=scope,
            deadline=deadline,
            budget=budget,
            verifier=verifier,
            operation=lambda call: paths(
                call=call,
                graph_id=graph_id,
                start=start_entity_id,
                end=end_entity_id,
                limit=min(limit, MAX_FIND_PATH_LIMIT),
            ),
        )

    def get_facts(
        self,
        *,
        graph_id: GraphId,
        scope: ReadScope,
        selector: FactSelector,
        verifier: ChunkBindingVerifier,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> ReadEnvelope[GraphFact]:
        """Read eligible facts by opaque IDs or owning document."""

        def selected(call: ReadSession) -> list[GraphFact]:
            """Keep the same fact and evidence projection for both selectors."""
            facts = ReadFacts(session=call, identity=ReadIdentity(call), graph_id=graph_id)
            if isinstance(selector, DocumentId):
                return self._by_document(call=call, facts=facts, document_id=selector.document_id)
            return _limit(call=call, items=facts.selected(ids=list(selector.fact_ids)), limit=MAX_GET_FACTS_LIMIT)

        return self._read(scope=scope, deadline=deadline, budget=budget, verifier=verifier, operation=selected)

    def search_facts(
        self,
        *,
        graph_id: GraphId,
        scope: ReadScope,
        query: str,
        document_id: str | None = None,
        limit: int = MAX_FACT_SEARCH_LIMIT,
        verifier: ChunkBindingVerifier,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> ReadEnvelope[GraphFact]:
        """Return the accepted grounded facts that best match the words of ``query``, best first."""

        def matching(call: ReadSession) -> list[GraphFact]:
            """Rank inside the scope and prove the sources like every other fact read."""
            facts = ReadFacts(session=call, identity=ReadIdentity(call), graph_id=graph_id)
            return facts.matching(query=query, document_id=document_id, limit=min(limit, MAX_FACT_SEARCH_LIMIT))

        return self._read(scope=scope, deadline=deadline, budget=budget, verifier=verifier, operation=matching)

    def get_chunk_context(
        self,
        *,
        graph_id: GraphId,
        scope: ReadScope,
        chunks: tuple[ChunkRef, ...],
        neighbors: int = DEFAULT_CHUNK_NEIGHBORS,
        verifier: ChunkBindingVerifier,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> ReadEnvelope[ChunkItem]:
        """Read exact seed chunks and walk their stored neighbours in revision scope."""
        if (
            type(neighbors) is not int
            or not 0 < len(chunks) <= MAX_CHUNK_REFS_INPUT
            or not 0 <= neighbors <= MAX_CHUNK_NEIGHBORS
        ):
            raise ValueError("Chunk refs or neighbors outside the supported range")
        return self._read(
            scope=scope,
            deadline=deadline,
            budget=budget,
            verifier=verifier,
            operation=lambda call: chunk_context(call=call, graph_id=graph_id, chunks=chunks, neighbors=neighbors),
        )

    def close(self) -> None:
        """Release read connections."""
        self._driver.close()

    @staticmethod
    def _probe(call: ReadSession) -> list[bool]:
        """Distinguish empty scope from successful completion."""
        rows, complete = call.rows(query=cypher.PROBE)
        if not rows and complete:
            call.reasons.append("unavailable")
        return [bool(rows)]

    @staticmethod
    def _by_document(*, call: ReadSession, facts: ReadFacts, document_id: str) -> list[GraphFact]:
        """Check document visibility even when it owns no eligible facts."""
        rows, complete = call.rows(query=cypher.DOCUMENT, document=document_id)
        if not rows:
            if complete:
                call.reasons.append("unavailable")
            return []
        return _limit(call=call, items=facts.selected(document=document_id), limit=MAX_GET_FACTS_LIMIT)

    def _read[T](
        self,
        *,
        scope: ReadScope,
        deadline: CallDeadline,
        budget: RecordBudget,
        operation: Callable[[ReadSession], list[T]],
        verifier: ChunkBindingVerifier | None = None,
    ) -> ReadEnvelope[T]:
        """Use one read-only transaction and one call budget without retries."""
        remaining = deadline.remaining()
        if remaining <= 0:
            return ReadEnvelope(items=(), incomplete=True, reasons=("deadline",))
        if scope.namespace != self._namespace:
            return ReadEnvelope(items=(), incomplete=True, reasons=("unavailable",))
        if budget.remaining == 0:
            return ReadEnvelope(items=(), incomplete=True, reasons=("candidate_limit",))
        try:
            with (
                self._driver.session(
                    database=self._database,
                    default_access_mode=READ_ACCESS,
                    connection_acquisition_timeout=min(1, remaining),
                ) as session,
                session.begin_transaction(timeout=remaining) as transaction,
            ):
                call = ReadSession(
                    transaction=transaction, scope=scope, deadline=deadline, budget=budget, verifier=verifier
                )
                return call.envelope(operation(call))
        except (DriverError, Neo4jError) as error:
            reason = backend_reason(error=error, deadline=deadline)
            return ReadEnvelope(items=(), incomplete=True, reasons=(reason,))
