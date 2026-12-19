# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""`docling_confidence`, low-quality count and requested-JSON failures at the extract operator level."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pyarrow as pa
import pytest

from docpipe.core.constants.constants import ExecutionStatus, Metrics
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.incremental_metadata.adapters.stores.filesystem import FilesystemIncrementalMetadataStore
from docpipe.core.incremental_metadata.application.services import IncrementalUpdateService
from docpipe.core.operators.docling_confidence import DOCLING_CONFIDENCE_TYPE
from docpipe.core.operators.extract.extract_operator import ExtractOperator
from docpipe.core.operators.vectordb.metadata_fetcher import compute_default_feature_mappings
from docpipe.integrations.litellm.client import LiteLLMLLMClient
from tests.fixtures.docling_structure import load_result

CONFIDENCE = OperatorConstants.Columns.DOCLING_CONFIDENCE
JSON_COLUMN = OperatorConstants.Columns.CONTENT_JSON


def _confidence(*, low_grade: str, pages: int = 1) -> dict:
    """A `docling_confidence` value as the adapters return it."""
    scores = {"mean_grade": "good", "low_grade": low_grade, "mean_score": 0.8, "low_score": 0.6}
    return {**scores, "parse_score": 0.9, "layout_score": None, "table_score": None, "ocr_score": 0.7, "pages": [
        {"page_no": number, **scores, "parse_score": 0.9, "layout_score": None, "table_score": None, "ocr_score": 0.7}
        for number in range(1, pages + 1)
    ]}  # fmt: skip


def _extracted(*, text: str, confidence: dict | None) -> dict:
    return {"success": True, "content": text, "docling_confidence": confidence, "metadata": {"page_count": 1}}


def _failed(*, reason: str) -> dict:
    return {"success": False, "error": reason, "content": None, "metadata": {}}


def _table(*, names: list[str]) -> pa.Table:
    return pa.table(
        {
            "id": [f"id_{name}" for name in names],
            "name": names,
            "path": [f"/tmp/{name}" for name in names],
            "binary_content": [name.encode() for name in names],
        }
    )


def _operator(*, with_entities: bool = False, results: dict[str, dict]) -> ExtractOperator:
    """An operator whose text adapter answers from `results` by document name."""
    config: dict = {"text_extraction": {"provider": "docling_library"}, "max_workers": 2}
    if with_entities:
        config["entity_extraction"] = {
            "provider": "litellm",
            "provider_config": {
                "model_id": "openai/llama3.2",
                "api_base": "http://localhost:11434/v1",
                "api_key": "t",
            },  # pragma: allowlist secret
            "custom_schema": {"title": "string"},
        }
    with patch.object(LiteLLMLLMClient, "__init__", return_value=None):
        operator = ExtractOperator(config=config)
    operator.text_adapter.extract_single_document = MagicMock(
        side_effect=lambda *, file_path, binary_content, **kw: results[file_path.rsplit("/", 1)[-1]]
    )
    if with_entities:
        operator.entity_adapter.extract_entities_single = MagicMock(
            return_value={"success": True, "entities": {"title": "t"}, "error": None}
        )
    return operator


@pytest.mark.unit
class TestConfidenceColumn:
    @pytest.mark.parametrize("with_entities", [False, True], ids=["text_only", "streaming_text_and_entities"])
    def test_rows_stay_aligned_after_a_failed_middle_document(self, with_entities):
        results = {
            "a.pdf": _extracted(text="A", confidence=_confidence(low_grade="good")),
            "b.pdf": _failed(reason="converter crashed"),
            "c.pdf": _extracted(text="C", confidence=_confidence(low_grade="fair", pages=2)),
        }
        operator = _operator(with_entities=with_entities, results=results)

        tables, metadata = operator.transform(_table(names=["a.pdf", "b.pdf", "c.pdf"]))

        table = tables[0]
        assert table["name"].to_pylist() == ["a.pdf", "c.pdf"]
        assert table.schema.field(CONFIDENCE).type == DOCLING_CONFIDENCE_TYPE
        a_confidence, c_confidence = table[CONFIDENCE].to_pylist()
        assert (a_confidence["low_grade"], len(a_confidence["pages"])) == ("good", 1)
        assert (c_confidence["low_grade"], len(c_confidence["pages"])) == ("fair", 2)
        assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 1

    @pytest.mark.parametrize("with_entities", [False, True], ids=["text_only", "streaming_text_and_entities"])
    def test_batch_without_reports_keeps_the_type_and_concatenates_with_a_batch_that_has_them(self, with_entities):
        no_reports = _operator(
            with_entities=with_entities, results={"a.txt": _extracted(text="A", confidence=None)}
        ).transform(_table(names=["a.txt"]))[0][0]
        with_reports = _operator(
            with_entities=with_entities,
            results={"b.pdf": _extracted(text="B", confidence=_confidence(low_grade="good"))},
        ).transform(_table(names=["b.pdf"]))[0][0]

        assert no_reports[CONFIDENCE].to_pylist() == [None]
        assert no_reports.schema.field(CONFIDENCE).type == DOCLING_CONFIDENCE_TYPE
        combined = pa.concat_tables([no_reports.select(with_reports.column_names), with_reports])
        assert combined.num_rows == 2

    def test_both_modes_give_the_same_column_type_and_values(self):
        results = {
            "a.pdf": _extracted(text="A", confidence=_confidence(low_grade="good")),
            "b.pdf": _extracted(text="B", confidence=None),
        }
        names = ["a.pdf", "b.pdf"]

        text_only = _operator(results=results).transform(_table(names=names))[0][0]
        streaming = _operator(with_entities=True, results=results).transform(_table(names=names))[0][0]

        assert text_only.schema.field(CONFIDENCE).type == streaming.schema.field(CONFIDENCE).type
        assert text_only[CONFIDENCE].to_pylist() == streaming[CONFIDENCE].to_pylist()

    @pytest.mark.parametrize("with_entities", [False, True], ids=["text_only", "streaming_text_and_entities"])
    def test_pre_existing_confidence_column_is_replaced_not_duplicated(self, with_entities):
        results = {
            "a.pdf": _extracted(text="A", confidence=_confidence(low_grade="good")),
            "b.pdf": _extracted(text="B", confidence=_confidence(low_grade="fair", pages=2)),
        }
        input_table = _table(names=["a.pdf", "b.pdf"]).append_column(CONFIDENCE, pa.nulls(2, type=pa.null()))
        operator = _operator(with_entities=with_entities, results=results)

        table = operator.transform(input_table)[0][0]

        assert table.column_names.count(CONFIDENCE) == 1
        assert table.schema.field(CONFIDENCE).type == DOCLING_CONFIDENCE_TYPE
        a_conf, b_conf = table[CONFIDENCE].to_pylist()
        assert (a_conf["low_grade"], len(a_conf["pages"])) == ("good", 1)
        assert (b_conf["low_grade"], len(b_conf["pages"])) == ("fair", 2)

    @pytest.mark.parametrize("with_entities", [False, True], ids=["text_only", "streaming_text_and_entities"])
    def test_duplicate_legacy_confidence_columns_are_replaced_not_aborted(self, with_entities):
        results = {
            "a.pdf": _extracted(text="A", confidence=_confidence(low_grade="good")),
            "b.pdf": _extracted(text="B", confidence=_confidence(low_grade="fair", pages=2)),
        }
        input_table = (
            _table(names=["a.pdf", "b.pdf"])
            .append_column(CONFIDENCE, pa.nulls(2, type=pa.null()))
            .append_column(CONFIDENCE, pa.array([None, None], type=DOCLING_CONFIDENCE_TYPE))
        )
        assert input_table.column_names.count(CONFIDENCE) == 2
        operator = _operator(with_entities=with_entities, results=results)

        table = operator.transform(input_table)[0][0]

        assert table.column_names.count(CONFIDENCE) == 1
        assert table.schema.field(CONFIDENCE).type == DOCLING_CONFIDENCE_TYPE
        a_conf, b_conf = table[CONFIDENCE].to_pylist()
        assert (a_conf["low_grade"], len(a_conf["pages"])) == ("good", 1)
        assert (b_conf["low_grade"], len(b_conf["pages"])) == ("fair", 2)

    @pytest.mark.parametrize(
        ("layout_score", "page_key"),
        [
            pytest.param(10**400, None, id="score_overflow"),
            pytest.param(None, "2147483648", id="page_key_above_int32"),
            pytest.param(10**400, "2147483648", id="both"),
        ],
    )
    @pytest.mark.parametrize("with_entities", [False, True], ids=["text_only", "streaming_text_and_entities"])
    def test_out_of_range_confidence_values_keep_both_rows(self, with_entities, layout_score, page_key):
        bad_response = load_result("invoice.pdf")
        if layout_score is not None:
            bad_response["confidence"]["layout_score"] = layout_score
        if page_key is not None:
            bad_response["confidence"]["pages"][page_key] = {"low_grade": "poor"}
        responses = {"invoice.pdf": bad_response, "contract.pdf": load_result("contract.pdf")}

        with _serve_operator(responses=responses, with_entities=with_entities) as operator:
            tables, metadata = operator.transform(_table(names=["invoice.pdf", "contract.pdf"]))

        table = tables[0]
        assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 0
        assert table["name"].to_pylist() == ["invoice.pdf", "contract.pdf"]
        assert table.schema.field(CONFIDENCE).type == DOCLING_CONFIDENCE_TYPE
        bad_conf, good_conf = table[CONFIDENCE].to_pylist()
        if layout_score is not None:
            assert bad_conf["layout_score"] is None
        assert [page["page_no"] for page in bad_conf["pages"]] == [1]
        assert good_conf["low_grade"] == load_result("contract.pdf")["confidence"]["low_grade"]


@pytest.mark.unit
class TestLowQualityCount:
    @pytest.mark.parametrize("with_entities", [False, True], ids=["text_only", "streaming_text_and_entities"])
    def test_poor_documents_are_counted_listed_and_still_extracted(self, with_entities):
        results = {
            "a.pdf": _extracted(text="A", confidence=_confidence(low_grade="poor")),
            "b.pdf": _extracted(text="B", confidence=_confidence(low_grade="poor")),
            "c.pdf": _extracted(text="C", confidence=_confidence(low_grade="good")),
        }
        operator = _operator(with_entities=with_entities, results=results)

        tables, metadata = operator.transform(_table(names=["a.pdf", "b.pdf", "c.pdf"]))

        assert tables[0].num_rows == 3
        assert metadata[Metrics.External.LOW_QUALITY_DOCS] == 2
        assert sorted(item["doc_name"] for item in metadata[Metrics.External.LOW_QUALITY_DOCUMENTS]) == [
            "a.pdf",
            "b.pdf",
        ]
        assert metadata[Metrics.External.LOW_QUALITY_DOCUMENTS][0].keys() == {"doc_id", "doc_name", "low_grade"}
        assert metadata[Metrics.External.NODE_STATUS] == ExecutionStatus.COMPLETED.value
        assert "low_quality" not in " ".join(tables[0].column_names)

    @pytest.mark.parametrize("grade", ["fair", "good", "excellent", "unspecified", None])
    def test_other_grades_and_missing_confidence_are_not_counted(self, grade):
        confidence = None if grade is None else _confidence(low_grade=grade)
        operator = _operator(results={"a.pdf": _extracted(text="A", confidence=confidence)})

        _, metadata = operator.transform(_table(names=["a.pdf"]))

        assert Metrics.External.LOW_QUALITY_DOCS not in metadata
        assert Metrics.External.LOW_QUALITY_DOCUMENTS not in metadata

    def test_a_low_quality_document_that_fails_extraction_is_not_counted(self):
        operator = _operator(results={"a.pdf": _extracted(text="A", confidence=None), "b.pdf": _failed(reason="boom")})

        _, metadata = operator.transform(_table(names=["a.pdf", "b.pdf"]))

        assert Metrics.External.LOW_QUALITY_DOCS not in metadata


@contextmanager
def _serve_operator(*, responses: dict[str, dict], with_entities: bool = False) -> Iterator[ExtractOperator]:
    """An operator on the docling_serve provider (JSON requested) whose server answers from `responses`."""
    config: dict = {
        "text_extraction": {
            "provider": "docling_serve",
            "provider_config": {"base_url": "http://serve", "additional_formats": ["json"]},
        },
        "max_workers": 1,
    }
    if with_entities:
        config["entity_extraction"] = {
            "provider": "litellm",
            "provider_config": {
                "model_id": "openai/llama3.2",
                "api_base": "http://localhost:11434/v1",
                "api_key": "t",
            },  # pragma: allowlist secret
            "custom_schema": {"title": "string"},
        }
    client = MagicMock()
    client.process_document.side_effect = lambda *, filename, **kw: responses[filename]
    with (
        patch(
            "docpipe.core.operators.extract.adapters.outbound.text_extraction.docling_serve_adapter.DoclingServeClient",
            return_value=client,
        ),
        patch.object(LiteLLMLLMClient, "__init__", return_value=None),
    ):
        operator = ExtractOperator(config=config)
        if with_entities:
            operator.entity_adapter.extract_entities_single = MagicMock(
                return_value={"success": True, "entities": {"title": "t"}, "error": None}
            )
        yield operator


def _without_json(*, name: str) -> dict:
    response = load_result(name)
    del response["document"]["json_content"]
    return response


@pytest.mark.unit
class TestRequestedJsonFailures:
    def test_document_without_json_is_failed_and_the_others_are_processed(self):
        responses = {"invoice.pdf": _without_json(name="invoice.pdf"), "contract.pdf": load_result("contract.pdf")}

        with _serve_operator(responses=responses) as operator:
            tables, metadata = operator.transform(_table(names=["invoice.pdf", "contract.pdf"]))

        assert tables[0]["name"].to_pylist() == ["contract.pdf"]
        assert JSON_COLUMN in tables[0].column_names
        assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 1
        assert metadata[Metrics.External.PROCESSED_DOCS] == 1
        failed = metadata[Metrics.External.FAILED_DOCS][0]
        assert failed["name"] == "invoice.pdf"
        assert "returned no JSON" in failed["reason"]
        assert metadata[Metrics.External.NODE_STATUS] == ExecutionStatus.COMPLETED_WITH_ERRORS.value

    def test_document_failed_for_its_json_is_not_recorded_as_processed_and_is_extracted_on_the_next_run(self, tmp_path):
        input_table = _table(names=["invoice.pdf", "contract.pdf"]).append_column(
            OperatorConstants.Metadata.MODIFIED_TIME, pa.array([100, 200], type=pa.int64())
        )
        service = IncrementalUpdateService(
            store=FilesystemIncrementalMetadataStore(config={"base_dir": str(tmp_path), "lock_timeout": 5.0})
        )

        first_run = {"invoice.pdf": _without_json(name="invoice.pdf"), "contract.pdf": load_result("contract.pdf")}
        with _serve_operator(responses=first_run) as operator:
            first_result = operator.transform(input_table)[0][0]
        service.save_metadata_for_incremental_update(job_id="job", job_run_id="run-1", tables=[first_result])

        assert set(service.get_all_processed_docs(job_id="job")) == {"id_contract.pdf"}

        unprocessed = input_table.filter(
            pa.compute.invert(pa.compute.is_in(input_table["id"], pa.array(["id_contract.pdf"])))
        )
        with _serve_operator(responses={"invoice.pdf": load_result("invoice.pdf")}) as operator:
            retried = operator.transform(unprocessed)[0][0]

        assert retried["name"].to_pylist() == ["invoice.pdf"]
        assert json.loads(retried[JSON_COLUMN][0].as_py()) == load_result("invoice.pdf")["document"]["json_content"]


@pytest.mark.unit
class TestOperatorContract:
    def test_heading_hierarchy_that_is_not_a_boolean_is_rejected_naming_the_key(self):
        operator = ExtractOperator(
            config={"text_extraction": {"provider": "docling_serve", "provider_config": {"heading_hierarchy": "yes"}}}
        )
        errors: list[str] = []

        operator.validate(errors, [], [])

        assert any("heading_hierarchy" in error for error in errors)

    @pytest.mark.parametrize("provider", ["docling_serve", "docling_library"])
    def test_boolean_heading_hierarchy_is_accepted(self, provider):
        operator = ExtractOperator(
            config={"text_extraction": {"provider": provider, "provider_config": {"heading_hierarchy": True}}}
        )
        errors: list[str] = []

        operator.validate(errors, [], [])

        assert not any("heading_hierarchy" in error for error in errors)

    def test_heading_hierarchy_is_listed_for_both_providers_with_a_false_default(self):
        providers = ExtractOperator.get_metadata()["attributes"]["text_extraction"]["properties"]["provider_config"][
            "providers"
        ]

        for provider in ("docling_serve", "docling_library"):
            field = providers[provider]["properties"]["heading_hierarchy"]
            assert field["default"] is False
            assert field["type"] == "boolean"

    def test_confidence_feature_is_declared_but_never_vector_db_mapped(self):
        features = ExtractOperator.get_metadata()["features"]

        feature = features[CONFIDENCE]
        assert feature[OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB] is False
        assert OperatorConstants.Misc.MANDATORY not in feature[OperatorConstants.Misc.TAGS]
        mapped = {item[OperatorConstants.Misc.FEATURE_NAME] for item in compute_default_feature_mappings(features)}
        assert CONFIDENCE not in mapped

    def test_no_other_column_is_declared_for_structure_or_low_quality(self):
        features = ExtractOperator.get_metadata()["features"]

        assert "structure" not in features
        assert not any("low_quality" in name for name in features)

    def test_zero_row_input_is_returned_as_before(self):
        operator = _operator(results={})
        empty = _table(names=[]).slice(0, 0)

        tables, metadata = operator.transform(empty)

        assert tables[0].num_rows == 0
        assert CONFIDENCE not in tables[0].column_names
        assert Metrics.External.LOW_QUALITY_DOCS not in metadata


@pytest.mark.unit
class TestStructurePreservationSampleFlow:
    def test_sample_flow_runs_end_to_end_against_recorded_v1_doclang_responses(self):
        from pathlib import Path

        from docpipe.core.assets.flows.application.services.authoring_compiler import AuthoringCompiler
        from docpipe.core.assets.flows.domain.models.authoring_flow import AuthoringFlow, FlowSource
        from docpipe.core.constants.constants import DocpipeConstants
        from docpipe.core.operators.functional.chunker import ChunkerOperator
        from docpipe.core.orchestration.flow_executor import FlowExecutor
        from docpipe.core.orchestration.python.python_orchestrator import PythonOrchestrator
        from tests.fixtures.docling_structure.chunking import hybrid_chunker

        sample_path = Path("sample_flows/advanced/structure_preservation.json")
        raw_flow = json.loads(sample_path.read_text())
        raw_flow[DocpipeConstants.FLOW_SOURCE] = FlowSource.PROGRAMMATIC
        compiled = AuthoringCompiler().compile(authoring_flow=AuthoringFlow.from_dict(data=raw_flow))

        captured_docs: dict[str, dict] = {}
        extract_outputs: list[tuple[list[pa.Table], dict]] = []
        chunk_outputs: list[tuple[list[pa.Table], dict]] = []
        serve_client = MagicMock()

        def fake_process_document(*, binary_content: bytes, filename: str, options: dict) -> dict:
            recorded = load_result(filename)
            captured_docs[filename] = recorded
            return recorded

        serve_client.process_document.side_effect = fake_process_document

        orig_extract_transform = ExtractOperator.transform
        orig_chunk_transform = ChunkerOperator.transform

        def record_extract(self_op: ExtractOperator, table: pa.Table) -> tuple[list[pa.Table], dict]:
            result = orig_extract_transform(self_op, table)
            extract_outputs.append(result)
            return result

        def record_chunk(self_op: ChunkerOperator, table: pa.Table) -> tuple[list[pa.Table], dict]:
            result = orig_chunk_transform(self_op, table)
            chunk_outputs.append(result)
            return result

        orchestrator = PythonOrchestrator(job_stats_service=None)
        executor = FlowExecutor(flow_def=compiled, orchestrator=orchestrator)

        with (
            patch(
                "docpipe.core.operators.extract.adapters.outbound.text_extraction.docling_serve_adapter.DoclingServeClient",
                return_value=serve_client,
            ),
            patch.object(ChunkerOperator, "_get_docling_chunker", return_value=hybrid_chunker(max_tokens=512)),
            patch.object(ExtractOperator, "transform", autospec=True, side_effect=record_extract),
            patch.object(ChunkerOperator, "transform", autospec=True, side_effect=record_chunk),
        ):
            executor.execute(
                orchestrator=orchestrator,
                params={DocpipeConstants.JOB_ID: "sample-job", DocpipeConstants.JOB_RUN_ID: "sample-run"},
            )

        expected_names = {
            "bill.pdf",
            "checklist.docx",
            "contract.pdf",
            "invoice.pdf",
            "page.html",
            "sales.pptx",
            "stock.xlsx",
            "table.pdf",
        }
        assert set(captured_docs) == expected_names
        assert len(extract_outputs) == 1
        assert len(chunk_outputs) == 1

        extract_table = pa.concat_tables(extract_outputs[0][0])
        extract_meta = extract_outputs[0][1]
        assert extract_table.num_rows == 8
        assert extract_meta[Metrics.External.PROCESSED_DOCS] == 8
        assert extract_meta[Metrics.External.FAILED_DOCS_COUNT] == 0
        for row in extract_table.to_pylist():
            assert row["content"] == captured_docs[row["name"]]["document"]["doclang_content"]

        chunk_table = pa.concat_tables(chunk_outputs[0][0])
        chunk_meta = chunk_outputs[0][1]
        assert chunk_table.num_rows == 8
        assert chunk_meta[Metrics.External.FAILED_DOCS_COUNT] == 0
        assert chunk_meta[Metrics.External.STRUCTURE_DOCS] == 8
        assert chunk_meta[Metrics.External.STRUCTURE_UNPARSED_DOCS] == 0
        assert JSON_COLUMN in chunk_table.column_names
        for row_chunks in chunk_table[OperatorConstants.Columns.CHUNKED_CONTENT].to_pylist():
            assert row_chunks
            assert all(chunk[OperatorConstants.Columns.STRUCTURE] is not None for chunk in row_chunks)
