# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Neo4j graph backend. Each document is published in one explicit transaction."""

import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from neo4j import READ_ACCESS, Driver, GraphDatabase

from docpipe.core.operators.graph.adapters.columns import CHILD_COLUMNS, DOCUMENT_COLUMNS, sort_rows
from docpipe.core.operators.graph.adapters.locks import get_namespace_lock, held
from docpipe.core.operators.graph.domain.models import DocumentRows
from docpipe.core.operators.graph.domain.ports.graph_store import (
    GraphReadConflict,
    GraphStorePort,
    GraphTransaction,
    Row,
)
from docpipe.core.operators.graph.domain.provider_config import Neo4jGraphConfig
from docpipe.core.operators.operator_utils import resolve_env_var
from docpipe.integrations.secrets.secret_value import reveal_value

_NODE_LABELS = ("KGDocument", "KGSection", "KGChunk", "KGLocalEntity", "KGFact", "KGAlias")
_schema_guard = threading.Lock()
_schema_ready: set[tuple[str, str]] = set()
_READ_GENERATION = "MATCH (g:KGNamespace {namespace: $ns}) RETURN g.generation AS generation"


def _returns(columns: dict[str, str] | list[str], *, prefix: str) -> str:
    """Cypher RETURN list that projects each column of a node as `prefix.column AS column`."""
    return ", ".join(f"{prefix}.{name} AS {name}" for name in columns)


def _props(columns: dict[str, str] | list[str], *, prefix: str = "r") -> str:
    """Cypher map literal that copies each column from the row variable."""
    return ", ".join(f"{name}: {prefix}.{name}" for name in columns)


class Neo4jGraphStore(GraphStorePort):
    """A graph namespace stored in a Neo4j database."""

    def __init__(self, *, uri: str, username: str, password: str, namespace: str, database: str = "neo4j") -> None:
        self._database = database
        self._namespace = namespace
        self._identity = ("neo4j", uri, database)
        self._namespace_lock = get_namespace_lock(store_identity=self._identity, namespace=namespace)
        self._driver: Driver = GraphDatabase.driver(uri, auth=(username, reveal_value(password)))
        try:
            self._driver.verify_connectivity()
        except Exception:
            self._driver.close()
            raise

    @classmethod
    def from_config(cls, *, provider_config: Mapping[str, Any], namespace: str) -> "Neo4jGraphStore":
        """Build the store from a node's `provider_config`, which may hold resolved secrets."""
        resolved = {name: resolve_env_var(value) for name, value in provider_config.items()}
        settings = Neo4jGraphConfig.model_validate(reveal_value(resolved))
        return cls(
            uri=settings.uri,
            username=settings.username,
            password=settings.password,
            database=settings.database,
            namespace=namespace,
        )

    @property
    def namespace(self) -> str:
        """Namespace this store reads and writes."""
        return self._namespace

    @contextmanager
    def document_transaction(self) -> Iterator[GraphTransaction]:
        """Hold the namespace lock and run one transaction, committing on exit and rolling back on error."""
        with held(lock=self._namespace_lock):
            self._ensure_schema()
            with self._driver.session(database=self._database) as session:
                transaction = session.begin_transaction()
                try:
                    yield _Neo4jTransaction(transaction=transaction, namespace=self._namespace)
                    transaction.commit()
                finally:
                    # Rolls back anything that was not committed.
                    transaction.close()

    def read_documents(self, *, document_ids: list[str] | None = None) -> dict[str, DocumentRows]:
        """Return the stored rows of the given documents, or of all documents."""
        params = {"ns": self._namespace, "ids": document_ids}
        with (
            held(lock=self._namespace_lock),
            self._driver.session(database=self._database, default_access_mode=READ_ACCESS) as session,
            session.begin_transaction() as transaction,
        ):
            # Read-committed isolation alone permits a writer in another process to change the results.
            generation = transaction.run(_READ_GENERATION, ns=self._namespace).data()
            documents = transaction.run(
                "MATCH (d:KGDocument {namespace: $ns}) WHERE $ids IS NULL OR d.document_id IN $ids "
                f"RETURN {_returns(DOCUMENT_COLUMNS, prefix='d')}",
                params,
            ).data()
            result = {row["document_id"]: DocumentRows(document=row) for row in documents}
            for field_name, query in _CHILD_READS.items():
                for row in transaction.run(query, params).data():
                    document_id = row.pop("document_id")
                    if document_id in result:
                        getattr(result[document_id], field_name).append(row)
            for row in transaction.run(_SUPPORT_READ, params).data():
                for document_id in {row["document_a"], row["document_b"]} & result.keys():
                    result[document_id].support.append(row)
            if generation != transaction.run(_READ_GENERATION, ns=self._namespace).data():
                msg = "Graph changed during the read"
                raise GraphReadConflict(msg)
        for rows in result.values():
            sort_rows(rows=rows)
        return result

    def entities_in_chunk(self, *, document_id: str, chunk_sequence: int) -> list[Row]:
        """Return the local entities mentioned in one chunk of a document."""
        return self._read(
            query="MATCH (l:KGLocalEntity {namespace: $ns, document_id: $doc})"
            "-[:MENTIONED_IN]->(:KGChunk {namespace: $ns, document_id: $doc, sequence: $seq}) "
            "RETURN DISTINCT l.document_id AS document_id, "
            f"{_returns(CHILD_COLUMNS['local_entities'], prefix='l')} ORDER BY local_id",
            params={"ns": self._namespace, "doc": document_id, "seq": chunk_sequence},
        )

    def close(self) -> None:
        """Release this store's use of its connection."""
        self._driver.close()

    def _read(self, *, query: str, params: dict[str, Any] | None = None) -> list[Row]:
        """Run one auto-commit query and return its rows."""
        with self._driver.session(database=self._database) as session:
            return session.run(query, params or {}).data()

    def _ensure_schema(self) -> None:
        """Create the indexes once per store."""
        with _schema_guard:
            if self._identity[1:] in _schema_ready:
                return
            for label in _NODE_LABELS:
                self._read(
                    query=f"CREATE INDEX kg_{label.lower()}_document IF NOT EXISTS "
                    f"FOR (n:{label}) ON (n.namespace, n.document_id)"
                )
            self._read(
                query="CREATE INDEX kg_local_name IF NOT EXISTS FOR (n:KGLocalEntity) ON (n.namespace, n.name_key)"
            )
            self._read(query="CREATE INDEX kg_entity_id IF NOT EXISTS FOR (n:KGEntity) ON (n.namespace, n.entity_id)")
            _schema_ready.add(self._identity[1:])


# Read queries per child table. Each returns the columns of the matching CHILD_COLUMNS entry plus `document_id`.
_IN_SCOPE = "WHERE ($ids IS NULL OR n.document_id IN $ids)"
_CHILD_READS: dict[str, str] = {
    "sections": f"MATCH (n:KGSection {{namespace: $ns}}) {_IN_SCOPE} RETURN n.document_id AS document_id, "
    + _returns(CHILD_COLUMNS["sections"], prefix="n"),
    "chunks": f"MATCH (n:KGChunk {{namespace: $ns}}) {_IN_SCOPE} RETURN n.document_id AS document_id, "
    + _returns(CHILD_COLUMNS["chunks"], prefix="n"),
    "local_entities": f"MATCH (n:KGLocalEntity {{namespace: $ns}}) {_IN_SCOPE} RETURN n.document_id AS document_id, "
    + _returns(CHILD_COLUMNS["local_entities"], prefix="n"),
    "facts": f"MATCH (n:KGFact {{namespace: $ns}}) {_IN_SCOPE} RETURN n.document_id AS document_id, "
    + _returns(CHILD_COLUMNS["facts"], prefix="n"),
    "aliases": f"MATCH (n:KGAlias {{namespace: $ns}}) {_IN_SCOPE} RETURN n.document_id AS document_id, "
    + _returns(CHILD_COLUMNS["aliases"], prefix="n"),
    "mentions": f"MATCH (n:KGLocalEntity {{namespace: $ns}})-[r:MENTIONED_IN]->(c:KGChunk) {_IN_SCOPE} "
    "RETURN n.document_id AS document_id, n.local_id AS local_id, c.sequence AS chunk_sequence, "
    "r.quote AS quote, r.quote_start AS quote_start, r.quote_end AS quote_end, r.source_refs_json AS source_refs_json",
    "roles": f"MATCH (n:KGLocalEntity {{namespace: $ns}})-[r:ROLE]->(f:KGFact) {_IN_SCOPE} "
    "RETURN n.document_id AS document_id, f.fact_id AS fact_id, r.position AS position, r.role AS role, "
    "n.local_id AS local_id",
    "groundings": f"MATCH (n:KGFact {{namespace: $ns}})-[r:GROUNDED_IN]->(c:KGChunk) {_IN_SCOPE} "
    "RETURN n.document_id AS document_id, n.fact_id AS fact_id, c.sequence AS chunk_sequence, r.quote AS quote, "
    "r.quote_start AS quote_start, r.quote_end AS quote_end, r.source_refs_json AS source_refs_json",
}
_SUPPORT_READ = (
    "MATCH (a:KGLocalEntity {namespace: $ns})-[s:SAME_NAME_SUPPORT]->(b:KGLocalEntity) "
    "WHERE $ids IS NULL OR a.document_id IN $ids OR b.document_id IN $ids "
    "RETURN s.name_key AS name_key, a.document_id AS document_a, a.local_id AS local_a, s.revision_a AS revision_a, "
    "s.chunk_a AS chunk_a, b.document_id AS document_b, b.local_id AS local_b, s.revision_b AS revision_b, "
    "s.chunk_b AS chunk_b, s.score AS score"
)


class _Neo4jTransaction(GraphTransaction):
    """Writes of one document, inside an open Neo4j transaction."""

    def __init__(self, *, transaction: Any, namespace: str) -> None:
        self._tx = transaction
        self._ns = namespace

    def delete_document(self, *, document_id: str) -> list[str] | None:
        """Delete every row of a document and return its name keys, or None when it was not stored."""
        found = self._run(
            query="MATCH (d:KGDocument {namespace: $ns, document_id: $doc}) "
            "OPTIONAL MATCH (d)-[:HAS_LOCAL_ENTITY]->(l) RETURN d.document_id AS id, collect(DISTINCT l.name_key) AS keys",
            doc=document_id,
        )
        if not found:
            return None
        self._run(query="MATCH (n {namespace: $ns, document_id: $doc}) DETACH DELETE n", doc=document_id)
        return sorted(found[0]["keys"])

    def entities_named(self, *, name_keys: list[str]) -> list[Row]:
        """Return the local entities with these name keys, with source revision and located quotes."""
        return self._run(
            query="MATCH (l:KGLocalEntity {namespace: $ns}) WHERE l.name_key IN $keys "
            "MATCH (d:KGDocument {namespace: $ns, document_id: l.document_id}) "
            "OPTIONAL MATCH (l)-[m:MENTIONED_IN]->(c:KGChunk) WHERE m.quote_start IS NOT NULL AND m.quote_end IS NOT NULL "
            "RETURN l.document_id AS document_id, "
            f"{_returns(CHILD_COLUMNS['local_entities'], prefix='l')}, d.source_revision AS source_revision, "
            "collect(CASE WHEN m IS NULL THEN NULL ELSE {chunk_sequence: c.sequence, quote: m.quote} END) AS quotes",
            keys=name_keys,
        )

    def support_pairs(self, *, name_keys: list[str]) -> list[Row]:
        """Return the stored qualifying pairs of these name keys."""
        return self._run(
            query="MATCH (a:KGLocalEntity {namespace: $ns})-[s:SAME_NAME_SUPPORT]->(b:KGLocalEntity) "
            "WHERE s.name_key IN $keys "
            "RETURN s.name_key AS name_key, a.document_id AS document_a, a.local_id AS local_a, "
            "s.revision_a AS revision_a, s.chunk_a AS chunk_a, b.document_id AS document_b, b.local_id AS local_b, "
            "s.revision_b AS revision_b, s.chunk_b AS chunk_b, s.score AS score",
            keys=name_keys,
        )

    def write_document(self, *, rows: DocumentRows, updates: list[Row]) -> None:
        """Write all rows of a document, with the completion stamp last."""
        doc = rows.document["document_id"]
        self._run(
            query="CREATE (d:KGDocument {namespace: $ns, document_id: $doc, name: $name, allowed_users: $users, "
            "source_revision: $revision})",
            doc=doc,
            name=rows.document["name"],
            users=rows.document["allowed_users"],
            revision=rows.document["source_revision"],
        )
        self._write_lexical(rows=rows, doc=doc)
        self._write_semantic(rows=rows, doc=doc)
        self.update_resolution(updates=updates)
        self._run(
            query="MATCH (d:KGDocument {namespace: $ns, document_id: $doc}) SET d.completed_at = $stamp",
            doc=doc,
            stamp=datetime.now(UTC).isoformat(),
        )

    def update_resolution(self, *, updates: list[Row]) -> None:
        """Apply changed entity assignments to stored local entities."""
        if updates:
            self._run(
                query="UNWIND $updates AS u "
                "MATCH (l:KGLocalEntity {namespace: $ns, document_id: u.document_id, local_id: u.local_id}) "
                "SET l.canonical_id = u.canonical_id, l.decision = u.decision, l.candidates_json = u.candidates_json "
                "WITH l, u OPTIONAL MATCH (l)-[old:RESOLVES_TO]->(:KGEntity) DELETE old "
                "WITH DISTINCT l, u "
                "MERGE (e:KGEntity {namespace: $ns, entity_id: u.canonical_id}) "
                "ON CREATE SET e.name = l.name, e.entity_type = l.entity_type "
                "CREATE (l)-[:RESOLVES_TO]->(e)",
                updates=updates,
            )
        self._run(query="MATCH (e:KGEntity {namespace: $ns}) WHERE NOT ()-[:RESOLVES_TO]->(e) DETACH DELETE e")
        self._run(query="MERGE (g:KGNamespace {namespace: $ns}) SET g.generation = randomUUID()")

    def _write_lexical(self, *, rows: DocumentRows, doc: str) -> None:
        """Write the document, sections and chunks."""
        self._run(
            query="MATCH (d:KGDocument {namespace: $ns, document_id: $doc}) UNWIND $rows AS r "
            f"CREATE (s:KGSection {{namespace: $ns, document_id: $doc, {_props(CHILD_COLUMNS['sections'])}}}) "
            "CREATE (d)-[:HAS_SECTION]->(s)",
            doc=doc,
            rows=rows.sections,
        )
        self._run(
            query="MATCH (s:KGSection {namespace: $ns, document_id: $doc}) WHERE s.parent_path_json IS NOT NULL "
            "MATCH (p:KGSection {namespace: $ns, document_id: $doc, path_json: s.parent_path_json}) "
            "CREATE (s)-[:PARENT]->(p)",
            doc=doc,
        )
        self._run(
            query="MATCH (d:KGDocument {namespace: $ns, document_id: $doc}) UNWIND $rows AS r "
            f"CREATE (c:KGChunk {{namespace: $ns, document_id: $doc, {_props(CHILD_COLUMNS['chunks'])}}}) "
            "CREATE (d)-[:HAS_CHUNK]->(c)",
            doc=doc,
            rows=rows.chunks,
        )
        self._run(
            query="MATCH (c:KGChunk {namespace: $ns, document_id: $doc}) WITH c ORDER BY c.sequence "
            "WITH collect(c) AS chunks UNWIND range(0, size(chunks) - 2) AS i "
            "WITH chunks[i] AS a, chunks[i + 1] AS b CREATE (a)-[:NEXT]->(b)",
            doc=doc,
        )
        self._run(
            query="MATCH (c:KGChunk {namespace: $ns, document_id: $doc}) WHERE c.section_path_json IS NOT NULL "
            "MATCH (s:KGSection {namespace: $ns, document_id: $doc, path_json: c.section_path_json}) "
            "CREATE (s)-[:CONTAINS_CHUNK]->(c)",
            doc=doc,
        )

    def _write_semantic(self, *, rows: DocumentRows, doc: str) -> None:
        """Write entities, mentions, facts, roles, groundings, aliases and support pairs."""
        self._run(
            query="MATCH (d:KGDocument {namespace: $ns, document_id: $doc}) UNWIND $rows AS r "
            f"CREATE (l:KGLocalEntity {{namespace: $ns, document_id: $doc, {_props(CHILD_COLUMNS['local_entities'])}}}) "
            "CREATE (d)-[:HAS_LOCAL_ENTITY]->(l) "
            "MERGE (e:KGEntity {namespace: $ns, entity_id: r.canonical_id}) "
            "ON CREATE SET e.name = r.name, e.entity_type = r.entity_type "
            "CREATE (l)-[:RESOLVES_TO]->(e)",
            doc=doc,
            rows=rows.local_entities,
        )
        self._run(
            query="UNWIND $rows AS r "
            "MATCH (l:KGLocalEntity {namespace: $ns, document_id: $doc, local_id: r.local_id}) "
            "MATCH (c:KGChunk {namespace: $ns, document_id: $doc, sequence: r.chunk_sequence}) "
            "CREATE (l)-[:MENTIONED_IN {quote: r.quote, quote_start: r.quote_start, quote_end: r.quote_end, "
            "source_refs_json: r.source_refs_json}]->(c)",
            doc=doc,
            rows=rows.mentions,
        )
        self._run(
            query="MATCH (d:KGDocument {namespace: $ns, document_id: $doc}) UNWIND $rows AS r "
            f"CREATE (f:KGFact {{namespace: $ns, document_id: $doc, {_props(CHILD_COLUMNS['facts'])}}}) "
            "CREATE (d)-[:HAS_FACT]->(f)",
            doc=doc,
            rows=rows.facts,
        )
        self._run(
            query="UNWIND $rows AS r "
            "MATCH (l:KGLocalEntity {namespace: $ns, document_id: $doc, local_id: r.local_id}) "
            "MATCH (f:KGFact {namespace: $ns, document_id: $doc, fact_id: r.fact_id}) "
            "CREATE (l)-[:ROLE {role: r.role, position: r.position}]->(f)",
            doc=doc,
            rows=rows.roles,
        )
        self._run(
            query="UNWIND $rows AS r "
            "MATCH (f:KGFact {namespace: $ns, document_id: $doc, fact_id: r.fact_id}) "
            "MATCH (c:KGChunk {namespace: $ns, document_id: $doc, sequence: r.chunk_sequence}) "
            "CREATE (f)-[:GROUNDED_IN {quote: r.quote, quote_start: r.quote_start, quote_end: r.quote_end, "
            "source_refs_json: r.source_refs_json}]->(c)",
            doc=doc,
            rows=rows.groundings,
        )
        self._run(
            query="MATCH (d:KGDocument {namespace: $ns, document_id: $doc}) UNWIND $rows AS r "
            f"CREATE (a:KGAlias {{namespace: $ns, document_id: $doc, {_props(CHILD_COLUMNS['aliases'])}}}) "
            "CREATE (d)-[:HAS_ALIAS]->(a) "
            "WITH a, r WHERE r.status = 'linked' "
            "MATCH (l:KGLocalEntity {namespace: $ns, document_id: $doc, local_id: r.local_id}) "
            "CREATE (a)-[:ALIAS_OF]->(l)",
            doc=doc,
            rows=rows.aliases,
        )
        self._run(
            query="UNWIND $rows AS r "
            "MATCH (a:KGLocalEntity {namespace: $ns, document_id: r.document_a, local_id: r.local_a}) "
            "MATCH (b:KGLocalEntity {namespace: $ns, document_id: r.document_b, local_id: r.local_b}) "
            "CREATE (a)-[:SAME_NAME_SUPPORT {name_key: r.name_key, revision_a: r.revision_a, chunk_a: r.chunk_a, "
            "revision_b: r.revision_b, chunk_b: r.chunk_b, score: r.score}]->(b)",
            rows=rows.support,
        )

    def _run(self, *, query: str, **params: Any) -> list[Row]:
        """Run one statement in the transaction."""
        return self._tx.run(query, ns=self._ns, **params).data()
