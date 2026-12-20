# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The graph_store operator: configuration, validation, pass-through, metadata and deletion."""

import json
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pyarrow as pa
import pytest

from docpipe.core.constants.constants import DocpipeConstants, ExecutionStatus
from docpipe.core.operators.abstract_operator import OperatorCategory
from docpipe.core.operators.graph.domain.arrow_schema import CARD_TYPE
from docpipe.core.operators.graph.factories import graph_store_factory
from docpipe.core.operators.operator_registry import DOCPIPE_OPERATORS, get_docpipe_operators
from docpipe.core.operators.storage.graph_store_operator import GraphStoreOperator
from docpipe.core.orchestration.python.python_operator_executor import PythonOperatorExecutor
from docpipe.exceptions.docpipe_exceptions import FlowExecutionFailedException
from docpipe.integrations.secrets.resolver import inspect_node_references, resolve_node_config
from docpipe.integrations.secrets.secret_value import SecretValue
from docpipe.utils.core.memmap_file_utils import write_chunks_to_file
from tests.unit.operators.storage.graph_store.graph_documents import (
    KeywordEmbedder,
    document_row,
    entity,
    fact,
    table_of,
)

MODULE = "docpipe.core.operators.storage.graph_store_operator"
KG_COLUMNS = ["kg_entities", "kg_facts", "kg_aliases", "kg_chunk_status"]
LEXICAL_FEATURES = ["id", "chunked_content"]


@pytest.fixture
def config(tmp_path):
    return {
        "provider": "file",
        "namespace": "library",
        "provider_config": {"storage_path": str(tmp_path / "graph.duckdb")},
        "embedding_provider": "litellm",
        "embedding_model": "model",
        DocpipeConstants.JOB_ID: "job-1",
    }


@pytest.fixture
def embedder():
    embedder = KeywordEmbedder([f"[{number}]" for number in range(1, 5)])
    with patch(f"{MODULE}.create_embedder", return_value=embedder):
        yield embedder


@pytest.fixture
def no_deletions():
    service = MagicMock()
    service.get_soft_deleted_doc_ids.return_value = set()
    with patch("docpipe.core.incremental_metadata.get_incremental_update_service", return_value=service):
        yield service


def errors_of(config, features=None) -> list[str]:
    errors: list[str] = []
    GraphStoreOperator(config).validate(
        errors=errors, warnings=[], available_features=LEXICAL_FEATURES if features is None else features
    )
    return errors


class TestRegistration:
    def test_the_operator_is_a_registered_storage_operator_of_docpipe(self):
        assert GraphStoreOperator in DOCPIPE_OPERATORS
        assert GraphStoreOperator in get_docpipe_operators()
        assert (GraphStoreOperator.short_name, GraphStoreOperator.category, GraphStoreOperator.owner) == (
            "graph_store",
            OperatorCategory.Storage,
            "docpipe",
        )

    def test_metadata_declares_secrets_and_adds_no_columns(self):
        metadata = GraphStoreOperator.get_metadata()

        assert metadata["features"] == {}
        secrets = metadata["secret_fields_by_provider"]
        assert secrets["provider"] == {"neo4j": ["provider_config.password"], "file": []}
        assert "embedding_provider_config.api_key" in secrets["embedding_provider"]["litellm"]
        assert set(metadata["attributes"]["provider_config"]["providers"]) == {"neo4j", "file"}
        assert metadata["attributes"]["merge_above"]["default"] == 0.88
        assert GraphStoreOperator.get_required_features() == LEXICAL_FEATURES

    def test_constructing_the_operator_never_connects(self, config):
        config["provider"] = "neo4j"
        config["provider_config"] = {"uri": "bolt://203.0.113.1:7687", "username": "u", "password": "p"}

        operator = GraphStoreOperator(config)

        assert operator._store is None


class TestValidation:
    def test_default_neo4j_backend_accepts_vault_password_in_validation_and_resolution(self, monkeypatch):
        from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader

        reference = "vault://fake/graph#value"
        config = {
            "namespace": "library",
            "provider_config": {
                "uri": "bolt://graph.example.test:7687",
                "username": "u",
                "password": reference,
            },
        }
        provider = MagicMock()
        provider.get_secret.return_value = "resolved-test-value"
        monkeypatch.setattr("docpipe.integrations.secrets.resolver.get_provider", lambda **_: provider)
        monkeypatch.setattr(
            DocpipeConfigLoader,
            "_config",
            {"secrets": {"vault": {"allowed_paths": ["*:**"], "allowed_destinations": ["*.example.test"]}}},
        )

        findings = inspect_node_references(operator_class=GraphStoreOperator, config=config)
        assert findings == []
        provider.get_secret.assert_not_called()
        resolved = resolve_node_config(node_name="store", operator_class=GraphStoreOperator, config=config)
        assert isinstance(resolved["provider_config"]["password"], SecretValue)
        assert GraphStoreOperator(resolved).provider == "neo4j"

    def test_a_valid_lexical_node_passes(self, config):
        assert errors_of(config) == []

    @pytest.mark.parametrize("namespace", [None, "", "  ", "a:b"])
    def test_the_namespace_must_be_non_empty_without_a_colon(self, config, namespace):
        config["namespace"] = namespace

        assert any("namespace" in error for error in errors_of(config))

    @pytest.mark.parametrize("label", ["", "-x", "has space", "bolt://" + "user:pw@host", "x" * 65])
    def test_a_bad_connection_label_is_rejected_without_echoing_it(self, config, label):
        config["connection"] = label

        errors = errors_of(config)

        assert any("connection" in error for error in errors)
        assert not any(label and label in error for error in errors)

    @pytest.mark.parametrize("label", [None, "primary", "a.b_c-1", "x" * 64])
    def test_a_label_or_none_is_accepted(self, config, label):
        config["connection"] = label

        assert errors_of(config) == []

    def test_an_unknown_provider_is_rejected(self, config):
        config["provider"] = "sqlite"

        assert any("provider" in error for error in errors_of(config))

    def test_the_file_provider_needs_a_persistent_path(self, config):
        config["provider_config"] = {"storage_path": ":memory:"}

        assert errors_of(config)

    def test_a_neo4j_node_accepts_a_secret_password_without_revealing_it(self, config):
        config["provider"] = "neo4j"
        config["provider_config"] = {
            "uri": "bolt://host:7687",
            "username": "u",
            "password": SecretValue(value="never-shown"),
        }

        errors = errors_of(config)

        assert not any("never-shown" in error for error in errors)

    def test_a_missing_neo4j_driver_names_the_graph_extra(self, config):
        config["provider"] = "neo4j"
        config["provider_config"] = {"uri": "bolt://host:7687", "username": "u", "password": "p"}

        with patch(f"{MODULE}.neo4j_driver_installed", return_value=False):
            assert any("graph" in error for error in errors_of(config))

    @pytest.mark.parametrize("value", [-0.1, 1.5, float("nan"), float("inf"), "high", True])
    def test_merge_above_must_be_a_finite_number_from_zero_to_one(self, config, value):
        config["merge_above"] = value

        assert any("merge_above" in error for error in errors_of(config))

    @pytest.mark.parametrize("value", [0, 0.5, 1])
    def test_merge_above_accepts_the_bounds(self, config, value):
        config["merge_above"] = value

        assert errors_of(config) == []

    def test_kg_input_requires_an_embedding_provider_and_model(self, config):
        config.pop("embedding_provider")
        config.pop("embedding_model")

        errors = errors_of(config, features=[*LEXICAL_FEATURES, *KG_COLUMNS])

        assert any("embedding_provider" in error for error in errors)

    def test_kg_input_with_a_model_but_no_model_name_is_rejected(self, config):
        config["embedding_model"] = ""

        assert any("embedding_model" in error for error in errors_of(config, features=[*LEXICAL_FEATURES, *KG_COLUMNS]))

    def test_an_unknown_embedding_provider_is_rejected(self, config):
        config["embedding_provider"] = "other"

        assert any(
            "embedding_provider" in error for error in errors_of(config, features=[*LEXICAL_FEATURES, *KG_COLUMNS])
        )

    def test_lexical_input_needs_no_embedding_settings(self, config):
        config.pop("embedding_provider")
        config.pop("embedding_model")

        assert errors_of(config) == []

    def test_partial_kg_columns_are_rejected(self, config):
        errors = errors_of(config, features=[*LEXICAL_FEATURES, "kg_entities", "kg_facts"])

        assert any("kg_aliases" in error and "kg_chunk_status" in error for error in errors)

    def test_missing_required_columns_are_reported(self, config):
        assert errors_of(config, features=["id"])


class TestPassThrough:
    @pytest.mark.parametrize("memmap", [False, True])
    def test_page_grades_and_missing_grades_pass_through(self, config, no_deletions, tmp_path, memmap):
        row = document_row("d1", ("first", "second"), semantic=False)
        grades = {"mean_grade": "fair", "low_grade": "poor", "mean_score": 0.5, "low_score": 0.2}
        row["chunked_content"][0]["structure"] = {"pages": [{"page_no": 1, **grades}]}
        row["chunked_content"][1]["structure"] = {"pages": [{"page_no": 2, **dict.fromkeys(grades)}]}
        if memmap:
            path = tmp_path / "chunks.bin"
            write_chunks_to_file(row["chunked_content"], str(path))
            row["chunked_content"] = {DocpipeConstants.CHUNKS_MEMMAP_FILE: str(path)}
        table = pa.Table.from_pylist([row]).replace_schema_metadata({b"source": b"docling"})

        tables, metadata = GraphStoreOperator(config).transform(table)

        assert tables[0] is table
        assert metadata["documents_written"] == 1
        assert metadata["skipped_docs_count"] == 0
        assert metadata["flagged_facts"] == 0
        assert "low_quality_docs" not in metadata
        from docpipe.core.operators.graph.adapters.file.adapter import FileGraphStore

        store = FileGraphStore(storage_path=config["provider_config"]["storage_path"], namespace="library")
        try:
            stored = store.read_documents()["d1"]
        finally:
            store.close()
        assert json.loads(stored.chunks[0]["structure_json"]) == {"pages": [{"page_no": 1, **grades}]}
        assert json.loads(stored.chunks[1]["structure_json"]) == {"pages": [{"page_no": 2, **dict.fromkeys(grades)}]}

    def test_the_input_table_is_returned_unchanged_with_its_schema_metadata(self, config, embedder, no_deletions):
        table = table_of(
            document_row(
                "d1", entities=[entity("d1", "e1", "Acme Corp", "Acme [1]")], facts=[fact("d1", "f1", "Acme signs")]
            )
        )
        table = table.replace_schema_metadata({b"origin": b"kept"})

        tables, metadata = GraphStoreOperator(config).transform(table)

        assert len(tables) == 1 and tables[0] is table
        assert tables[0].schema.metadata == {b"origin": b"kept"}
        assert metadata["node_status"] == ExecutionStatus.COMPLETED.value

    def test_a_kg_document_card_column_passes_through(self, config, embedder, no_deletions):
        table = table_of(document_row("d1"))
        card = pa.array([None], type=CARD_TYPE)
        table = table.append_column("kg_document_card", card)

        tables, _ = GraphStoreOperator(config).transform(table)

        assert tables[0].column("kg_document_card").equals(table.column("kg_document_card"))

    def test_an_empty_typed_table_publishes_nothing_and_opens_no_store(self, config, embedder, no_deletions):
        table = table_of(document_row("d1")).slice(0, 0)

        with patch(f"{MODULE}.create_graph_store", side_effect=AssertionError("store opened")):
            tables, metadata = GraphStoreOperator(config).transform(table)

        assert tables[0].num_rows == 0
        assert metadata["documents_in_scope"] == 0 and metadata["documents_written"] == 0

    def test_lexical_input_makes_no_embedding_call(self, config, embedder, no_deletions):
        table = table_of(document_row("d1", ("a", "b"), semantic=False))

        _, metadata = GraphStoreOperator(config).transform(table)

        assert embedder.calls == []
        assert (metadata["documents_written"], metadata["chunks_written"]) == (1, 2)


class TestCardIdentityAndConfigs:
    @pytest.mark.parametrize(("connection", "expected"), [(None, None), ("primary", "primary")])
    def test_card_identity_has_only_backend_label_and_namespace(self, config, connection, expected):
        config["connection"] = connection
        config["provider"] = "neo4j"
        config["provider_config"] = {"uri": "bolt://secret-host:7687", "username": "u", "password": "p"}

        identity = GraphStoreOperator.card_identity(config=config)

        assert identity == {"name": "neo4j", "connection": expected, "path": "library"}
        assert "secret-host" not in str(identity)

    def test_the_sample_flows_and_readme_examples_validate_against_the_metadata(self):
        import re
        from pathlib import Path

        root = Path(__file__).resolve().parents[5]
        configs = []
        for flow_file in sorted((root / "sample_flows" / "graph").glob("*.json")):
            nodes = json.loads(flow_file.read_text())["flow"]
            configs += [node["config"] for node in nodes if node["type"] == "graph_store"]
        readme = (root / "docs" / "operators" / "storage" / "graph_store_readme.md").read_text()
        for block in re.findall(r"```json\n(.*?)```", readme, re.DOTALL):
            node = json.loads(block)
            if node.get("type") == "graph_store":
                configs.append(node["config"])

        assert len(configs) >= 4
        for node_config in configs:
            features = [*LEXICAL_FEATURES, *(KG_COLUMNS if "embedding_provider" in node_config else [])]
            assert errors_of(node_config, features=features) == [], node_config

    def test_protected_embedding_secrets_and_custom_endpoint_reach_the_adapter_unchanged(self):
        api_key = SecretValue(value="embedding-secret")
        settings = {"api_base": "http://embeddings.internal:11434/v1", "api_key": api_key}

        with patch("docpipe.core.adapters.llm_adapter_factory.LLMAdapterFactory.create_embedding_adapter") as create:
            graph_store_factory.create_embedder(provider="litellm", model="m", provider_config=settings)

        passed = create.call_args.kwargs["provider_config"]
        assert create.call_args.kwargs["provider"] == "litellm"
        assert passed["api_key"] is api_key
        assert passed["api_base"] == "http://embeddings.internal:11434/v1"
        assert passed["batch_size"] >= 1
        assert "embedding-secret" not in repr(passed)


class TestMetadata:
    def test_counters_and_timers_describe_committed_work(self, config, embedder, no_deletions):
        rows = [
            document_row("d1", entities=[entity("d1", "e1", "Acme Corp", "Acme Corp [1]")]),
            document_row(
                "d2", entities=[entity("d2", "e1", "Acme Corp", "Acme Corp [1]")], facts=[fact("d2", "f1", "x")]
            ),
        ]
        operator = GraphStoreOperator(config)

        _, metadata = operator.transform(table_of(*rows))

        assert metadata["documents_written"] == 2
        assert (metadata["entities_created"], metadata["entities_merged"], metadata["facts_written"]) == (1, 1, 1)
        assert metadata["documents_replaced"] == 0
        assert all(metadata[key] >= 0 for key in ("lexical_seconds", "resolution_seconds", "persistence_seconds"))
        _, again = GraphStoreOperator(config).transform(table_of(*rows))
        assert again["documents_replaced"] == 2

    def test_a_failed_row_does_not_stop_the_others(self, config, embedder, no_deletions):
        broken = document_row("d2", facts=[fact("d2", "f1", "Dangling", roles=[("party", "missing")])])
        table = table_of(document_row("d1"), broken, document_row("d3"))

        tables, metadata = GraphStoreOperator(config).transform(table)

        assert tables[0] is table
        assert metadata["node_status"] == ExecutionStatus.COMPLETED_WITH_ERRORS.value
        assert (metadata["documents_written"], metadata["failed_docs_count"]) == (2, 1)
        assert metadata["failed_docs"][0]["id"] == "d2"
        assert "missing" not in metadata["failed_docs"][0]["reason"]

    def test_partial_kg_columns_fail_every_row(self, config, embedder, no_deletions):
        table = table_of(document_row("d1"), document_row("d2")).drop_columns(["kg_aliases"])

        _, metadata = GraphStoreOperator(config).transform(table)

        assert (metadata["failed_docs_count"], metadata["documents_written"]) == (2, 0)
        assert metadata["node_status"] == ExecutionStatus.COMPLETED_WITH_ERRORS.value
        assert metadata["skipped_docs_count"] == 0

    def test_wrong_semantic_arrow_type_fails_the_row(self, config, embedder, no_deletions):
        """The five KG columns SHALL use the producer's exact types, including typed empty lists."""
        table = table_of(document_row("d1"))
        column = table.schema.get_field_index("kg_facts")
        table = table.set_column(column, "kg_facts", pa.array([[]], type=pa.list_(pa.string())))

        tables, metadata = GraphStoreOperator(config).transform(table)

        assert tables[0] is table
        assert metadata["documents_written"] == 0
        assert "kg_facts" in metadata["failed_docs"][0]["reason"]

    def test_failed_row_diagnostics_stay_in_metadata(self, config, no_deletions, caplog):
        config["id"] = "store"
        config[DocpipeConstants.JOB_RUN_ID] = "run-1"
        table = table_of(document_row("d1", semantic=False)).set_column(0, "id", pa.array([""]))
        executor = PythonOperatorExecutor(
            name="store", operator="graph_store", params=config, job_stats_service=MagicMock()
        )

        with caplog.at_level("INFO"):
            _, metadata = executor._execute_impl(table)

        assert metadata["failed_docs_count"] == 1
        assert "Graph write failed" not in caplog.text
        assert caplog.text.count("stats summary:") == 1
        assert "completed with issues:" not in caplog.text

    def test_a_provider_failure_fails_only_that_document(self, config, embedder, no_deletions):
        table = table_of(
            document_row("d1", entities=[entity("d1", "e1", "Acme Corp", "Acme Corp [1]")]),
            document_row("d2", entities=[entity("d2", "e1", "Acme Corp", "Acme Corp [1]")]),
        )
        embedder.fail = True

        _, metadata = GraphStoreOperator(config).transform(table)

        assert metadata["documents_written"] == 1
        assert metadata["failed_docs"][0]["id"] == "d2"
        assert "Embedding provider" in metadata["failed_docs"][0]["reason"]

    def test_a_store_that_cannot_open_fails_the_node_without_leaking_the_password(self, config, embedder, no_deletions):
        config["provider"] = "neo4j"
        config["provider_config"] = {
            "uri": "bolt://127.0.0.1:1",
            "username": "user",
            "password": SecretValue(value="very-secret"),
        }

        with pytest.raises(FlowExecutionFailedException) as error:
            GraphStoreOperator(config).transform(table_of(document_row("d1")))

        assert "very-secret" not in str(error.value)
        assert "127.0.0.1" not in str(error.value)


class TestDeletedDocuments:
    def test_driver_details_do_not_reach_executor_traceback(self, config, caplog):
        driver_errors = pytest.importorskip("neo4j.exceptions")
        uri = "bolt://graph-private.example:7687"
        password = uuid4().hex
        config.update(provider="neo4j", provider_config={"uri": uri, "username": "u", "password": password})
        config["id"] = "store"
        service = MagicMock()
        service.get_soft_deleted_doc_ids.return_value = {"d1"}
        executor = PythonOperatorExecutor(name="store", operator="graph_store", params=config)
        store = MagicMock()
        store.document_transaction.side_effect = driver_errors.ServiceUnavailable(f"{uri} {password}")

        with (
            patch("docpipe.core.incremental_metadata.get_incremental_update_service", return_value=service),
            patch(f"{MODULE}.create_graph_store", return_value=store),
            pytest.raises(FlowExecutionFailedException),
        ):
            executor._execute_impl(table_of(document_row("d1", semantic=False)))

        assert "Error during transformation" in caplog.text
        assert uri not in caplog.text
        assert password not in caplog.text
        service.unmark_soft_deleted_docs.assert_called_once_with(job_id="job-1")

    @staticmethod
    def publish(config, *docs):
        service = MagicMock()
        service.get_soft_deleted_doc_ids.return_value = set()
        with (
            patch("docpipe.core.incremental_metadata.get_incremental_update_service", return_value=service),
            patch(f"{MODULE}.create_embedder", return_value=KeywordEmbedder(["[1]"])),
        ):
            GraphStoreOperator(config).transform(table_of(*(document_row(doc, semantic=False) for doc in docs)))

    def test_soft_deleted_documents_are_removed_even_for_an_empty_table(self, config):
        self.publish(config, "d1", "d2")
        service = MagicMock()
        service.get_soft_deleted_doc_ids.return_value = {"d2", "never-stored"}
        empty = table_of(document_row("d1", semantic=False)).slice(0, 0)

        with patch("docpipe.core.incremental_metadata.get_incremental_update_service", return_value=service):
            _, metadata = GraphStoreOperator(config).transform(empty)

        assert metadata["documents_deleted"] == 1
        service.unmark_soft_deleted_docs.assert_not_called()
        self.assert_stored(config, {"d1"})

    def test_a_failure_unmarks_every_deletion_and_fails_the_run(self, config):
        self.publish(config, "d1")
        service = MagicMock()
        service.get_soft_deleted_doc_ids.return_value = {"d1"}

        with (
            patch("docpipe.core.incremental_metadata.get_incremental_update_service", return_value=service),
            patch(f"{MODULE}.DocumentPublisher.delete", side_effect=RuntimeError("store down")),
            pytest.raises(FlowExecutionFailedException),
        ):
            GraphStoreOperator(config).transform(table_of(document_row("d1", semantic=False)))

        service.unmark_soft_deleted_docs.assert_called_once_with(job_id="job-1")

    def test_a_rollback_failure_is_logged_and_the_run_still_fails(self, config):
        service = MagicMock()
        service.get_soft_deleted_doc_ids.return_value = {"d1"}
        service.unmark_soft_deleted_docs.side_effect = RuntimeError("unmark down")

        with (
            patch("docpipe.core.incremental_metadata.get_incremental_update_service", return_value=service),
            patch(f"{MODULE}.DocumentPublisher.delete", side_effect=RuntimeError("store down")),
            pytest.raises(FlowExecutionFailedException),
        ):
            GraphStoreOperator(config).transform(table_of(document_row("d1", semantic=False)))

    def test_without_a_job_id_nothing_is_looked_up(self, config):
        # An explicit None wins over any job id left in the thread-local session by another test.
        config[DocpipeConstants.JOB_ID] = None
        service = MagicMock()

        with patch("docpipe.core.incremental_metadata.get_incremental_update_service", return_value=service):
            GraphStoreOperator(config).transform(table_of(document_row("d1", semantic=False)).slice(0, 0))

        service.get_soft_deleted_doc_ids.assert_not_called()

    @staticmethod
    def assert_stored(config, expected: set[str]) -> None:
        from docpipe.core.operators.graph.adapters.file.adapter import FileGraphStore

        store = FileGraphStore(storage_path=config["provider_config"]["storage_path"], namespace="library")
        try:
            assert set(store.read_documents()) == expected
        finally:
            store.close()
