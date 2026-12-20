# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""A dual-branch vector and graph flow, from the merge to the derivative API.

The nodes after the branch run for real: ``graph_store`` on its file provider, ``merge`` and ``document_set``. The
vector sink and ``kg_extract`` are not run. The vector sink is a stand-in that hands its table on, as the real sink
does, and the extractor only appears as a node of the flow definition, with the knowledge columns it would add
already on the rows. The card is read back through the production derivative resolver, the library service and the
HTTP routes, all on DuckDB files in ``tmp_path``.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pyarrow as pa
import pytest
from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException as StarletteHTTPException

from docpipe.api.auth.dependencies import get_current_user, require_session
from docpipe.api.auth.models import User
from docpipe.api.auth.roles import Role
from docpipe.api.dependencies import get_derivative_resolver, get_document_library_service, get_document_set_service
from docpipe.api.middleware.error_handler import (
    docpipe_exception_handler,
    generic_exception_handler,
    http_exception_handler,
    validation_exception_handler,
)
from docpipe.api.routes.document_libraries import document_libraries_router
from docpipe.api.routes.document_sets import document_sets_router
from docpipe.core.assets.common.adapters.repositories.duckdb_asset_repository import DuckDBAssetRepository
from docpipe.core.assets.common.factories.asset_repository_factory import AssetRepositoryFactory
from docpipe.core.assets.derivatives.adapters.data_card_source_adapter import DataCardSourceAdapter
from docpipe.core.assets.derivatives.application.services.derivative_query_service import DerivativeQueryService
from docpipe.core.assets.derivatives.domain.models.derivative import DocumentSetDerivative
from docpipe.core.assets.document_libraries.application.services.document_library_service import (
    DocumentLibraryService,
)
from docpipe.core.assets.document_libraries.domain.models.document_library import DocumentLibrary
from docpipe.core.assets.document_sets.application.services.data_card_service import DataCardService
from docpipe.core.assets.document_sets.application.services.document_set_service import DocumentSetService
from docpipe.core.assets.document_sets.domain.models.data_card import DataCard, DataCardOperator
from docpipe.core.assets.document_sets.domain.models.document_set import DocumentSet
from docpipe.core.constants.constants import ExecutionStatus, Metrics
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.abstract_operator import AbstractOperator
from docpipe.core.operators.document_sets.document_set_operator import DocumentSetOperator
from docpipe.core.operators.functional.merge import MergeOperator
from docpipe.core.operators.graph.application.publisher import DocumentPublisher
from docpipe.core.operators.storage.graph_store_operator import GraphStoreOperator
from docpipe.exceptions.docpipe_exceptions import DocpipeException, FlowExecutionFailedException
from docpipe.storage.duck_db.duckdb_key_value_storage import DuckDBKeyValueStorage
from docpipe.utils.infrastructure import DocpipeConfigLoader
from tests.unit.operators.storage.graph_store.graph_documents import KeywordEmbedder, document_row, fact, table_of

pytestmark = pytest.mark.integration

VECTOR_SINK = "store_vectors"
GRAPH_SINK = "store_graph"
DOCUMENT_SET_NODE = "store_documents"
FIRST_RUN_START = 1_700_000_000
RETRY_START = 1_700_000_500
_FACTORY_PATH = "docpipe.core.job_management.adapters.config.job_management_factory.get_default_factory"

# Values that must never reach a derivative response: they sit in the node configs of the flow definition.
CANARIES = ("canary-password", "canary-host", "canary-index-key", "canary-extract-secret")
CARD_STATUS = OperatorConstants.DocumentSet.META_DATA_CARD_STATUS


@dataclass
class Clock:
    """The job run start time the document set reads, so a retry can be told from a first attempt."""

    start_time: int = FIRST_RUN_START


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


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path, monkeypatch) -> Iterator[Clock]:
    DocpipeConfigLoader.reset()
    monkeypatch.setenv("DOCPIPE_DATA_PATH", str(tmp_path / "data"))
    clock = Clock()
    monkeypatch.setattr(_FACTORY_PATH, lambda: _StatsFactory(clock))
    # The graph store resolves entities with an embedding model; a keyword embedder stands in for the provider.
    monkeypatch.setattr(
        "docpipe.core.operators.storage.graph_store_operator.create_embedder",
        lambda **_: KeywordEmbedder(["Acme"]),
    )
    yield clock
    DocpipeConfigLoader.reset()


@dataclass
class Outcome:
    """What one pass through the merge and the document set left behind."""

    merged: pa.Table | None = None
    document_set_id: str = ""
    stored: int = 0
    card_status: str = ""
    vector_metadata: dict[str, Any] = field(default_factory=dict)
    graph_metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def merged_ids(self) -> list[str]:
        return sorted(self.merged.column("id").to_pylist()) if self.merged is not None else []


class Pipeline:
    """One flow writing into one document set: its definition and the run of its nodes over hand-built rows."""

    def __init__(
        self,
        *,
        root: Path,
        namespace: str = "contracts",
        connection: str | None = None,
        set_name: str = "Contracts",
        flow_id: str = "dual-branch",
        vector: bool = True,
        acl: bool = False,
        embedding: bool = True,
        downstream_graph: bool = False,
    ) -> None:
        self.root = root
        self.namespace = namespace
        self.connection = connection
        self.set_name = set_name
        self.flow_id = flow_id
        self.vector = vector
        self.acl = acl
        self.embedding = embedding
        self.downstream_graph = downstream_graph
        self.database_path = str(root / "sets.duckdb")
        self.graph_path = str(root / f"graph-{namespace}.duckdb")

    # -- flow definition ---------------------------------------------------------------------------------------

    def graph_config(self) -> dict[str, Any]:
        config: dict[str, Any] = {
            "provider": "file",
            "namespace": self.namespace,
            "provider_config": {"storage_path": self.graph_path},
            "merge_above": 0.9,
        }
        if self.connection is not None:
            config["connection"] = self.connection
        if self.embedding:
            config |= {"embedding_provider": "litellm", "embedding_model": "test-embed"}
        return config

    def flow_definition(self) -> dict[str, Any]:
        parent = "chunk"
        nodes = [
            self._node("ingest", "ingest_source", {"provider": "filesystem", "provider_config": {"paths": ["./docs"]}}),
            self._node("chunk", "chunker", {"chunk_size": 512}, "ingest"),
        ]
        if self.acl:
            nodes.append(self._node("acl", "acl_operator", {}, "chunk"))
            parent = "acl"
        extract = self._node(
            "extract",
            "kg_extract",
            {"provider": "watsonx", "model_name": "granite-extract"},
            "branch" if self.vector else parent,
        )
        extract["config"]["provider_config"] = {"api_key": "canary-extract-secret"}  # pragma: allowlist secret
        if self.vector:
            nodes += [
                self._node("branch", "branching", {"branches": {"vector": {}, "graph": {}}}, parent),
                self._node(
                    "embed", "embeddings", {"provider": "litellm", "provider_config": {"model_id": "m"}}, "branch"
                ),
                self._node(
                    VECTOR_SINK,
                    "vectordb",
                    {
                        "provider": "opensearch",
                        "provider_config": {
                            "index_name": "chunks",
                            "host": "canary-host",
                            "password": "canary-password",  # pragma: allowlist secret
                            "api_key": "canary-index-key",  # pragma: allowlist secret
                        },
                    },
                    "embed",
                ),
            ]
        nodes += [extract, self._node(GRAPH_SINK, "graph_store", self.graph_config(), "extract")]
        last = GRAPH_SINK
        if self.vector:
            nodes.append(self._node("join", "merge", {"merge_type": "columns"}, VECTOR_SINK, GRAPH_SINK))
            last = "join"
        nodes.append(self._node(DOCUMENT_SET_NODE, "document_set", {}, last))
        if self.downstream_graph:
            late = {**self.graph_config(), "namespace": "downstream-namespace"}
            nodes.append(self._node("late_graph", "graph_store", late, DOCUMENT_SET_NODE))
        return {"name": self.flow_id, "dag": nodes}

    @staticmethod
    def _node(node_id: str, operator: str, config: dict[str, Any], *parents: str) -> dict[str, Any]:
        return {
            "id": node_id,
            "name": node_id,
            "operator": operator,
            "config": config,
            "input_edges": [{"node_id_ref": parent} for parent in parents],
        }

    # -- rows --------------------------------------------------------------------------------------------------

    def graph_table(self, *docs: str, source: str = "structure") -> pa.Table:
        """Rows as ``kg_extract`` would hand them to the graph store, each with one fact of the given source."""
        rows = []
        for doc in docs:
            facts = (
                [{**fact(doc, f"{doc}-f", "Acme Corp signs the lease."), "sources": [source]}] if self.embedding else []
            )
            rows.append(document_row(doc, facts=facts, semantic=self.embedding))
        return table_of(*rows)

    @staticmethod
    def vector_table(*docs: str) -> pa.Table:
        return pa.table({"id": list(docs), "embeddings": [[0.1, 0.2]] * len(docs)})

    # -- run ---------------------------------------------------------------------------------------------------

    def run(
        self,
        *,
        graph: Iterable[str],
        vector: Iterable[str] = (),
        source: str = "structure",
        job_run_id: str = "run-1",
        merge_type: str = "columns",
        vector_failed: Iterable[str] = (),
        graph_failed: Iterable[str] = (),
    ) -> Outcome:
        outcome = Outcome()
        graph_table = self.graph_table(*graph, source=source)
        with pytest.MonkeyPatch.context() as patch:
            if graph_failed:
                self._fail_graph_writes(patch=patch, documents=set(graph_failed))
            graph_out, outcome.graph_metadata = GraphStoreOperator(self.graph_config()).transform(graph_table)
        table = graph_out[0]
        if self.vector:
            table, outcome.vector_metadata = self._merge(
                graph=table,
                vector=self.vector_table(*vector),
                vector_failed=list(vector_failed),
                merge_type=merge_type,
            )
        outcome.merged = table
        store_config = {
            "document_set_name": self.set_name,
            "database_path": self.database_path,
            "id": DOCUMENT_SET_NODE,
            "job_id": "job-1",
            "job_run_id": job_run_id,
            "flow_id": self.flow_id,
            "flow_definition": self.flow_definition(),
        }
        _, metadata = DocumentSetOperator(store_config).transform(table)
        outcome.document_set_id = metadata[OperatorConstants.DocumentSet.META_DOCUMENT_SET_ID]
        outcome.stored = metadata[OperatorConstants.DocumentSet.META_STORED_DOCUMENTS]
        outcome.card_status = metadata[CARD_STATUS]
        return outcome

    def run_batches(self, *, batches: list[list[str]], **options: Any) -> Outcome:
        """Run one pass per micro-batch of one run, as the executor does, and return the last outcome."""
        outcome = Outcome()
        for batch in batches:
            outcome = self.run(graph=batch, vector=batch, **options)
        return outcome

    def _merge(
        self, *, graph: pa.Table, vector: pa.Table, vector_failed: list[str], merge_type: str
    ) -> tuple[pa.Table, dict[str, Any]]:
        # The vector sink hands its input on whatever the write did; a failed row is only recorded in its metadata.
        vector_metadata = AbstractOperator.create_base_metadata(total_docs_count=vector.num_rows)
        for doc in vector_failed:
            AbstractOperator.record_failed_document(
                metadata=vector_metadata, doc_id=doc, doc_name=f"{doc}.pdf", reason="index write failed"
            )
        merger = MergeOperator(
            {
                "merge_type": merge_type,
                "column_option": "inner_join",
                "input_links": [{"link_name": VECTOR_SINK}, {"link_name": GRAPH_SINK}],
            }
        )
        merged, _ = merger.transform(graph, tables={VECTOR_SINK: vector, GRAPH_SINK: graph})
        return merged[0], vector_metadata

    @staticmethod
    def _fail_graph_writes(*, patch: pytest.MonkeyPatch, documents: set[str]) -> None:
        real_publish = DocumentPublisher.publish

        def publish(self: DocumentPublisher, *, document: Any, timers: Any) -> Any:
            if document.document_id in documents:
                raise RuntimeError("injected graph write failure")
            return real_publish(self, document=document, timers=timers)

        patch.setattr(DocumentPublisher, "publish", publish)


class ReadSide:
    """The production services and routes over the files the pipelines wrote."""

    def __init__(self, *, root: Path) -> None:
        self.sets = AssetRepositoryFactory.create_repository(
            asset_type=DocumentSet,
            config_override={OperatorConstants.DocumentSet.DATABASE_PATH: str(root / "sets.duckdb")},
        )
        libraries_path = str(root / "libraries.duckdb")
        self.libraries = DocumentLibraryService(
            repository=DuckDBAssetRepository(
                asset_type=DocumentLibrary,
                key_value_storage=DuckDBKeyValueStorage(database_path=libraries_path),
                database_path=libraries_path,
            )
        )
        self.document_sets = DocumentSetService(
            metadata_repository=self.sets, data_store=Mock(), attachment_repository=Mock(get=Mock(return_value=None))
        )
        self.cards = DataCardService(repository=self.sets)
        self.resolver = DerivativeQueryService(
            source=DataCardSourceAdapter(
                data_card_service=self.cards,
                document_set_service=self.document_sets,
                document_library_service=self.libraries,
            )
        )
        self.client = self._client()

    def card(self, document_set_id: str) -> DataCard:
        return self.cards.get_card(document_set_id=document_set_id)

    def derivatives(self, document_set_id: str) -> DocumentSetDerivative:
        return self.resolver.get_for_document_set(document_set_id=document_set_id)

    def operators(self, document_set_id: str, operator_type: str) -> list[DataCardOperator]:
        card = self.card(document_set_id)
        return [
            operator
            for flow in card.flows
            for job in flow.details.jobs
            for run in job.runs
            for operator in run.operators
            if operator.type == operator_type
        ]

    def api(self, document_set_id: str) -> dict[str, Any]:
        response = self.client.get(f"/document-sets/{document_set_id}/derivatives")
        assert response.status_code == 200, response.text
        return response.json()

    def library_of(self, name: str, *document_set_ids: str) -> str:
        library_id = self.libraries.create_library(name=name).asset_id
        for document_set_id in document_set_ids:
            self.libraries.add_document_set(library_id=library_id, document_set_id=document_set_id)
        return library_id

    def listing(self, library_id: str) -> list[dict[str, Any]]:
        response = self.client.get(f"/document-libraries/{library_id}/document-sets")
        assert response.status_code == 200, response.text
        return response.json()["document_sets"]

    def _client(self) -> TestClient:
        app = FastAPI()
        app.include_router(document_sets_router, dependencies=[Depends(require_session)])
        app.include_router(document_libraries_router, dependencies=[Depends(require_session)])
        app.add_exception_handler(DocpipeException, docpipe_exception_handler)
        app.add_exception_handler(StarletteHTTPException, http_exception_handler)
        app.add_exception_handler(RequestValidationError, validation_exception_handler)
        app.add_exception_handler(Exception, generic_exception_handler)
        app.dependency_overrides[get_document_set_service] = lambda: self.document_sets
        app.dependency_overrides[get_document_library_service] = lambda: self.libraries
        app.dependency_overrides[get_derivative_resolver] = lambda: self.resolver
        app.dependency_overrides[get_current_user] = lambda: User(username="alice", roles=[Role.VIEWER])
        return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def pipeline(tmp_path) -> Pipeline:
    return Pipeline(root=tmp_path)


@pytest.fixture
def read(tmp_path) -> ReadSide:
    return ReadSide(root=tmp_path)


class TestDualBranchJoin:
    def test_only_ids_present_in_both_branches_reach_the_document_set(self, pipeline, read):
        outcome = pipeline.run(graph=["doc-1", "doc-2", "doc-3"], vector=["doc-1", "doc-2", "doc-4"])

        assert outcome.merged_ids == ["doc-1", "doc-2"]
        assert outcome.stored == 2
        assert outcome.card_status == "recorded"

    def test_a_row_lost_in_the_vector_branch_is_dropped_from_the_join(self, pipeline):
        outcome = pipeline.run(graph=["doc-1", "doc-2"], vector=["doc-1"])

        assert outcome.merged_ids == ["doc-1"]
        assert outcome.stored == 1

    def test_a_row_lost_in_the_graph_branch_is_dropped_from_the_join(self, pipeline):
        outcome = pipeline.run(graph=["doc-2"], vector=["doc-1", "doc-2"])

        assert outcome.merged_ids == ["doc-2"]
        assert outcome.stored == 1

    def test_the_join_holds_one_row_per_id_and_both_branch_columns(self, pipeline):
        outcome = pipeline.run(graph=["doc-1", "doc-2"], vector=["doc-2", "doc-1"])

        assert outcome.merged_ids == ["doc-1", "doc-2"]
        assert {"embeddings", "kg_facts", "chunked_content"} <= set(outcome.merged.column_names)

    def test_both_sinks_are_ancestors_and_a_graph_store_after_the_document_set_is_not_recorded(self, tmp_path, read):
        pipeline = Pipeline(root=tmp_path, downstream_graph=True)

        outcome = pipeline.run(graph=["doc-1"], vector=["doc-1"])

        card = read.card(outcome.document_set_id)
        (run,) = [run for flow in card.flows for job in flow.details.jobs for run in job.runs]
        assert [operator.type for operator in run.operators if operator.type in {"vectordb", "graph_store"}] == [
            "vectordb",
            "graph_store",
        ]
        (graph,) = read.derivatives(outcome.document_set_id).graph_stores
        assert graph.namespace == "contracts"
        assert [store.path for store in read.derivatives(outcome.document_set_id).vector_stores] == ["chunks"]


class TestSinkFailures:
    def test_a_vector_write_failure_keeps_the_joined_row_and_the_card_ancestor(self, pipeline, read):
        outcome = pipeline.run(graph=["doc-1", "doc-2"], vector=["doc-1", "doc-2"], vector_failed=["doc-2"])

        assert outcome.vector_metadata[Metrics.External.FAILED_DOCS_COUNT] == 1
        assert outcome.merged_ids == ["doc-1", "doc-2"]
        assert outcome.stored == 2
        derivative = read.derivatives(outcome.document_set_id)
        assert [store.path for store in derivative.vector_stores] == ["chunks"]
        assert [store.namespace for store in derivative.graph_stores] == ["contracts"]

    def test_a_graph_write_failure_keeps_the_joined_row_and_the_card_ancestor(self, pipeline, read):
        outcome = pipeline.run(graph=["doc-1", "doc-2"], vector=["doc-1", "doc-2"], graph_failed=["doc-2"])

        assert outcome.graph_metadata[Metrics.External.FAILED_DOCS_COUNT] == 1
        assert outcome.graph_metadata[Metrics.External.NODE_STATUS] == ExecutionStatus.COMPLETED_WITH_ERRORS.value
        assert outcome.merged_ids == ["doc-1", "doc-2"]
        assert outcome.stored == 2
        (graph,) = read.derivatives(outcome.document_set_id).graph_stores
        assert (graph.namespace, graph.retrievable) == ("contracts", True)


@pytest.mark.parametrize("micro_batching", [False, True], ids=["no-batching", "micro-batching"])
class TestRetries:
    @staticmethod
    def _attempt(*, pipeline: Pipeline, micro_batching: bool, source: str) -> Outcome:
        batches = [["doc-1"], ["doc-2"]] if micro_batching else [["doc-1", "doc-2"]]
        return pipeline.run_batches(batches=batches, source=source)

    def test_a_retry_replaces_the_run_and_keeps_its_start(self, pipeline, read, micro_batching, isolated_environment):
        first = self._attempt(pipeline=pipeline, micro_batching=micro_batching, source="structure")
        executed_at = read.card(first.document_set_id).flows[0].details.jobs[0].runs[0].executed_at
        isolated_environment.start_time = RETRY_START

        retry = self._attempt(pipeline=pipeline, micro_batching=micro_batching, source="open_llm")

        assert retry.document_set_id == first.document_set_id
        (flow,) = read.card(first.document_set_id).flows
        (job,) = flow.details.jobs
        (run,) = job.runs
        assert run.executed_at == executed_at
        assert job.documents.processed_count == 4
        assert [operator.type for operator in run.operators].count("graph_store") == 1
        (extraction,) = read.operators(first.document_set_id, "kg_extract")
        assert extraction.extraction.sources == ["open_llm", "structure"]
        (graph,) = read.derivatives(first.document_set_id).graph_stores
        assert graph.extraction.sources == ["open_llm", "structure"]

    def test_a_new_run_of_the_job_starts_with_its_own_sources(
        self, pipeline, read, micro_batching, isolated_environment
    ):
        first = self._attempt(pipeline=pipeline, micro_batching=micro_batching, source="structure")
        isolated_environment.start_time = RETRY_START

        pipeline.run_batches(batches=[["doc-1"]], source="open_llm", job_run_id="run-2")

        (graph,) = read.derivatives(first.document_set_id).graph_stores
        assert graph.extraction.sources == ["open_llm"]


class TestRowMerge:
    def test_disjoint_branches_are_stacked_and_both_sinks_stay_recorded(self, pipeline, read):
        outcome = pipeline.run(graph=["doc-1", "doc-2"], vector=["doc-3", "doc-4"], merge_type="rows")

        assert outcome.merged_ids == ["doc-1", "doc-2", "doc-3", "doc-4"]
        assert outcome.stored == 4
        derivative = read.derivatives(outcome.document_set_id)
        assert len(derivative.vector_stores) == len(derivative.graph_stores) == 1

    def test_overlapping_branches_fail_before_anything_is_stored(self, pipeline, read):
        with pytest.raises(FlowExecutionFailedException) as failure:
            pipeline.run(graph=["doc-1", "doc-2"], vector=["doc-2", "doc-3"], merge_type="rows")

        assert failure.value.status_code == 400
        assert read.sets.find_all() == []


class TestDerivativeApi:
    def test_the_default_connection_is_null_and_the_embedding_is_reported(self, pipeline, read):
        outcome = pipeline.run(graph=["doc-1"], vector=["doc-1"])

        (graph,) = read.derivatives(outcome.document_set_id).graph_stores
        body = read.api(outcome.document_set_id)

        assert graph.connection is None
        assert (graph.resolution.embedding.provider, graph.resolution.embedding.model_id) == ("litellm", "test-embed")
        assert body["graph_stores"] == [
            {
                "backend": "file",
                "connection": None,
                "namespace": "contracts",
                "extraction": {"provider": "watsonx", "model_id": "granite-extract", "sources": ["structure"]},
                "resolution": {
                    "strategy": "contextual",
                    "merge_above": 0.9,
                    "embedding": {"provider": "litellm", "model_id": "test-embed"},
                },
                "retrievable": True,
            }
        ]
        assert [store["path"] for store in body["vector_stores"]] == ["chunks"]

    def test_a_named_connection_is_reported_as_given(self, tmp_path, read):
        pipeline = Pipeline(root=tmp_path, connection="analytics")

        outcome = pipeline.run(graph=["doc-1"], vector=["doc-1"])

        assert read.api(outcome.document_set_id)["graph_stores"][0]["connection"] == "analytics"

    def test_lexical_resolution_has_no_embedding(self, tmp_path, read):
        pipeline = Pipeline(root=tmp_path, embedding=False)

        outcome = pipeline.run(graph=["doc-1"], vector=["doc-1"])

        (graph,) = read.api(outcome.document_set_id)["graph_stores"]
        assert graph["resolution"]["embedding"] is None
        assert graph["extraction"]["sources"] == []

    def test_no_secret_and_no_path_is_returned(self, tmp_path, read):
        pipeline = Pipeline(root=tmp_path, connection="analytics")
        outcome = pipeline.run(graph=["doc-1"], vector=["doc-1"])

        text = json.dumps(read.api(outcome.document_set_id))
        text += json.dumps(read.listing(read.library_of("Library", outcome.document_set_id)), default=str)

        for leaked in (*CANARIES, str(tmp_path), "storage_path", ".duckdb"):
            assert leaked not in text

    def test_access_control_is_reported_per_document_set(self, tmp_path, read):
        protected = Pipeline(root=tmp_path, set_name="Protected", flow_id="protected", acl=True).run(
            graph=["doc-1"], vector=["doc-1"]
        )
        open_set = Pipeline(root=tmp_path, set_name="Open", flow_id="open").run(graph=["doc-2"], vector=["doc-2"])
        unrecorded = str(read.sets.save(asset=DocumentSet(name="Unrecorded", storage_backend="duckdb")).asset_id)

        states = {
            name: read.api(document_set_id)
            for name, document_set_id in (
                ("protected", protected.document_set_id),
                ("open", open_set.document_set_id),
                ("unrecorded", unrecorded),
            )
        }

        assert {name: (body["acl_state"], body["acl_protected"]) for name, body in states.items()} == {
            "protected": ("protected", True),
            "open": ("unprotected", False),
            "unrecorded": ("unknown", True),
        }
        assert "doc-1" not in json.dumps(states) and "doc-2" not in json.dumps(states)


class TestSharedDocumentSet:
    @staticmethod
    def _two_targets(*, root: Path, vector: bool) -> str:
        """Fill one document set from two flows that write to different graph namespaces."""
        first = Pipeline(root=root, namespace="alpha", flow_id="flow-alpha", set_name="Shared", vector=vector)
        second = Pipeline(root=root, namespace="beta", flow_id="flow-beta", set_name="Shared", vector=vector)
        first.run(graph=["doc-1"], vector=["doc-1"])
        return second.run(graph=["doc-1"], vector=["doc-1"], job_run_id="run-2").document_set_id

    def test_the_set_resolves_to_both_targets_but_a_shared_library_listing_withholds_them(self, tmp_path, read):
        document_set_id = self._two_targets(root=tmp_path, vector=True)
        library_id = read.library_of("First", document_set_id)
        read.library_of("Second", document_set_id)

        assert sorted(graph.namespace for graph in read.derivatives(document_set_id).graph_stores) == ["alpha", "beta"]
        (listed,) = read.resolver.list_for_library(library_id=library_id)
        assert listed.graph_stores == []
        assert [(conflict.provider, conflict.kind) for conflict in listed.conflicts] == [
            ("file", "ambiguous_library_target")
        ]
        assert len(read.api(document_set_id)["graph_stores"]) == 2

    def test_a_graph_only_set_is_not_available_in_a_listing_while_its_targets_are_withheld(self, tmp_path, read):
        document_set_id = self._two_targets(root=tmp_path, vector=False)
        shared = read.library_of("First", document_set_id)
        read.library_of("Second", document_set_id)

        assert [entry["is_derivative_available"] for entry in read.listing(shared)] == [False]

    def test_a_graph_only_set_of_one_library_lists_both_targets_as_available(self, tmp_path, read):
        document_set_id = self._two_targets(root=tmp_path, vector=False)
        library_id = read.library_of("Alone", document_set_id)

        assert [entry["is_derivative_available"] for entry in read.listing(library_id)] == [True]
        (listed,) = read.resolver.list_for_library(library_id=library_id)
        assert sorted(graph.namespace for graph in listed.graph_stores) == ["alpha", "beta"]
