# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Read-only graph queries over a DuckDB graph file."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

import duckdb

from docpipe.core.operators.graph.adapters.file.call_readers import CallReaders
from docpipe.core.operators.graph.adapters.file.entity_lookup import lookup_entities
from docpipe.core.operators.graph.adapters.file.read_session import ReadSession, ReadStop
from docpipe.core.operators.graph.adapters.file.read_sql import (
    NORMALIZE_FUNCTION,
    any_visible_document,
    facts_by_ids,
    facts_of_document,
    facts_of_members,
    facts_with_words,
    word_counts,
)
from docpipe.core.operators.graph.domain.fact_words import search_words, word_weights
from docpipe.core.operators.graph.domain.identity import normalize_name
from docpipe.core.operators.graph.domain.ports.graph_read import ChunkBindingVerifier, GraphReadPort
from docpipe.core.operators.graph.domain.read_contract import (
    DEFAULT_CHUNK_NEIGHBORS,
    DEFAULT_EXPAND_ENTITY_LIMIT,
    DEFAULT_FIND_ENTITIES_LIMIT,
    DEFAULT_FIND_PATH_LIMIT,
    MAX_EXPAND_ENTITY_LIMIT,
    MAX_EXPANSION_FANOUT,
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
    FactIds,
    FactSelector,
    GraphFact,
    GraphId,
    PathItem,
    ReadEnvelope,
    ReadScope,
    RecordBudget,
)


class FileGraphReader(GraphReadPort):
    """Scoped graph reads on a graph file opened read-only.

    The file is never created or changed. Each call works on its own cursor, so calls do not share state
    and take no process lock; the writer's transactions keep every read on committed data.
    """

    def __init__(self, *, connection: duckdb.DuckDBPyConnection) -> None:
        self._connection = connection
        with suppress(duckdb.CatalogException):  # another reader of the same file registered it already
            connection.create_function(NORMALIZE_FUNCTION, normalize_name, [str], str)

    @classmethod
    def open(cls, *, storage_path: str) -> FileGraphReader:
        """Open an existing graph file read-only, or raise `FileNotFoundError` without creating it."""
        path = Path(storage_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError("Graph file does not exist")
        return cls(connection=duckdb.connect(str(path), read_only=True))

    def has_authorized_completed_document(
        self, *, scope: ReadScope, deadline: CallDeadline, budget: RecordBudget
    ) -> ReadEnvelope[bool]:
        """Probe whether the namespace holds a completed document the caller may read."""
        session = ReadSession(cursor=self._connection.cursor(), scope=scope, deadline=deadline, budget=budget)
        try:
            found = bool(session.fetch(body=any_visible_document(), limit=1))
        except ReadStop as stop:
            return ReadEnvelope(items=(), incomplete=True, reasons=(stop.reason,))
        return ReadEnvelope(items=(found,), incomplete=False)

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
        """Look up distinct visible entities by literal normalized name or alias substring."""
        readers = self._readers(graph_id=graph_id, scope=scope, verifier=verifier, deadline=deadline, budget=budget)

        def work(items: list[EntityItem]) -> None:
            """Look up entities and cap the sorted result."""
            found = lookup_entities(
                session=readers.session,
                sources=readers.sources,
                identity=readers.identity,
                name=name,
                entity_type=entity_type,
            )
            cap = min(limit, MAX_FIND_ENTITIES_LIMIT)
            items.extend(found[:cap])
            if len(found) > cap:
                readers.session.note("result_limit")

        return self._collect(session=readers.session, work=work)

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
        """Return accepted grounded facts that involve ``entity_id``."""
        readers = self._readers(graph_id=graph_id, scope=scope, verifier=verifier, deadline=deadline, budget=budget)

        def work(items: list[GraphFact]) -> None:
            """Resolve the entity, then collect its facts within the fan-out cap."""
            group = readers.identity.group_of(entity_id=entity_id)
            if group is None:
                readers.session.note("unavailable")
                return
            _, members = group
            rows = readers.session.fetch(
                body=facts_of_members(members=list(members), relation=relation), limit=MAX_EXPANSION_FANOUT + 1
            )
            if len(rows) > MAX_EXPANSION_FANOUT:
                readers.session.note("fanout_limit")
            readers.facts.collect(
                rows=rows[:MAX_EXPANSION_FANOUT], limit=min(limit, MAX_EXPAND_ENTITY_LIMIT), out=items
            )

        return self._collect(session=readers.session, work=work)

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
        """Find visible role connections of at most two distinct facts, shortest first."""
        readers = self._readers(graph_id=graph_id, scope=scope, verifier=verifier, deadline=deadline, budget=budget)

        def work(items: list[PathItem]) -> None:
            """Search paths within the path cap."""
            readers.paths.find(
                start_id=start_entity_id, end_id=end_entity_id, limit=min(limit, MAX_FIND_PATH_LIMIT), out=items
            )

        return self._collect(session=readers.session, work=work)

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
        """Return accepted grounded facts selected by fact IDs or by owning document."""
        readers = self._readers(graph_id=graph_id, scope=scope, verifier=verifier, deadline=deadline, budget=budget)

        def work(items: list[GraphFact]) -> None:
            """Select facts by ID or by owning document."""
            if isinstance(selector, FactIds):
                rows = readers.session.fetch(
                    body=facts_by_ids(fact_ids=list(selector.fact_ids)), limit=MAX_GET_FACTS_LIMIT + 1
                )
                if not {row["fact_id"] for row in rows} >= set(selector.fact_ids):
                    readers.session.note("unavailable")
            else:
                rows = self._document_fact_rows(readers=readers, selector=selector)
            readers.facts.collect(rows=rows, limit=MAX_GET_FACTS_LIMIT, out=items)

        return self._collect(session=readers.session, work=work)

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
        readers = self._readers(graph_id=graph_id, scope=scope, verifier=verifier, deadline=deadline, budget=budget)
        words = search_words(text=query)
        cap = min(limit, MAX_FACT_SEARCH_LIMIT)

        def work(items: list[GraphFact]) -> None:
            """Weigh the words over the visible facts, then read the best matches."""
            if not words:
                return
            (counted,) = readers.session.fetch(body=word_counts(words=words, document_id=document_id))
            weights = word_weights(total=counted["total"], counts=[counted[f"n{i}"] for i in range(len(words))])
            # Twice the cap, so a match whose source cannot be proved does not leave a gap.
            for row in readers.session.fetch(
                body=facts_with_words(words=words, weights=weights, document_id=document_id), limit=2 * cap
            ):
                fact = readers.facts.build(row=row)
                if fact is not None:
                    items.append(fact)
                if len(items) == cap:
                    return

        return self._collect(session=readers.session, work=work)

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
        """Read seed chunks and up to ``neighbors`` same-document, same-revision neighbours on each side."""
        readers = self._readers(graph_id=graph_id, scope=scope, verifier=verifier, deadline=deadline, budget=budget)

        def work(items: list[ChunkItem]) -> None:
            """Walk the seed chunks and their neighbours."""
            readers.chunks.read(refs=chunks, neighbors=neighbors, out=items)

        return self._collect(session=readers.session, work=work)

    def close(self) -> None:
        """Close the read-only connection."""
        self._connection.close()

    @staticmethod
    def _document_fact_rows(*, readers: CallReaders, selector: DocumentId) -> list:
        """Fact rows of one authorized document, or none after noting why."""
        document = readers.sources.documents(document_ids=[selector.document_id])[selector.document_id]
        if document is None:
            readers.session.note("unavailable")
            return []
        if not document.grants:
            readers.session.note("source_unavailable")
            return []
        return readers.session.fetch(
            body=facts_of_document(document_id=selector.document_id), limit=MAX_GET_FACTS_LIMIT + 1
        )

    def _readers(
        self,
        *,
        graph_id: GraphId,
        scope: ReadScope,
        verifier: ChunkBindingVerifier,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> CallReaders:
        """Start the readers of one call on a fresh cursor."""
        return CallReaders.open(
            cursor=self._connection.cursor(),
            graph_id=graph_id,
            scope=scope,
            verifier=verifier,
            deadline=deadline,
            budget=budget,
        )

    @staticmethod
    def _collect[T](*, session: ReadSession, work: Callable[[list[T]], None]) -> ReadEnvelope[T]:
        """Run a read, keeping the items finished before a stop and reporting why it stopped."""
        items: list[T] = []
        try:
            work(items)
        except ReadStop as stop:
            session.note(stop.reason)
        reasons = session.reasons
        return ReadEnvelope(items=tuple(items), incomplete=bool(reasons), reasons=reasons)
