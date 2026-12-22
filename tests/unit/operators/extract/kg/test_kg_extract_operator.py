# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The operator contract: class attributes, registration, metadata, input reading, columns and settings."""

from unittest.mock import patch

import pyarrow as pa
import pytest

from docpipe.core.constants.constants import ExecutionStatus
from docpipe.core.operators.abstract_operator import OperatorCategory
from docpipe.core.operators.extract.kg.kg_extract_operator import KGExtractOperator
from docpipe.core.operators.graph.domain.arrow_schema import KG_COLUMN_TYPES
from docpipe.core.operators.operator_registry import DOCPIPE_OPERATORS, get_docpipe_operators
from docpipe.exceptions.docpipe_exceptions import FlowExecutionFailedException
from docpipe.utils.core.memmap_file_utils import write_chunks_to_file
from tests.unit.operators.extract.kg.fakes import (
    FixedClasses,
    ScriptedPort,
    lease_row,
    make_operator,
    none_for_every_chunk,
    run,
)

TEN_SETTINGS = [
    "provider",
    "model_name",
    "provider_config",
    "chunks_column",
    "entities_column",
    "document_type_column",
    "context_chars",
    "max_output_tokens",
    "temperature",
    "batch_chars",
]


class TestContract:
    def test_class_attributes_and_registration(self):
        assert KGExtractOperator.short_name == "kg_extract"
        assert KGExtractOperator.category is OperatorCategory.Extract
        assert KGExtractOperator.owner == "docpipe"
        assert KGExtractOperator in DOCPIPE_OPERATORS
        assert KGExtractOperator in get_docpipe_operators()

    def test_metadata_lists_the_ten_settings_and_five_typed_outputs(self):
        metadata = KGExtractOperator.get_metadata()

        assert list(metadata["attributes"]) == TEN_SETTINGS
        assert list(metadata["features"]) == list(KG_COLUMN_TYPES)
        assert {feature["type"] for feature in metadata["features"].values()} == {"json"}
        assert metadata["secret_fields"] == []
        assert metadata["secret_fields_by_provider"] == {
            "provider": {
                "litellm": ["provider_config.api_base", "provider_config.api_key"],
                "watsonx": ["provider_config.api_base", "provider_config.api_key", "provider_config.url"],
            }
        }

    def test_defaults_and_bounds_are_the_documented_ones(self):
        attributes = KGExtractOperator.get_metadata()["attributes"]

        assert {name: attributes[name].get("default") for name in TEN_SETTINGS[3:]} == {
            "chunks_column": "chunked_content",
            "entities_column": "entities",
            "document_type_column": "document_type",
            "context_chars": 300,
            "max_output_tokens": 2048,
            "temperature": 0,
            "batch_chars": 8000,
        }
        assert attributes["provider"]["required"] and attributes["model_name"]["required"]

    def test_required_features(self):
        assert KGExtractOperator.get_required_features() == ["id", "chunked_content"]
        assert KGExtractOperator.get_static_required_features() == ["id"]

    def test_get_metadata_is_static(self):
        assert isinstance(KGExtractOperator.__dict__["get_metadata"], staticmethod)


class TestValidate:
    def errors_of(self, available, **config):
        errors: list[str] = []
        make_operator(ScriptedPort(), **config).validate(errors=errors, warnings=[], available_features=available)
        return errors

    def test_the_default_columns_are_required(self):
        assert self.errors_of(["id", "chunked_content"]) == []
        assert self.errors_of(["id"])

    def test_a_configured_chunks_column_is_the_required_one(self):
        assert self.errors_of(["id", "pieces"], chunks_column="pieces") == []
        assert self.errors_of(["id", "chunked_content"], chunks_column="pieces")

    def test_a_missing_entities_or_type_column_is_not_an_error(self):
        assert self.errors_of(["id", "chunked_content"], entities_column="hints", document_type_column="kind") == []

    def test_settings_are_checked_even_when_features_are_known(self):
        assert self.errors_of(["id", "chunked_content"], batch_chars=0)


class TestSettingsAtRunTime:
    @pytest.mark.parametrize(
        "bad",
        [
            {"temperature": 2},
            {"temperature": 10**1000},
            {"provider_config": []},
            {"context_chars": -1},
            {"mode": "open"},
            {"kg_extrat_unused": True},
            {"provider": "other"},
            {"model_name": " "},
        ],
    )
    def test_invalid_settings_fail_before_any_call(self, bad):
        port = ScriptedPort()

        with pytest.raises(FlowExecutionFailedException):
            make_operator(port, **bad).transform(pa.Table.from_pylist([lease_row()]))

        assert port.calls == []

    def test_an_unknown_framework_key_is_accepted(self):
        port = ScriptedPort(extraction=none_for_every_chunk)

        _, metadata = run(make_operator(port, job_id="job-1", something_added_later=True), lease_row())

        assert metadata["node_status"] == ExecutionStatus.COMPLETED.value

    def test_a_misspelled_kg_option_is_named_in_the_validation_error(self):
        errors: list[str] = []

        make_operator(ScriptedPort(), kg_extrat_unused=True).validate(
            errors=errors, warnings=[], available_features=["id", "chunked_content"]
        )

        assert any("kg_extrat_unused" in error for error in errors)

    def test_every_obsolete_option_is_named_in_the_error(self):
        with pytest.raises(FlowExecutionFailedException, match="pair_gap"):
            make_operator(ScriptedPort(), pair_gap=2).transform(pa.Table.from_pylist([lease_row()]))


class TestProviderSwitch:
    @pytest.mark.parametrize(("provider", "model"), [("litellm", "model-a"), ("watsonx", "ibm/model-b")])
    def test_the_configured_provider_and_model_build_the_inference_port(self, provider, model):
        port = ScriptedPort(extraction=none_for_every_chunk)
        settings = {"provider": provider, "model_name": model, "provider_config": {"region": "r1"}}
        operator = KGExtractOperator(config=settings, document_class_provider=FixedClasses())

        with patch(
            "docpipe.core.operators.extract.kg.kg_extract_operator.LLMAdapterFactory.create_inference_adapter",
            return_value=port,
        ) as create:
            operator.transform(pa.Table.from_pylist([lease_row()]))

        create.assert_called_once_with(provider=provider, model_id=model, provider_config={"region": "r1"})
        assert port.of_kind("extraction")

    def test_a_provider_that_cannot_be_opened_fails_the_node_without_leaking_its_error(self):
        settings = {"provider": "watsonx", "model_name": "m", "provider_config": {"url": "host-marker-1"}}
        operator = KGExtractOperator(config=settings, document_class_provider=FixedClasses())

        with (
            patch(
                "docpipe.core.operators.extract.kg.kg_extract_operator.LLMAdapterFactory.create_inference_adapter",
                side_effect=ConnectionError("cannot reach host-marker-1"),
            ),
            pytest.raises(FlowExecutionFailedException) as raised,
        ):
            operator.transform(pa.Table.from_pylist([lease_row()]))

        assert "host-marker-1" not in str(raised.value)


class TestInput:
    def test_in_memory_and_memmap_chunks_give_the_same_result(self, tmp_path):
        inline = lease_row()
        path = tmp_path / "chunks.bin"
        write_chunks_to_file(inline["chunked_content"], str(path))
        mapped = lease_row()
        mapped["chunked_content"] = {"chunks_memmap_file": str(path)}
        port = ScriptedPort(extraction=none_for_every_chunk)

        (from_memory,), _ = run(make_operator(port), inline)
        (from_file,), _ = run(make_operator(port), mapped)

        assert from_file["kg_chunk_status"] == from_memory["kg_chunk_status"]
        assert from_file["chunked_content"] == {"chunks_memmap_file": str(path)}

    def test_other_columns_pass_through_untouched_in_the_same_order(self):
        row = lease_row(allowed_users=["a@example.com"], modified_time=7)
        port = ScriptedPort(extraction=none_for_every_chunk)

        rows, _ = run(make_operator(port), row)

        assert list(rows[0])[: len(row)] == list(row)
        assert rows[0]["allowed_users"] == ["a@example.com"] and rows[0]["modified_time"] == 7

    @pytest.mark.parametrize(
        "damage",
        [
            lambda row: row["chunked_content"][0].update(chunk=None),
            lambda row: row["chunked_content"][1].update(chunk_sequence_number=4),
        ],
    )
    def test_a_broken_row_fails_alone_and_the_other_rows_run(self, damage):
        broken = lease_row(document_id="broken")
        damage(broken)
        port = ScriptedPort(extraction=none_for_every_chunk)

        rows, metadata = run(make_operator(port), lease_row(document_id="good"), broken)

        assert [doc["id"] for doc in metadata["failed_docs"]] == ["broken"]
        assert rows[0]["kg_chunk_status"][0]["status"] == "empty"
        assert {outcome["status"] for outcome in rows[1]["kg_chunk_status"]} == {"failed"}

    def test_a_missing_document_id_fails_the_row(self):
        row = lease_row(document_id="")
        _, metadata = run(make_operator(ScriptedPort()), row)

        assert metadata["failed_docs_count"] == 1
