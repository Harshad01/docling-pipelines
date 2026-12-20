# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Read-only graph queries over a DuckDB graph file."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

import duckdb

from docpipe.core.operators.graph.adapters.file.entity_lookup import lookup_entities
from docpipe.core.operators.graph.adapters.file.identity_reader import IdentityReader
from docpipe.core.operators.graph.adapters.file.read_session import ReadSession, ReadStop
from docpipe.core.operators.graph.adapters.file.read_sql import NORMALIZE_FUNCTION, any_visible_document
from docpipe.core.operators.graph.adapters.file.source_reader import SourceReader
from docpipe.core.operators.graph.domain.identity import normalize_name
from docpipe.core.operators.graph.domain.ports.graph_read import ChunkBindingVerifier, GraphReadPort
from docpipe.core.operators.graph.domain.read_contract import (
    DEFAULT_CHUNK_NEIGHBORS,
    DEFAULT_EXPAND_ENTITY_LIMIT,
    DEFAULT_FIND_ENTITIES_LIMIT,
    DEFAULT_FIND_PATH_LIMIT,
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


class FileGraphReader(GraphReadPort):
    """Scoped graph reads on a graph file opened read-only.

    The file is never created or changed. Each call works on its own cursor, so calls do not share state
    and take no process lock; the writer's transactions keep every read on committed data.
    """

    def __init__(self, *, connection: duckdb.DuckDBPyConnection, namespace: str) -> None:
        self._connection = connection
        self._namespace = namespace
        with suppress(duckdb.CatalogException):  # another reader of the same file registered it already
            connection.create_function(NORMALIZE_FUNCTION, normalize_name, [str], str)

    @classmethod
    def open(cls, *, storage_path: str, namespace: str) -> FileGraphReader:
        """Open an existing graph file read-only, or raise `FileNotFoundError` without creating it."""
        path = Path(storage_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError("Graph file does not exist")
        return cls(connection=duckdb.connect(str(path), read_only=True), namespace=namespace)

    def has_authorized_completed_document(
        self, *, scope: ReadScope, deadline: CallDeadline, budget: RecordBudget
    ) -> ReadEnvelope[bool]:
        """Probe whether the namespace holds a completed document the caller may read."""
        session = self._session(scope=scope, deadline=deadline, budget=budget)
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
        session = self._session(scope=scope, deadline=deadline, budget=budget)
        sources = SourceReader(session=session, verifier=verifier)
        identity = IdentityReader(session=session, sources=sources)

        def work(items: list[EntityItem]) -> None:
            found = lookup_entities(
                session=session, sources=sources, identity=identity, name=name, entity_type=entity_type
            )
            items.extend(found[:limit])
            if len(found) > limit:
                session.note("result_limit")

        return self._collect(session=session, work=work)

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
        raise NotImplementedError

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
        raise NotImplementedError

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
        raise NotImplementedError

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
        raise NotImplementedError

    def close(self) -> None:
        """Close the read-only connection."""
        self._connection.close()

    def _session(self, *, scope: ReadScope, deadline: CallDeadline, budget: RecordBudget) -> ReadSession:
        return ReadSession(cursor=self._connection.cursor(), scope=scope, deadline=deadline, budget=budget)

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
