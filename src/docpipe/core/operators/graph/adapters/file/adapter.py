# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Local graph backend on a DuckDB file. It needs no server and no Neo4j driver."""

import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

from docpipe.core.operators.graph.adapters.columns import CHILD_COLUMNS, DOCUMENT_COLUMNS, SUPPORT_COLUMNS, sort_rows
from docpipe.core.operators.graph.adapters.locks import get_namespace_lock, held
from docpipe.core.operators.graph.domain.models import DocumentRows
from docpipe.core.operators.graph.domain.ports.graph_store import GraphStorePort, GraphTransaction, Row
from docpipe.core.operators.graph.domain.provider_config import FileGraphConfig


@dataclass
class _SharedConnection:
    """One DuckDB connection per file for the whole process, with the lock that serializes its use."""

    connection: duckdb.DuckDBPyConnection
    lock: threading.RLock
    users: int = 0


_connections_guard = threading.Lock()
_connections: dict[str, _SharedConnection] = {}


class FileGraphStore(GraphStorePort):
    """A graph namespace stored in a DuckDB file."""

    def __init__(self, *, storage_path: str, namespace: str) -> None:
        self._path = str(Path(storage_path).expanduser().resolve())
        self._namespace_lock = get_namespace_lock(store_identity=("file", self._path), namespace=namespace)
        self._namespace = namespace
        self._shared = self._open_connection(path=self._path)
        self._closed = False

    @classmethod
    def from_config(cls, *, provider_config: Mapping[str, Any], namespace: str) -> "FileGraphStore":
        """Build the store from a node's `provider_config`."""
        settings = FileGraphConfig.model_validate(dict(provider_config))
        return cls(storage_path=settings.storage_path, namespace=namespace)

    @property
    def namespace(self) -> str:
        """Namespace this store reads and writes."""
        return self._namespace

    @staticmethod
    def _open_connection(*, path: str) -> _SharedConnection:
        """Return the shared connection of a resolved file path, opening it on first use."""
        with _connections_guard:
            shared = _connections.get(path)
            if shared is None:
                Path(path).parent.mkdir(parents=True, exist_ok=True)
                shared = _SharedConnection(connection=duckdb.connect(path), lock=threading.RLock())
                _create_schema(connection=shared.connection)
                _connections[path] = shared
            shared.users += 1
            return shared

    @contextmanager
    def document_transaction(self) -> Iterator[GraphTransaction]:
        """Hold the namespace lock and run one transaction, committing on exit and rolling back on error."""
        with held(lock=self._namespace_lock), held(lock=self._shared.lock):
            connection = self._shared.connection
            connection.begin()
            try:
                yield _FileTransaction(connection=connection, namespace=self._namespace)
                connection.commit()
            except BaseException:
                with suppress(duckdb.Error):
                    connection.rollback()
                raise

    def read_documents(self, *, document_ids: list[str] | None = None) -> dict[str, DocumentRows]:
        """Return the stored rows of the given documents, or of all documents."""
        with held(lock=self._shared.lock):
            query = _Query(connection=self._shared.connection, namespace=self._namespace)
            ids = (
                document_ids
                if document_ids is not None
                else [row["document_id"] for row in query.select(table="kg_documents")]
            )
            result: dict[str, DocumentRows] = {}
            for document_id in ids:
                documents = query.select(table="kg_documents", where="document_id = ?", params=[document_id])
                if not documents:
                    continue
                rows = DocumentRows(document=documents[0])
                for field_name in CHILD_COLUMNS:
                    getattr(rows, field_name).extend(
                        {key: value for key, value in row.items() if key != "document_id"}
                        for row in query.select(table=f"kg_{field_name}", where="document_id = ?", params=[document_id])
                    )
                rows.support.extend(
                    query.select(
                        table="kg_support", where="document_a = ? OR document_b = ?", params=[document_id, document_id]
                    )
                )
                sort_rows(rows=rows)
                result[document_id] = rows
            return result

    def entities_in_chunk(self, *, document_id: str, chunk_sequence: int) -> list[Row]:
        """Return the local entities mentioned in one chunk of a document."""
        with held(lock=self._shared.lock):
            return _Query(connection=self._shared.connection, namespace=self._namespace).raw(
                sql="SELECT DISTINCT e.* EXCLUDE (namespace) FROM kg_local_entities e JOIN kg_mentions m "
                "ON m.namespace = e.namespace AND m.document_id = e.document_id AND m.local_id = e.local_id "
                "WHERE e.namespace = ? AND m.document_id = ? AND m.chunk_sequence = ? ORDER BY e.local_id",
                params=[self._namespace, document_id, chunk_sequence],
            )

    def close(self) -> None:
        """Release this store's use of its connection."""
        if self._closed:
            return
        self._closed = True
        with _connections_guard:
            self._shared.users -= 1
            if self._shared.users == 0:
                self._shared.connection.close()
                _connections.pop(self._path, None)


def _create_schema(*, connection: duckdb.DuckDBPyConnection) -> None:
    """Create the graph tables if they do not exist."""
    tables = {"documents": DOCUMENT_COLUMNS, "support": SUPPORT_COLUMNS} | {
        name: {"document_id": "VARCHAR", **columns} for name, columns in CHILD_COLUMNS.items()
    }
    for table, columns in tables.items():
        definition = ", ".join(f"{name} {kind}" for name, kind in {"namespace": "VARCHAR", **columns}.items())
        connection.execute(f"CREATE TABLE IF NOT EXISTS kg_{table} ({definition})")
    connection.execute("ALTER TABLE kg_chunks ADD COLUMN IF NOT EXISTS structure_json VARCHAR")


class _Query:
    """Small SELECT helper bound to one namespace."""

    def __init__(self, *, connection: duckdb.DuckDBPyConnection, namespace: str) -> None:
        self._connection = connection
        self._namespace = namespace

    def select(self, *, table: str, where: str = "TRUE", params: list[Any] | None = None) -> list[Row]:
        """Select the rows of one table of this namespace that match `where`."""
        return self.raw(
            sql=f"SELECT * EXCLUDE (namespace) FROM {table} WHERE namespace = ? AND ({where})",  # nosec B608
            params=[self._namespace, *(params or [])],
        )

    def raw(self, *, sql: str, params: list[Any]) -> list[Row]:
        """Run a read query and return its rows as dicts."""
        cursor = self._connection.execute(sql, params)
        names = [column[0] for column in cursor.description]
        return [dict(zip(names, values, strict=True)) for values in cursor.fetchall()]


class _FileTransaction(GraphTransaction):
    """Writes of one document, inside an open DuckDB transaction."""

    def __init__(self, *, connection: duckdb.DuckDBPyConnection, namespace: str) -> None:
        self._connection = connection
        self._namespace = namespace
        self._query = _Query(connection=connection, namespace=namespace)

    def delete_document(self, *, document_id: str) -> list[str] | None:
        """Delete every row of a document and return its name keys, or None when it was not stored."""
        if not self._query.select(table="kg_documents", where="document_id = ?", params=[document_id]):
            return None
        name_keys = [
            row["name_key"]
            for row in self._query.select(table="kg_local_entities", where="document_id = ?", params=[document_id])
        ]
        for table in ("kg_documents", *(f"kg_{name}" for name in CHILD_COLUMNS)):
            # Table names come from the schema constants; only values are bound.
            statement = f"DELETE FROM {table} WHERE namespace = ? AND document_id = ?"  # nosec B608
            self._connection.execute(statement, [self._namespace, document_id])
        self._connection.execute(
            "DELETE FROM kg_support WHERE namespace = ? AND (document_a = ? OR document_b = ?)",
            [self._namespace, document_id, document_id],
        )
        return sorted(set(name_keys))

    def entities_named(self, *, name_keys: list[str]) -> list[Row]:
        """Return the local entities with these name keys, with source revision and located quotes."""
        marks = ", ".join("?" for _ in name_keys)
        entities = self._query.raw(
            sql="SELECT e.* EXCLUDE (namespace), d.source_revision FROM kg_local_entities e JOIN kg_documents d "  # nosec B608
            "ON d.namespace = e.namespace AND d.document_id = e.document_id "
            f"WHERE e.namespace = ? AND e.name_key IN ({marks})",
            params=[self._namespace, *name_keys],
        )
        mentions = self._query.raw(
            sql="SELECT m.document_id, m.local_id, m.chunk_sequence, m.quote FROM kg_mentions m JOIN kg_local_entities e "  # nosec B608
            "ON e.namespace = m.namespace AND e.document_id = m.document_id AND e.local_id = m.local_id "
            f"WHERE m.namespace = ? AND e.name_key IN ({marks}) AND m.quote_start IS NOT NULL AND m.quote_end IS NOT NULL",
            params=[self._namespace, *name_keys],
        )
        for entity in entities:
            entity["quotes"] = [
                {"chunk_sequence": mention["chunk_sequence"], "quote": mention["quote"]}
                for mention in mentions
                if (mention["document_id"], mention["local_id"]) == (entity["document_id"], entity["local_id"])
            ]
        return entities

    def support_pairs(self, *, name_keys: list[str]) -> list[Row]:
        """Return the stored qualifying pairs of these name keys."""
        marks = ", ".join("?" for _ in name_keys)
        return self._query.select(table="kg_support", where=f"name_key IN ({marks})", params=list(name_keys))

    def write_document(self, *, rows: DocumentRows, updates: list[Row]) -> None:
        """Write all rows of a document, with the completion stamp last."""
        document_id = rows.document["document_id"]
        for field_name, columns in CHILD_COLUMNS.items():
            self._insert(
                table=f"kg_{field_name}",
                columns=["document_id", *columns],
                rows=_with(rows=getattr(rows, field_name), document_id=document_id),
            )
        self._insert(table="kg_support", columns=list(SUPPORT_COLUMNS), rows=rows.support)
        self.update_resolution(updates=updates)
        # The completion stamp goes in last, with the document row.
        stamped = {**rows.document, "completed_at": datetime.now(UTC).isoformat()}
        self._insert(table="kg_documents", columns=list(DOCUMENT_COLUMNS), rows=[stamped])

    def update_resolution(self, *, updates: list[Row]) -> None:
        """Apply changed entity assignments to stored local entities."""
        for update in updates:
            self._connection.execute(
                "UPDATE kg_local_entities SET canonical_id = ?, decision = ?, candidates_json = ? "
                "WHERE namespace = ? AND document_id = ? AND local_id = ?",
                [
                    update["canonical_id"],
                    update["decision"],
                    update["candidates_json"],
                    self._namespace,
                    update["document_id"],
                    update["local_id"],
                ],
            )

    def _insert(self, *, table: str, columns: list[str], rows: list[Row]) -> None:
        """Insert rows into one table of this namespace."""
        if not rows:
            return
        names = ", ".join(["namespace", *columns])
        marks = ", ".join("?" for _ in range(len(columns) + 1))
        self._connection.executemany(
            f"INSERT INTO {table} ({names}) VALUES ({marks})",  # nosec B608
            [[self._namespace, *(row[column] for column in columns)] for row in rows],
        )


def _with(*, rows: list[Row], document_id: str) -> list[Row]:
    """Add the document id to child rows that do not carry it."""
    return [{"document_id": document_id, **row} for row in rows]
