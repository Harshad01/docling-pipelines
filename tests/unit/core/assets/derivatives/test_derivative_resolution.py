# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for DerivativeResolution."""

import json
from dataclasses import fields
from pathlib import Path

import pytest

from docpipe.core.assets.derivatives.application.services.derivative_resolution import DerivativeResolution
from docpipe.core.assets.derivatives.domain.models.derivative import (
    AclState,
    ColumnMapping,
    DerivativeConflict,
    EmbeddingSpec,
    GraphExtractionSpec,
    GraphResolutionEmbeddingSpec,
)
from docpipe.core.assets.document_sets.domain.models.data_card import (
    DataCard,
    DataCardDerivativeStore,
    DataCardEmbedding,
    DataCardExtractionDetails,
    DataCardFeatureMapping,
    DataCardFlow,
    DataCardFlowDetails,
    DataCardGraphEmbedding,
    DataCardGraphResolution,
    DataCardJob,
    DataCardOperator,
    DataCardRun,
)

_ENTERPRISE_FIXTURE = Path(__file__).resolve().parents[1] / "document_sets" / "fixtures" / "enterprise_data_card.json"


def _embedding(
    *,
    feature: str = "embeddings",
    model_id: str | None = "model-a",
    provider: str | None = "watsonx",
    embedding_type: str | None = "dense",
    dimension_size: int | None = 768,
) -> DataCardOperator:
    return DataCardOperator(
        type="embeddings",
        node_id="embed",
        embeddings=[
            DataCardEmbedding(
                type=embedding_type,
                provider=provider,
                model_id=model_id,
                feature=feature,
                dimension_size=dimension_size,
            )
        ],
    )


def _vectordb(
    *,
    provider: str = "opensearch",
    path: str = "docs",
    connection: str | None = None,
    add_sparse_vector: bool | None = None,
    feature_mappings: list[DataCardFeatureMapping] | None = None,
) -> DataCardOperator:
    return DataCardOperator(
        type="vectordb",
        node_id="index",
        derivative_store=DataCardDerivativeStore(
            name=provider,
            path=path,
            connection=connection,
            add_sparse_vector=add_sparse_vector,
            feature_mappings=feature_mappings,
        ),
    )


def _graph_store(
    *,
    node_id: str = "graph",
    backend: str = "neo4j",
    namespace: str = "kb",
    connection: str | None = None,
    merge_above: float = 0.88,
    embedding: DataCardGraphEmbedding | None = None,
    producers: list[str] | None = None,
    retrievable: bool | None = True,
) -> DataCardOperator:
    return DataCardOperator(
        type="graph_store",
        node_id=node_id,
        derivative_store=DataCardDerivativeStore(
            name=backend,
            path=namespace,
            connection=connection,
            resolution=DataCardGraphResolution(merge_above=merge_above, embedding=embedding),
            retrievable=retrievable,
            producing_extraction_node_ids=producers or [],
        ),
    )


def _kg_extract(*, node_id: str = "extract", model_id: str | None = "model-a") -> DataCardOperator:
    return DataCardOperator(
        type="kg_extract",
        node_id=node_id,
        extraction=DataCardExtractionDetails(provider="watsonx", model_id=model_id, sources=["open_llm", "structure"]),
    )


def _run(*, executed_at: str, operators: list[DataCardOperator], run_id: str = "r1") -> DataCardRun:
    return DataCardRun(id=run_id, executed_at=executed_at, operators=operators)


def _flow(*, flow_id: str, runs: list[DataCardRun]) -> DataCardFlow:
    return DataCardFlow(
        type="docpipe_flow",
        details=DataCardFlowDetails(id=flow_id, name=flow_id, jobs=[DataCardJob(id="job-1", runs=runs)]),
    )


class TestRunSelectionAndDeduplication:
    """Latest run per flow, union, de-duplication, and connection labels."""

    def test_older_run_of_same_flow_is_ignored(self) -> None:
        older = DataCardRun(id="r1", executed_at="2026-01-01T00:00:00Z", operators=[_vectordb(path="docs_old")])
        newer = DataCardRun(id="r2", executed_at="2026-01-02T00:00:00Z", operators=[_vectordb(path="docs_new")])
        card = DataCard(flows=[_flow(flow_id="f1", runs=[older, newer])])

        result = DerivativeResolution.resolve(card=card)

        assert [s.path for s in result.vector_stores] == ["docs_new"]

    def test_unparsable_timestamp_sorts_as_oldest(self) -> None:
        bad_ts = DataCardRun(id="r1", executed_at="not-a-timestamp", operators=[_vectordb(path="docs_old")])
        valid = DataCardRun(id="r2", executed_at="2026-01-01T00:00:00Z", operators=[_vectordb(path="docs_new")])
        card = DataCard(flows=[_flow(flow_id="f1", runs=[bad_ts, valid])])

        result = DerivativeResolution.resolve(card=card)

        assert [s.path for s in result.vector_stores] == ["docs_new"]

    def test_two_flows_write_different_stores(self) -> None:
        card = DataCard(
            flows=[
                _flow(
                    flow_id="f1",
                    runs=[DataCardRun(id="r1", executed_at="2026-01-01T00:00:00Z", operators=[_vectordb(path="a")])],
                ),
                _flow(
                    flow_id="f2",
                    runs=[DataCardRun(id="r2", executed_at="2026-01-02T00:00:00Z", operators=[_vectordb(path="b")])],
                ),
            ]
        )

        result = DerivativeResolution.resolve(card=card)

        assert [s.path for s in result.vector_stores] == ["b", "a"]

    def test_same_store_from_two_flows_keeps_newest_run(self) -> None:
        older = DataCardRun(
            id="r1",
            executed_at="2026-01-01T00:00:00Z",
            operators=[_embedding(model_id="old-model", dimension_size=384), _vectordb(path="docs")],
        )
        newer = DataCardRun(
            id="r2",
            executed_at="2026-01-02T00:00:00Z",
            operators=[_embedding(model_id="new-model", dimension_size=768), _vectordb(path="docs")],
        )
        card = DataCard(flows=[_flow(flow_id="f1", runs=[older]), _flow(flow_id="f2", runs=[newer])])

        result = DerivativeResolution.resolve(card=card)

        assert len(result.vector_stores) == 1
        assert result.vector_stores[0].embedding is not None
        assert result.vector_stores[0].embedding.model_id == "new-model"
        assert result.vector_stores[0].embedding.dimension_size == 768

    def test_same_index_on_two_connections_kept_separate(self) -> None:
        card = DataCard(
            flows=[
                _flow(
                    flow_id="f1",
                    runs=[
                        DataCardRun(
                            id="r1",
                            executed_at="2026-01-01T00:00:00Z",
                            operators=[_vectordb(path="docs", connection="opensearch-a")],
                        )
                    ],
                ),
                _flow(
                    flow_id="f2",
                    runs=[
                        DataCardRun(
                            id="r2",
                            executed_at="2026-01-02T00:00:00Z",
                            operators=[_vectordb(path="docs", connection="opensearch-b")],
                        )
                    ],
                ),
            ]
        )

        result = DerivativeResolution.resolve(card=card)

        assert [(s.path, s.connection) for s in result.vector_stores] == [
            ("docs", "opensearch-b"),
            ("docs", "opensearch-a"),
        ]
        assert result.conflicts == []

    def test_null_connection_remains_null(self) -> None:
        card = DataCard(
            flows=[
                _flow(
                    flow_id="f1",
                    runs=[
                        DataCardRun(id="r1", executed_at="2026-01-01T00:00:00Z", operators=[_vectordb(connection=None)])
                    ],
                )
            ]
        )

        result = DerivativeResolution.resolve(card=card)

        assert result.vector_stores[0].connection is None

    def test_ignores_graph_store_and_incomplete_vectordb(self) -> None:
        operators = [
            DataCardOperator(type="graph_store", derivative_store=DataCardDerivativeStore(name="neo4j", path="g1")),
            DataCardOperator(type="vectordb", derivative_store=DataCardDerivativeStore(name="opensearch", path=None)),
            DataCardOperator(type="vectordb", derivative_store=DataCardDerivativeStore(name=None, path="docs")),
            _vectordb(path="valid"),
        ]
        card = DataCard(
            flows=[
                _flow(
                    flow_id="f1", runs=[DataCardRun(id="r1", executed_at="2026-01-01T00:00:00Z", operators=operators)]
                )
            ]
        )

        result = DerivativeResolution.resolve(card=card)

        assert [s.path for s in result.vector_stores] == ["valid"]
        assert result.graph_stores == []

    def test_latest_run_selected_across_multiple_jobs(self) -> None:
        job_a = DataCardJob(
            id="job-a",
            runs=[DataCardRun(id="r1", executed_at="2026-01-03T00:00:00Z", operators=[_vectordb(path="from_job_a")])],
        )
        job_b = DataCardJob(
            id="job-b",
            runs=[DataCardRun(id="r2", executed_at="2026-01-01T00:00:00Z", operators=[_vectordb(path="from_job_b")])],
        )
        card = DataCard(
            flows=[DataCardFlow(type="docpipe_flow", details=DataCardFlowDetails(id="f1", jobs=[job_b, job_a]))]
        )

        result = DerivativeResolution.resolve(card=card)

        assert [s.path for s in result.vector_stores] == ["from_job_a"]


class TestConflicts:
    """Cross-flow conflict reporting."""

    def test_differing_model_reports_embedding_model_conflict(self) -> None:
        card = DataCard(
            flows=[
                _flow(
                    flow_id="f1",
                    runs=[
                        DataCardRun(
                            id="r1",
                            executed_at="2026-01-01T00:00:00Z",
                            operators=[_embedding(model_id="a", dimension_size=768), _vectordb()],
                        )
                    ],
                ),
                _flow(
                    flow_id="f2",
                    runs=[
                        DataCardRun(
                            id="r2",
                            executed_at="2026-01-02T00:00:00Z",
                            operators=[_embedding(model_id="b", dimension_size=768), _vectordb()],
                        )
                    ],
                ),
            ]
        )

        result = DerivativeResolution.resolve(card=card)

        assert result.conflicts == [DerivativeConflict(provider="opensearch", kind="embedding_model")]
        assert [f.name for f in fields(result.conflicts[0])] == ["provider", "kind"]

    def test_differing_dimension_reports_embedding_dimension_conflict(self) -> None:
        card = DataCard(
            flows=[
                _flow(
                    flow_id="f1",
                    runs=[
                        DataCardRun(
                            id="r1",
                            executed_at="2026-01-01T00:00:00Z",
                            operators=[_embedding(model_id="a", dimension_size=384), _vectordb()],
                        )
                    ],
                ),
                _flow(
                    flow_id="f2",
                    runs=[
                        DataCardRun(
                            id="r2",
                            executed_at="2026-01-02T00:00:00Z",
                            operators=[_embedding(model_id="a", dimension_size=768), _vectordb()],
                        )
                    ],
                ),
            ]
        )

        result = DerivativeResolution.resolve(card=card)

        assert result.conflicts == [DerivativeConflict(provider="opensearch", kind="embedding_dimension")]

    def test_identical_store_reports_no_conflict(self) -> None:
        card = DataCard(
            flows=[
                _flow(
                    flow_id="f1",
                    runs=[
                        DataCardRun(
                            id="r1",
                            executed_at="2026-01-01T00:00:00Z",
                            operators=[_embedding(model_id="a", dimension_size=768), _vectordb()],
                        )
                    ],
                ),
                _flow(
                    flow_id="f2",
                    runs=[
                        DataCardRun(
                            id="r2",
                            executed_at="2026-01-02T00:00:00Z",
                            operators=[_embedding(model_id="a", dimension_size=768), _vectordb()],
                        )
                    ],
                ),
            ]
        )

        result = DerivativeResolution.resolve(card=card)

        assert result.conflicts == []


class TestEmbeddingPairingAndColumns:
    """Embedding pairing rules, explicit column mapping, and correlatable."""

    def test_mapped_feature_selects_matching_embedding(self) -> None:
        operators = [
            _embedding(feature="emb_a", model_id="model-a", dimension_size=384),
            _embedding(feature="emb_b", model_id="model-b", dimension_size=768),
            _vectordb(feature_mappings=[DataCardFeatureMapping(feature_name="emb_b", mapped_column_name="vec_b")]),
        ]
        card = DataCard(
            flows=[
                _flow(
                    flow_id="f1", runs=[DataCardRun(id="r1", executed_at="2026-01-01T00:00:00Z", operators=operators)]
                )
            ]
        )

        store = DerivativeResolution.resolve(card=card).vector_stores[0]

        assert store.embedding == EmbeddingSpec(
            embedding_type="dense", provider="watsonx", model_id="model-b", dimension_size=768
        )
        assert store.column_mapping.vector == "vec_b"

    def test_nearest_preceding_embedding_used_without_mappings(self) -> None:
        operators = [
            _embedding(feature="emb_a", model_id="model-a"),
            DataCardOperator(type="document_set", node_id="ds"),
            _vectordb(feature_mappings=None),
        ]
        card = DataCard(
            flows=[
                _flow(
                    flow_id="f1", runs=[DataCardRun(id="r1", executed_at="2026-01-01T00:00:00Z", operators=operators)]
                )
            ]
        )

        store = DerivativeResolution.resolve(card=card).vector_stores[0]

        assert store.embedding == EmbeddingSpec(
            embedding_type="dense", provider="watsonx", model_id="model-a", dimension_size=768
        )
        assert store.column_mapping == ColumnMapping()
        assert store.correlatable is True

    def test_embedding_after_vectordb_is_not_paired_without_mapping(self) -> None:
        operators = [
            _vectordb(feature_mappings=None),
            _embedding(feature="emb_after", model_id="late-model"),
        ]
        card = DataCard(
            flows=[
                _flow(
                    flow_id="f1", runs=[DataCardRun(id="r1", executed_at="2026-01-01T00:00:00Z", operators=operators)]
                )
            ]
        )

        store = DerivativeResolution.resolve(card=card).vector_stores[0]

        assert store.embedding is None

    def test_no_embeddings_entry_yields_null_embedding(self) -> None:
        card = DataCard(
            flows=[
                _flow(
                    flow_id="f1",
                    runs=[DataCardRun(id="r1", executed_at="2026-01-01T00:00:00Z", operators=[_vectordb()])],
                )
            ]
        )

        assert DerivativeResolution.resolve(card=card).vector_stores[0].embedding is None

    def test_explicit_mappings_and_missing_keys_stay_null(self) -> None:
        operators = [
            _embedding(feature="embeddings"),
            _vectordb(
                feature_mappings=[
                    DataCardFeatureMapping(feature_name="id", mapped_column_name="doc_id"),
                    DataCardFeatureMapping(feature_name="embeddings", mapped_column_name="vec"),
                    DataCardFeatureMapping(feature_name="allowed_users", mapped_column_name="acl"),
                ]
            ),
        ]
        card = DataCard(
            flows=[
                _flow(
                    flow_id="f1", runs=[DataCardRun(id="r1", executed_at="2026-01-01T00:00:00Z", operators=operators)]
                )
            ]
        )

        store = DerivativeResolution.resolve(card=card).vector_stores[0]

        assert store.column_mapping == ColumnMapping(
            document_id="doc_id",
            text=None,
            vector="vec",
            sparse=None,
            allowed_users="acl",
        )
        assert store.correlatable is True

    def test_embedding_feature_is_not_used_as_index_column(self) -> None:
        operators = [
            _embedding(feature="embeddings"),
            _vectordb(feature_mappings=[DataCardFeatureMapping(feature_name="id", mapped_column_name="doc_id")]),
        ]
        card = DataCard(
            flows=[
                _flow(
                    flow_id="f1", runs=[DataCardRun(id="r1", executed_at="2026-01-01T00:00:00Z", operators=operators)]
                )
            ]
        )

        store = DerivativeResolution.resolve(card=card).vector_stores[0]

        assert store.column_mapping.vector is None
        assert store.column_mapping.document_id == "doc_id"

    def test_mappings_without_id_are_not_correlatable(self) -> None:
        operators = [
            _embedding(feature="embeddings"),
            _vectordb(feature_mappings=[DataCardFeatureMapping(feature_name="embeddings", mapped_column_name="vec")]),
        ]
        card = DataCard(
            flows=[
                _flow(
                    flow_id="f1", runs=[DataCardRun(id="r1", executed_at="2026-01-01T00:00:00Z", operators=operators)]
                )
            ]
        )

        store = DerivativeResolution.resolve(card=card).vector_stores[0]

        assert store.correlatable is False
        assert store.column_mapping.document_id is None


class TestAclHintsAndEnterpriseCard:
    """ACL fail-closed state, descriptive hints, missing cards, and enterprise-shaped cards."""

    @pytest.mark.parametrize(
        ("flag", "expected_state", "expected_protected"),
        [
            (True, AclState.PROTECTED, True),
            (False, AclState.UNPROTECTED, False),
            (None, AclState.UNKNOWN, True),
        ],
    )
    def test_acl_state_maps_and_fails_closed(
        self,
        flag: bool | None,
        expected_state: AclState,
        expected_protected: bool,
    ) -> None:
        result = DerivativeResolution.resolve(card=DataCard(propagate_source_acls=flag))

        assert result.acl_state is expected_state
        assert result.acl_protected is expected_protected

    def test_missing_card_returns_empty_unknown_derivative(self) -> None:
        result = DerivativeResolution.resolve(card=None)

        assert result.vector_stores == []
        assert result.conflicts == []
        assert result.acl_state is AclState.UNKNOWN
        assert result.acl_protected is True
        assert (result.purpose, result.summary, result.language) == (None, None, None)

    def test_descriptive_hints_passed_through(self) -> None:
        card = DataCard(purpose="Support search", summary="Runbooks", language="en")

        result = DerivativeResolution.resolve(card=card)

        assert (result.purpose, result.summary, result.language) == ("Support search", "Runbooks", "en")

    def test_enterprise_shaped_card_preserves_nulls(self) -> None:
        data = json.loads(_ENTERPRISE_FIXTURE.read_text(encoding="utf-8"))
        card = DataCard.from_dict(data=data)

        result = DerivativeResolution.resolve(card=card)

        assert result.acl_state is AclState.PROTECTED
        assert result.purpose == "Customer support knowledge base"
        assert result.summary == "Support articles and runbooks"
        assert result.language == "en"
        assert len(result.vector_stores) == 2

        opensearch, milvus = result.vector_stores
        assert opensearch.provider == "opensearch"
        assert opensearch.path == "support_v1"
        assert opensearch.connection is None
        assert opensearch.add_sparse_vector is None
        assert opensearch.embedding == EmbeddingSpec(
            embedding_type="dense",
            provider=None,
            model_id="ibm/slate-125m-english-rtrvr",
            dimension_size=768,
        )
        assert opensearch.column_mapping == ColumnMapping(document_id="document_id", vector="vector_embeddings")
        assert opensearch.correlatable is True

        assert milvus.provider == "milvus"
        assert milvus.connection == "milvus-eu"
        assert milvus.add_sparse_vector is True
        assert milvus.embedding == EmbeddingSpec(
            embedding_type="dense",
            provider="watsonx",
            model_id="ibm/slate-30m-english-rtrvr",
            dimension_size=384,
        )


class TestGraphStoreResolution:
    """Graph stores resolve as a sibling of vector stores with the same run and de-duplication rules."""

    def test_graph_store_resolved_next_to_vector_store(self) -> None:
        embedding = DataCardGraphEmbedding(provider="watsonx", model_id="ibm/slate-125m-english-rtrvr")
        operators = [
            _vectordb(path="docs"),
            _graph_store(namespace="contracts", connection="analytics", merge_above=0.92, embedding=embedding),
        ]
        card = DataCard(
            flows=[_flow(flow_id="f1", runs=[_run(executed_at="2026-01-01T00:00:00Z", operators=operators)])]
        )

        result = DerivativeResolution.resolve(card=card)

        assert [s.path for s in result.vector_stores] == ["docs"]
        (graph,) = result.graph_stores
        assert (graph.backend, graph.connection, graph.namespace, graph.retrievable) == (
            "neo4j",
            "analytics",
            "contracts",
            True,
        )
        assert (graph.resolution.strategy, graph.resolution.merge_above) == ("contextual", 0.92)
        assert graph.resolution.embedding == GraphResolutionEmbeddingSpec(
            provider="watsonx", model_id="ibm/slate-125m-english-rtrvr"
        )
        assert graph.extraction is None

    @pytest.mark.parametrize(
        ("recorded", "expected"),
        [(True, True), (False, False), (None, True)],
        ids=["true", "explicit_false", "null_is_legacy_true"],
    )
    def test_card_retrievable_flag_is_preserved_and_null_stays_true(
        self, *, recorded: bool | None, expected: bool
    ) -> None:
        operators = [_graph_store(retrievable=recorded)]
        card = DataCard(
            flows=[_flow(flow_id="f1", runs=[_run(executed_at="2026-01-01T00:00:00Z", operators=operators)])]
        )

        (graph,) = DerivativeResolution.resolve(card=card).graph_stores

        assert graph.retrievable is expected

    def test_card_without_retrievable_key_resolves_as_retrievable(self) -> None:
        store = DataCardDerivativeStore.from_dict(
            data={"name": "neo4j", "path": "kb", "resolution": {"merge_above": 0.88}}
        )
        operators = [DataCardOperator(type="graph_store", node_id="graph", derivative_store=store)]
        card = DataCard(
            flows=[_flow(flow_id="f1", runs=[_run(executed_at="2026-01-01T00:00:00Z", operators=operators)])]
        )

        (graph,) = DerivativeResolution.resolve(card=card).graph_stores

        assert graph.retrievable is True

    def test_lexical_resolution_keeps_null_embedding_and_null_connection(self) -> None:
        card = DataCard(
            flows=[_flow(flow_id="f1", runs=[_run(executed_at="2026-01-01T00:00:00Z", operators=[_graph_store()])])]
        )

        (graph,) = DerivativeResolution.resolve(card=card).graph_stores

        assert graph.connection is None
        assert graph.resolution.embedding is None

    def test_older_run_of_same_flow_is_ignored(self) -> None:
        older = _run(executed_at="2026-01-01T00:00:00Z", operators=[_graph_store(namespace="v1")], run_id="r1")
        newer = _run(executed_at="2026-01-02T00:00:00Z", operators=[_graph_store(namespace="v2")], run_id="r2")
        card = DataCard(flows=[_flow(flow_id="f1", runs=[older, newer])])

        result = DerivativeResolution.resolve(card=card)

        assert [g.namespace for g in result.graph_stores] == ["v2"]

    def test_two_flows_with_distinct_sinks_yield_two_entries(self) -> None:
        card = DataCard(
            flows=[
                _flow(
                    flow_id="f1",
                    runs=[_run(executed_at="2026-01-01T00:00:00Z", operators=[_graph_store(namespace="a")])],
                ),
                _flow(
                    flow_id="f2",
                    runs=[_run(executed_at="2026-01-02T00:00:00Z", operators=[_graph_store(namespace="b")])],
                ),
            ]
        )

        result = DerivativeResolution.resolve(card=card)

        assert sorted(g.namespace for g in result.graph_stores) == ["a", "b"]

    def test_same_target_from_two_flows_keeps_newest_run(self) -> None:
        card = DataCard(
            flows=[
                _flow(
                    flow_id="f1",
                    runs=[
                        _run(
                            executed_at="2026-01-01T00:00:00Z",
                            operators=[_graph_store(connection="prod", merge_above=0.8)],
                        )
                    ],
                ),
                _flow(
                    flow_id="f2",
                    runs=[
                        _run(
                            executed_at="2026-01-02T00:00:00Z",
                            operators=[_graph_store(connection="prod", merge_above=0.9)],
                        )
                    ],
                ),
            ]
        )

        (graph,) = DerivativeResolution.resolve(card=card).graph_stores

        assert graph.resolution.merge_above == 0.9

    @pytest.mark.parametrize(
        ("older", "newer"),
        [(None, "default"), ("default", None)],
        ids=["null_then_explicit_default", "explicit_default_then_null"],
    )
    def test_null_and_explicit_default_connection_are_one_target_with_the_newest_settings(
        self, *, older: str | None, newer: str | None
    ) -> None:
        card = DataCard(
            flows=[
                _flow(
                    flow_id="f1",
                    runs=[
                        _run(
                            executed_at="2026-01-01T00:00:00Z",
                            operators=[_graph_store(connection=older, merge_above=0.8)],
                        )
                    ],
                ),
                _flow(
                    flow_id="f2",
                    runs=[
                        _run(
                            executed_at="2026-01-02T00:00:00Z",
                            operators=[_graph_store(connection=newer, merge_above=0.9)],
                        )
                    ],
                ),
            ]
        )

        (graph,) = DerivativeResolution.resolve(card=card).graph_stores

        assert graph.connection == newer
        assert graph.resolution.merge_above == 0.9

    def test_null_and_named_connection_stay_distinct(self) -> None:
        card = DataCard(
            flows=[
                _flow(
                    flow_id="f1",
                    runs=[_run(executed_at="2026-01-01T00:00:00Z", operators=[_graph_store(namespace="finance")])],
                ),
                _flow(
                    flow_id="f2",
                    runs=[
                        _run(
                            executed_at="2026-01-02T00:00:00Z",
                            operators=[_graph_store(namespace="finance", connection="neo4j-analytics")],
                        )
                    ],
                ),
            ]
        )

        result = DerivativeResolution.resolve(card=card)

        assert sorted((g.connection or "") for g in result.graph_stores) == ["", "neo4j-analytics"]

    def test_entries_without_resolution_or_namespace_are_skipped(self) -> None:
        bare = DataCardOperator(type="graph_store", derivative_store=DataCardDerivativeStore(name="neo4j", path="g1"))
        no_namespace = _graph_store(namespace="")
        no_store = DataCardOperator(type="graph_store")
        card = DataCard(
            flows=[
                _flow(
                    flow_id="f1",
                    runs=[
                        _run(
                            executed_at="2026-01-01T00:00:00Z", operators=[bare, no_namespace, no_store, _graph_store()]
                        )
                    ],
                )
            ]
        )

        result = DerivativeResolution.resolve(card=card)

        assert [g.namespace for g in result.graph_stores] == ["kb"]

    def test_missing_card_or_flows_yield_empty_list(self) -> None:
        assert DerivativeResolution.resolve(card=None).graph_stores == []
        assert DerivativeResolution.resolve(card=DataCard()).graph_stores == []


class TestGraphExtractionPairing:
    """Extraction pairs by the card's producer ids and never by position."""

    def test_producer_id_pairs_the_extraction_even_when_listed_later(self) -> None:
        operators = [_graph_store(producers=["extract"]), _kg_extract(node_id="extract", model_id="granite")]
        card = DataCard(
            flows=[_flow(flow_id="f1", runs=[_run(executed_at="2026-01-01T00:00:00Z", operators=operators)])]
        )

        (graph,) = DerivativeResolution.resolve(card=card).graph_stores

        assert graph.extraction == GraphExtractionSpec(
            provider="watsonx", model_id="granite", sources=["open_llm", "structure"]
        )

    def test_empty_producer_list_is_lexical_only_even_with_an_extractor_in_the_run(self) -> None:
        operators = [_kg_extract(), _graph_store(producers=[])]
        card = DataCard(
            flows=[_flow(flow_id="f1", runs=[_run(executed_at="2026-01-01T00:00:00Z", operators=operators)])]
        )

        (graph,) = DerivativeResolution.resolve(card=card).graph_stores

        assert graph.extraction is None

    def test_two_sinks_share_one_extractor(self) -> None:
        operators = [
            _kg_extract(),
            _graph_store(node_id="g1", namespace="a", producers=["extract"]),
            _graph_store(node_id="g2", namespace="b", producers=["extract"]),
        ]
        card = DataCard(
            flows=[_flow(flow_id="f1", runs=[_run(executed_at="2026-01-01T00:00:00Z", operators=operators)])]
        )

        result = DerivativeResolution.resolve(card=card)

        assert [g.extraction.model_id if g.extraction else None for g in result.graph_stores] == ["model-a", "model-a"]

    def test_unknown_producer_id_gives_null_extraction(self) -> None:
        operators = [_kg_extract(node_id="other"), _graph_store(producers=["missing"])]
        card = DataCard(
            flows=[_flow(flow_id="f1", runs=[_run(executed_at="2026-01-01T00:00:00Z", operators=operators)])]
        )

        (graph,) = DerivativeResolution.resolve(card=card).graph_stores

        assert graph.extraction is None


class TestGraphConflicts:
    """Cross-flow graph conflicts carry only provider and kind."""

    @staticmethod
    def _two_flows(*, older: list[DataCardOperator], newer: list[DataCardOperator]) -> DataCard:
        return DataCard(
            flows=[
                _flow(flow_id="f1", runs=[_run(executed_at="2026-01-01T00:00:00Z", operators=older)]),
                _flow(flow_id="f2", runs=[_run(executed_at="2026-01-02T00:00:00Z", operators=newer)]),
            ]
        )

    def test_differing_threshold_reports_resolution_threshold(self) -> None:
        card = self._two_flows(older=[_graph_store(merge_above=0.88)], newer=[_graph_store(merge_above=0.95)])

        result = DerivativeResolution.resolve(card=card)

        assert result.graph_stores[0].resolution.merge_above == 0.95
        assert result.conflicts == [DerivativeConflict(provider="neo4j", kind="resolution_threshold")]

    def test_differing_extraction_model_reports_extraction_model(self) -> None:
        card = self._two_flows(
            older=[_kg_extract(model_id="model-a"), _graph_store(producers=["extract"])],
            newer=[_kg_extract(model_id="model-b"), _graph_store(producers=["extract"])],
        )

        result = DerivativeResolution.resolve(card=card)

        assert result.graph_stores[0].extraction is not None
        assert result.graph_stores[0].extraction.model_id == "model-b"
        assert result.conflicts == [DerivativeConflict(provider="neo4j", kind="extraction_model")]

    def test_concordant_runs_report_no_conflict(self) -> None:
        card = self._two_flows(
            older=[_kg_extract(), _graph_store(producers=["extract"])],
            newer=[_kg_extract(), _graph_store(producers=["extract"])],
        )

        assert DerivativeResolution.resolve(card=card).conflicts == []

    def test_different_namespaces_do_not_conflict(self) -> None:
        card = self._two_flows(
            older=[_graph_store(namespace="a", merge_above=0.8)], newer=[_graph_store(namespace="b", merge_above=0.9)]
        )

        assert DerivativeResolution.resolve(card=card).conflicts == []

    def test_conflict_is_reported_once_per_target_and_kind(self) -> None:
        card = DataCard(
            flows=[
                _flow(
                    flow_id=f"f{index}",
                    runs=[
                        _run(
                            executed_at=f"2026-01-0{index}T00:00:00Z", operators=[_graph_store(merge_above=index / 10)]
                        )
                    ],
                )
                for index in (1, 2, 3)
            ]
        )

        result = DerivativeResolution.resolve(card=card)

        assert result.conflicts == [DerivativeConflict(provider="neo4j", kind="resolution_threshold")]


class TestPerSetAccessControl:
    """Each document set resolves its own ACL state, whatever graph namespace it shares."""

    @staticmethod
    def _card(*, propagate_source_acls: bool | None) -> DataCard:
        run = _run(executed_at="2026-01-01T00:00:00Z", operators=[_graph_store(namespace="shared")])
        return DataCard(propagate_source_acls=propagate_source_acls, flows=[_flow(flow_id="f1", runs=[run])])

    @pytest.mark.parametrize(
        ("propagate", "state", "protected"),
        [(False, AclState.UNPROTECTED, False), (True, AclState.PROTECTED, True), (None, AclState.UNKNOWN, True)],
    )
    def test_sets_sharing_a_namespace_keep_their_own_state(
        self, propagate: bool | None, state: AclState, protected: bool
    ) -> None:
        result = DerivativeResolution.resolve(card=self._card(propagate_source_acls=propagate))

        assert [g.namespace for g in result.graph_stores] == ["shared"]
        assert (result.acl_state, result.acl_protected) == (state, protected)
