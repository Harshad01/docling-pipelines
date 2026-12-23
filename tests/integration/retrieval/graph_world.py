# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""A document library built through the real writers and read through the real retrieval stack.

Sources become Docling documents, are chunked by the real ``ChunkerOperator`` (structure preserved) and handed to
the real ``GraphStoreOperator`` and ``DocumentSetOperator``. The knowledge columns are built by hand in the Arrow
types of the extractor, because ``kg_extract`` is not part of this branch and no model is called. Reading goes
through the production derivative resolver, the DuckDB source reader, the target resolver and the graph tools.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pyarrow as pa
from docling_core.types.doc import BoundingBox, DocItemLabel, DoclingDocument, ProvenanceItem, Size

from docpipe.core.assets.common.adapters.repositories.duckdb_asset_repository import DuckDBAssetRepository
from docpipe.core.assets.common.factories.asset_repository_factory import AssetRepositoryFactory
from docpipe.core.assets.common.factories.attachment_repository_factory import AttachmentRepositoryFactory
from docpipe.core.assets.derivatives.adapters.data_card_source_adapter import DataCardSourceAdapter
from docpipe.core.assets.derivatives.application.services.derivative_query_service import DerivativeQueryService
from docpipe.core.assets.document_libraries.application.services.document_library_service import (
    DocumentLibraryService,
)
from docpipe.core.assets.document_libraries.domain.models.document_library import DocumentLibrary
from docpipe.core.assets.document_sets.adapters.duckdb.source_reader import DuckDBSourceReader
from docpipe.core.assets.document_sets.application.services.data_card_service import DataCardService
from docpipe.core.assets.document_sets.application.services.document_set_service import DocumentSetService
from docpipe.core.assets.document_sets.domain.models.document_set import DocumentSet
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.document_sets.document_set_operator import DocumentSetOperator
from docpipe.core.operators.functional.chunker import ChunkerOperator
from docpipe.core.operators.graph.application.context_scoring import ContextScorer
from docpipe.core.operators.graph.application.publisher import DocumentPublisher
from docpipe.core.operators.graph.domain.arrow_schema import KG_COLUMN_TYPES
from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.operators.storage.graph_store_operator import GraphStoreOperator
from docpipe.core.retrieval.agent.agent_runner import RetrievalAgentRunner
from docpipe.core.retrieval.agent.graph_call_executor import GraphCallExecutor, GraphCallResult
from docpipe.core.retrieval.agent.graph_citations import GraphCitations
from docpipe.core.retrieval.agent.graph_extension import GraphExtension
from docpipe.core.retrieval.application.chunk_binding import AttachmentChunkBinding
from docpipe.core.retrieval.application.evidence_assembly import EvidenceAssemblyService
from docpipe.core.retrieval.application.graph_connections import GraphConnectionMap
from docpipe.core.retrieval.application.graph_ledger import GraphLedger
from docpipe.core.retrieval.application.graph_revalidation import GraphRevalidator, Revalidated
from docpipe.core.retrieval.application.graph_target_initializer import GraphInitialization, GraphTargetInitializer
from docpipe.core.retrieval.application.graph_target_resolution import GraphTargetResolver
from docpipe.core.retrieval.application.source_recovery import SourceRecoveryService
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.embedding_allowlist import EmbeddingAllowlist
from docpipe.core.retrieval.factories.graph_reader_factory import open_graph_reader
from docpipe.storage import StorageFactory
from docpipe.storage.duck_db.duckdb_key_value_storage import DuckDBKeyValueStorage
from tests.fixtures.docling_structure.chunking import hybrid_chunker
from tests.unit.core.retrieval.agent.fake_llm import limits
from tests.unit.core.retrieval.application.fakes import LOCAL_PRINCIPAL
from tests.unit.core.retrieval.vector_fakes import (
    FakeEmbedder,
    FakeResolver,
    FakeSearcher,
    allowlist,
    connections,
    vector_store,
)
from tests.unit.core.retrieval.vector_fakes import derivative as vector_derivative
from tests.unit.operators.storage.graph_store.graph_documents import KeywordEmbedder, alias, entity, evidence, fact

CALLER = "reader"
STRANGER = "someone-else"
RESERVED = frozenset({LOCAL_PRINCIPAL})
NEO4J_ENV = ("KG_TEST_NEO4J_URI", "KG_TEST_NEO4J_USER", "KG_TEST_NEO4J_PASSWORD")
NEO4J_OTHER_ENV = ("KG_TEST_NEO4J_OTHER_URI", "KG_TEST_NEO4J_OTHER_PASSWORD")
# The read side demands all three diagnostic arrays in the attribute envelope.
ENVELOPE = (
    '{"literals":{},"time":null,"diagnostics":{"rejected_roles":[],"value_checks":[],"conflicting_proposals":[]}}'
)
CHUNK_TOKENS = 12
EMBEDDINGS = {"allowed_models": {"litellm": ["test-embed"]}}


@dataclass(frozen=True)
class Party:
    """An entity the extractor found; its name must occur verbatim in one chunk."""

    local_id: str
    name: str
    entity_type: str = "ORG"


@dataclass(frozen=True)
class Claim:
    """A fact; its statement must occur verbatim in one chunk and is the quote of its evidence."""

    fact_id: str
    statement: str
    roles: tuple[tuple[str, str], ...] = ()
    predicate: str = "supplies"


@dataclass(frozen=True)
class Nickname:
    """An alias; ``quote`` must contain both names and occur verbatim in one chunk."""

    local_id: str
    short: str
    full: str
    quote: str


@dataclass(frozen=True)
class Source:
    """One source document: paragraphs (one chunk each) and what the extractor made of them."""

    doc_id: str
    paragraphs: tuple[str, ...]
    parties: tuple[Party, ...] = ()
    claims: tuple[Claim, ...] = ()
    nicknames: tuple[Nickname, ...] = ()
    users: tuple[str, ...] | None = None


@dataclass(frozen=True)
class GraphTarget:
    """One graph database: how the writer reaches it and how the server config maps it for readers."""

    backend: str
    namespace: str
    writer: dict[str, Any]
    reader: dict[str, Any]


def file_target(*, root: Path, namespace: str, name: str = "graph") -> GraphTarget:
    path = str(root / f"{name}.duckdb")
    return GraphTarget(
        backend="file", namespace=namespace, writer={"storage_path": path}, reader={"storage_path": path}
    )


def neo4j_target(*, namespace: str, other: bool = False) -> GraphTarget:
    """A Neo4j target; the reader side names the variables, so no credential is written into the config."""
    uri_name, password_name = NEO4J_OTHER_ENV if other else (NEO4J_ENV[0], NEO4J_ENV[2])
    database = os.environ.get("KG_TEST_NEO4J_DATABASE", "neo4j")
    writer = {
        "uri": os.environ[uri_name],
        "username": os.environ[NEO4J_ENV[1]],
        "password": os.environ[password_name],
        "database": database,
    }
    reader = {
        "uri": f"${{{uri_name}}}",
        "username": f"${{{NEO4J_ENV[1]}}}",
        "password": f"${{{password_name}}}",
        "database": database,
    }
    return GraphTarget(backend="neo4j", namespace=namespace, writer=writer, reader=reader)


def neo4j_configured(*, other: bool = False) -> bool:
    names = (*NEO4J_ENV, *(NEO4J_OTHER_ENV if other else ()))
    return all(os.environ.get(name) for name in names)


def drop_neo4j_namespace(*, target: GraphTarget) -> None:
    from neo4j import GraphDatabase

    with GraphDatabase.driver(
        target.writer["uri"], auth=(target.writer["username"], target.writer["password"])
    ) as driver:
        driver.execute_query(
            "MATCH (n) WHERE n.namespace = $ns DETACH DELETE n",
            ns=target.namespace,
            database_=target.writer["database"],
        )


def docling_json(*, paragraphs: Sequence[str]) -> str:
    """A DoclingDocument with one page per paragraph, so each chunk carries native page provenance."""
    document = DoclingDocument(name="source")
    for page_no in range(1, len(paragraphs) + 1):
        document.add_page(page_no=page_no, size=Size(width=600, height=800))
    heading = document.add_heading(text="Agreement", level=1, prov=_prov(page_no=1, length=len("Agreement")))
    for page_no, text in enumerate(paragraphs, start=1):
        document.add_text(
            label=DocItemLabel.TEXT, text=text, prov=_prov(page_no=page_no, length=len(text)), parent=heading
        )
    return document.model_dump_json()


def _prov(*, page_no: int, length: int) -> ProvenanceItem:
    return ProvenanceItem(page_no=page_no, bbox=BoundingBox(l=0, t=0, r=10, b=10), charspan=(0, length))


def chunk_documents(*, sources: Sequence[Source]) -> pa.Table:
    """Run the real chunker over the sources; the word tokenizer keeps the run free of a model download."""
    table = pa.table(
        {
            "id": [source.doc_id for source in sources],
            "name": [f"{source.doc_id}.pdf" for source in sources],
            "content": [" ".join(source.paragraphs) for source in sources],
            "content_json": [docling_json(paragraphs=source.paragraphs) for source in sources],
        }
    )
    with patch.object(ChunkerOperator, "_get_docling_chunker", return_value=hybrid_chunker(max_tokens=CHUNK_TOKENS)):
        chunked, _ = ChunkerOperator({"chunk_type": "hybrid", "doc_column": "content"}).transform(table)
    return chunked[0]


def _locate(*, chunks: list[dict[str, Any]], quote: str) -> dict[str, Any]:
    """Evidence of a quote in the first chunk that holds it."""
    for chunk in chunks:
        start = chunk["chunk"].find(quote)
        if start >= 0:
            return {"chunk_sequence_number": chunk["chunk_sequence_number"], "quote_start": start}
    raise AssertionError("the quote is in no chunk of the document")


def _evidence(*, doc_id: str, chunks: list[dict[str, Any]], quote: str) -> dict[str, Any]:
    found = _locate(chunks=chunks, quote=quote)
    item = evidence(doc_id, found["chunk_sequence_number"], quote)
    return {**item, "quote_start": found["quote_start"], "quote_end": found["quote_start"] + len(quote)}


def with_knowledge(*, chunked: pa.Table, sources: Sequence[Source]) -> pa.Table:
    """Add the ACL, revision and knowledge columns the way the extractor and the ACL operator leave them."""
    by_id = {source.doc_id: source for source in sources}
    columns: dict[str, list[Any]] = {
        "allowed_users": [],
        "modified_time": [],
        "doc_id_hash": [],
        "kg_entities": [],
        "kg_facts": [],
        "kg_aliases": [],
        "kg_chunk_status": [],
    }
    for row in chunked.to_pylist():
        source = by_id[row["id"]]
        chunks = row["chunked_content"]
        doc_id = source.doc_id
        columns["allowed_users"].append(None if source.users is None else list(source.users))
        columns["modified_time"].append(1)
        columns["doc_id_hash"].append(sha256("\n".join(source.paragraphs).encode()).hexdigest())
        columns["kg_entities"].append(
            [
                entity(doc_id, party.local_id, party.name, party.name, entity_type=party.entity_type)
                | {"evidence": [_evidence(doc_id=doc_id, chunks=chunks, quote=party.name)]}
                for party in source.parties
            ]
        )
        columns["kg_facts"].append(
            [
                fact(
                    doc_id,
                    claim.fact_id,
                    claim.statement,
                    roles=claim.roles,
                    evidence_items=[_evidence(doc_id=doc_id, chunks=chunks, quote=claim.statement)],
                    attributes=ENVELOPE,
                )
                | {"predicate": claim.predicate}
                for claim in source.claims
            ]
        )
        columns["kg_aliases"].append(
            [
                alias(doc_id, nick.local_id, nick.short, nick.full, nick.quote)
                | {"evidence": _evidence(doc_id=doc_id, chunks=chunks, quote=nick.quote)}
                for nick in source.nicknames
            ]
        )
        columns["kg_chunk_status"].append(
            [
                {
                    "chunk_sequence_number": chunk["chunk_sequence_number"],
                    "status": "extracted",
                    "sources": [],
                    "accepted_facts": 0,
                    "flagged_facts": 0,
                    "reason": None,
                }
                for chunk in chunks
            ]
        )
    table = chunked
    types = {"allowed_users": pa.list_(pa.string()), "modified_time": pa.int64(), "doc_id_hash": pa.string()}
    for name, values in columns.items():
        table = table.append_column(name, pa.array(values, types.get(name) or KG_COLUMN_TYPES[name]))
    return table


@dataclass
class Clock:
    start_time: int = 1_700_000_000


class _StatsService:
    def __init__(self, clock: Clock) -> None:
        self._clock = clock

    def get_job_run_stats(self, *, job_run_id: str) -> Any:
        return Mock(start_time=self._clock.start_time)


class _StatsFactory:
    def __init__(self, clock: Clock) -> None:
        self._clock = clock

    def create_job_stats_service(self) -> _StatsService:
        return _StatsService(self._clock)


@contextmanager
def writer_environment(*, keywords: Sequence[str]) -> Iterator[None]:
    """Stand-ins for the services a writer run reaches outside this process: job stats and the embedding model."""
    stats = "docpipe.core.job_management.adapters.config.job_management_factory.get_default_factory"
    embedder = "docpipe.core.operators.storage.graph_store_operator.create_embedder"
    with patch(stats, lambda: _StatsFactory(Clock())), patch(embedder, lambda **_: KeywordEmbedder(list(keywords))):
        yield


@contextmanager
def _failing_publish(*, document_ids: set[str]) -> Iterator[None]:
    """Make the graph write of the named documents fail, as an unreachable store would."""
    publish = DocumentPublisher.publish

    def failing(self: DocumentPublisher, *, document: Any, timers: Any) -> Any:
        if document.document_id in document_ids:
            raise RuntimeError("injected graph write failure")
        return publish(self, document=document, timers=timers)

    with patch.object(DocumentPublisher, "publish", failing):
        yield


def _node(*, node_id: str, operator: str, config: dict[str, Any], parent: str | None = None) -> dict[str, Any]:
    return {
        "id": node_id,
        "name": node_id,
        "operator": operator,
        "config": config,
        "input_edges": [] if parent is None else [{"node_id_ref": parent}],
    }


@dataclass
class SetWriter:
    """One flow filling one document set: chunker, ACL flag, extractor node, graph store, document set."""

    root: Path
    target: GraphTarget
    set_name: str
    protected: bool
    connection: str | None = None
    keywords: tuple[str, ...] = ("Northwind",)

    @property
    def database_path(self) -> str:
        return str(self.root / "sets.duckdb")

    def graph_config(self) -> dict[str, Any]:
        config: dict[str, Any] = {
            "provider": self.target.backend,
            "namespace": self.target.namespace,
            "provider_config": self.target.writer,
            "merge_above": 0.9,
            "embedding_provider": "litellm",
            "embedding_model": "test-embed",
        }
        if self.connection is not None:
            config["connection"] = self.connection
        return config

    def flow_definition(self) -> dict[str, Any]:
        nodes = [
            _node(
                node_id="ingest",
                operator="ingest_source",
                config={"provider": "filesystem", "provider_config": {"paths": ["./docs"]}},
            ),
            _node(node_id="chunk", operator="chunker", config={"chunk_size": 512}, parent="ingest"),
        ]
        parent = "chunk"
        if self.protected:
            nodes.append(_node(node_id="acl", operator="acl_operator", config={}, parent="chunk"))
            parent = "acl"
        nodes += [
            _node(
                node_id="extract",
                operator="kg_extract",
                config={"provider": "watsonx", "model_name": "granite-extract"},
                parent=parent,
            ),
            _node(node_id="store_graph", operator="graph_store", config=self.graph_config(), parent="extract"),
            _node(node_id="store_documents", operator="document_set", config={}, parent="store_graph"),
        ]
        return {"name": f"flow-{self.set_name}", "dag": nodes}

    def run(self, *, sources: Sequence[Source], job_run_id: str = "run-1", graph_fails_for: Sequence[str] = ()) -> str:
        """Chunk, write the graph, store the document set; return the document set id.

        ``graph_fails_for`` names documents whose graph write fails while the document set still takes the new row.
        """
        table = with_knowledge(chunked=chunk_documents(sources=sources), sources=sources)
        with writer_environment(keywords=self.keywords), _failing_publish(document_ids=set(graph_fails_for)):
            graph_out, graph_metadata = GraphStoreOperator(self.graph_config()).transform(table)
            assert graph_metadata["failed_docs_count"] == len(graph_fails_for), graph_metadata["failed_docs"]
            _, metadata = DocumentSetOperator(
                {
                    "document_set_name": self.set_name,
                    "database_path": self.database_path,
                    "id": "store_documents",
                    "job_id": f"job-{self.set_name}",
                    "job_run_id": job_run_id,
                    "flow_id": f"flow-{self.set_name}",
                    "flow_definition": self.flow_definition(),
                }
            ).transform(graph_out[0])
        return metadata[OperatorConstants.DocumentSet.META_DOCUMENT_SET_ID]

    def delete_from_graph(self, *, document_id: str) -> None:
        """The graph side of a source deletion, through the publisher the operator uses for soft-deleted ids."""
        from docpipe.core.operators.graph.factories.graph_store_factory import create_graph_store

        store = create_graph_store(
            provider=self.target.backend, provider_config=self.target.writer, namespace=self.target.namespace
        )
        try:
            DocumentPublisher(store=store, scorer=ContextScorer(embedder=None, merge_above=0.9)).delete(
                document_id=document_id
            )
        finally:
            store.close()


class ReadSide:
    """The production derivative resolver and DuckDB source reader over the files the writers left."""

    def __init__(self, *, root: Path) -> None:
        database_path = str(root / "sets.duckdb")
        self.sets = AssetRepositoryFactory.create_repository(
            asset_type=DocumentSet, config_override={OperatorConstants.DocumentSet.DATABASE_PATH: database_path}
        )
        libraries_path = str(root / "libraries.duckdb")
        self.libraries = DocumentLibraryService(
            repository=DuckDBAssetRepository(
                asset_type=DocumentLibrary,
                key_value_storage=DuckDBKeyValueStorage(database_path=libraries_path),
                database_path=libraries_path,
            )
        )
        attachments = AttachmentRepositoryFactory.create(
            adapter_name="duckdb", config={OperatorConstants.DocumentSet.DATABASE_PATH: database_path}
        )
        self.storage = StorageFactory.create_table_storage(storage_type="duckdb", database_path=database_path)
        self.attachments = attachments
        self.source = DuckDBSourceReader(table_storage=self.storage, attachment_repository=attachments)
        self.cards = DataCardService(repository=self.sets)
        self.resolver = DerivativeQueryService(
            source=DataCardSourceAdapter(
                data_card_service=self.cards,
                document_set_service=DocumentSetService(
                    metadata_repository=self.sets, data_store=Mock(), attachment_repository=attachments
                ),
                document_library_service=self.libraries,
            )
        )

    def library_of(self, name: str, *document_set_ids: str) -> str:
        library_id = self.libraries.create_library(name=name).asset_id
        for document_set_id in document_set_ids:
            self.libraries.add_document_set(library_id=library_id, document_set_id=document_set_id)
        return library_id

    def set_acl_flag(self, *, document_set_id: str, flag: bool | None) -> None:
        """Set what the data card says about carried-over source ACLs: True protected, False open, None unknown."""
        document_set = self.sets.find_by_id(asset_id=document_set_id)
        assert document_set is not None
        card = document_set.data_card
        assert card is not None
        card.propagate_source_acls = flag
        document_set.data_card = card
        self.sets.update(asset=document_set)

    def attachment_chunk(self, *, document_set_id: str, document_id: str, sequence: int) -> dict[str, Any]:
        """One chunk exactly as the document set stores it for retrieval."""
        row = self._rows(document_set_id=document_set_id)[document_id]
        return next(chunk for chunk in json.loads(row["chunked_content"]) if chunk["chunk_sequence_number"] == sequence)

    def amend_chunk(self, *, document_set_id: str, document_id: str, sequence: int, suffix: str) -> None:
        """Change a stored chunk without changing the document hash, as a re-chunking under the same content would."""
        table = self._table(document_set_id=document_set_id)
        rows = table.to_pylist()
        for row in rows:
            if row["id"] == document_id:
                chunks = json.loads(row["chunked_content"])
                next(chunk for chunk in chunks if chunk["chunk_sequence_number"] == sequence)["chunk"] += suffix
                row["chunked_content"] = json.dumps(chunks, separators=(",", ":"))
        self.storage.upsert_data(
            table_name=self._table_name(document_set_id=document_set_id),
            data=pa.Table.from_pylist(rows, schema=table.schema),
        )

    def set_allowed_users(self, *, document_set_id: str, document_id: str, users: list[str]) -> None:
        """Change who the document set lets read one document."""
        self.storage.execute_query(
            query=f'UPDATE "{self._table_name(document_set_id=document_set_id)}" SET "allowed_users" = ? WHERE "id" = ?',
            params=[users, document_id],
        )

    def delete_attachment_row(self, *, document_set_id: str, document_id: str) -> None:
        """The document-set side of a source deletion."""
        self.storage.execute_query(
            query=f'DELETE FROM "{self._table_name(document_set_id=document_set_id)}" WHERE "id" = ?',
            params=[document_id],
        )

    def _table_name(self, *, document_set_id: str) -> str:
        reference = self.attachments.get(asset_id=document_set_id)
        assert reference is not None
        return reference.details["table_name"]

    def _table(self, *, document_set_id: str) -> pa.Table:
        return self.storage.read_data(table_name=self._table_name(document_set_id=document_set_id))

    def _rows(self, *, document_set_id: str) -> dict[str, dict[str, Any]]:
        return {row["id"]: row for row in self._table(document_set_id=document_set_id).to_pylist()}


def target_resolver(*, read: ReadSide, graph_stores: dict[str, Any]) -> GraphTargetResolver:
    """The production target resolver over this read side and a server connection map."""
    return GraphTargetResolver(
        resolver=read.resolver,
        membership=read.source,
        connections=GraphConnectionMap(graph_stores=graph_stores),
        allowlist=EmbeddingAllowlist.from_config(embeddings=EMBEDDINGS),
        reserved_principals=RESERVED,
    )


def agent_runner(*, read: ReadSide, graph_stores: dict[str, Any], llm: Any) -> RetrievalAgentRunner:
    """The agent loop with the real graph arm; the vector side holds no store, so every answer is a graph answer."""
    extension = GraphExtension.create(
        resolver=target_resolver(read=read, graph_stores=graph_stores),
        open_reader=open_graph_reader,
        source_reader=read.source,
        reserved_principals=RESERVED,
        max_evidence_chars=30_000,
        max_result_chars=8_000,
    )
    retriever = VectorRetriever(
        resolver=FakeResolver(vector_derivative(vector_store(), set_id="set-open")),
        connections=connections(),
        allowlist=allowlist(),
        embedder=FakeEmbedder(),
        searchers={"opensearch": FakeSearcher(hits={"index-1": []})},
    )
    return RetrievalAgentRunner(llm=llm, retriever=retriever, limits=limits(), extension=extension)


class _ReleasableReader:
    """Delegates to a graph reader that can be closed and reopened under the same handle.

    A file graph is one DuckDB file: while a reader holds it read-only, no writer of the same process can open it.
    Releasing the reader around a graph write stands in for a writer in another process, which a live run survives.
    """

    def __init__(self, *, opener: Callable[[], Any]) -> None:
        self._opener = opener
        self._reader = opener()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._reader, name)

    def release(self) -> None:
        self._reader.close()

    def reacquire(self) -> None:
        self._reader = self._opener()

    def close(self) -> None:
        self._reader.close()


@dataclass
class Session:
    """The graph tools of one library for one caller: what a run holds, without a model in front of it."""

    read: ReadSide
    library_id: str
    graph_stores: dict[str, Any]
    caller: str = CALLER
    resolver: GraphTargetResolver = field(init=False)
    initialization: GraphInitialization = field(init=False)
    ledger: GraphLedger = field(init=False)
    executor: GraphCallExecutor = field(init=False)
    revalidator: GraphRevalidator = field(init=False)
    readers: list[_ReleasableReader] = field(default_factory=list, init=False)

    def __post_init__(self) -> None:
        self.resolver = target_resolver(read=self.read, graph_stores=self.graph_stores)
        self.initialization = GraphTargetInitializer(resolver=self.resolver, open_reader=self._open_reader).initialize(
            library_id=self.library_id, caller=self.caller, deadline=CallDeadline.start()
        )
        verifier = AttachmentChunkBinding(caller=self.caller, reader=self.read.source, reserved_principals=RESERVED)
        assembly = EvidenceAssemblyService(
            recovery=SourceRecoveryService(caller=self.caller, reader=self.read.source, reserved_principals=RESERVED)
        )
        self.ledger = GraphLedger()
        handles = self.initialization.handles
        self.executor = GraphCallExecutor(
            handles=handles,
            resolver=self.resolver,
            verifier=verifier,
            assembly=assembly,
            ledger=self.ledger,
            library_id=self.library_id,
            caller=self.caller,
        )
        self.revalidator = GraphRevalidator(
            handles=handles,
            resolver=self.resolver,
            verifier=verifier,
            assembly=assembly,
            library_id=self.library_id,
            caller=self.caller,
        )

    @property
    def graph_ids(self) -> list[str]:
        return list(self.initialization.handles.graph_ids())

    @contextmanager
    def graph_writes_allowed(self) -> Iterator[None]:
        """Let a writer change the graph while this run is open; the run reads the new state afterwards."""
        for reader in self.readers:
            reader.release()
        try:
            yield
        finally:
            for reader in self.readers:
                reader.reacquire()

    def call(self, tool: str, *, graph: int = 0, **arguments: Any) -> GraphCallResult:
        return self.executor.execute(
            tool=tool,  # type: ignore[arg-type]
            raw_arguments={"graph_id": self.graph_ids[graph], **arguments},
            deadline=CallDeadline.start(),
        )

    def final(self) -> tuple[Revalidated, GraphCitations]:
        """Revalidate everything the run was shown against the library as it is now, as delivery does."""
        checked = self.revalidator.revalidate(
            facts=self.ledger.facts(),
            lookups=self.ledger.lookups(),
            chunks=self.ledger.chunks(),
            deadline=CallDeadline.start(),
        )
        return checked, GraphCitations.from_revalidated(checked=checked)

    def close(self) -> None:
        self.ledger.close()
        self.initialization.handles.close()

    def _open_reader(self, *, connection: Any, namespace: str) -> _ReleasableReader:
        reader = _ReleasableReader(opener=lambda: open_graph_reader(connection=connection, namespace=namespace))
        self.readers.append(reader)
        return reader
