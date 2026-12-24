# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The chunker with `content_json`: chunk source, counters, fixed type, storage and downstream use."""

import json
from unittest.mock import MagicMock, patch

import pyarrow as pa
import pytest
from docling_core.types.doc import DoclingDocument, RefItem
from langchain_core.documents import Document

from docpipe.core.constants.constants import DocpipeConstants, ExecutionStatus, Metrics
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.docling_confidence import DOCLING_CONFIDENCE_TYPE, from_serve_response
from docpipe.core.operators.functional.chunk_structure import CHUNK_STRUCTURE_TYPE
from docpipe.core.operators.functional.chunker import ChunkerOperator
from docpipe.core.operators.functional.embeddings.embeddings_operator import EmbeddingsOperator
from docpipe.core.operators.vectordb.adapters.outbound.milvus.batch_processor import MilvusBatchProcessor
from docpipe.core.operators.vectordb.adapters.outbound.opensearch.batch_processor import OpenSearchBatchProcessor
from docpipe.core.operators.vectordb.metadata_fetcher import compute_default_feature_mappings
from docpipe.utils.core.memmap_file_utils import load_chunks_from_file
from docpipe.utils.data.schema_utils import _combine_tables
from tests.fixtures.docling_structure import content_json, doclang, load_document, load_result
from tests.fixtures.docling_structure.chunking import chunks_of, hybrid_chunker
from tests.fixtures.docling_structure.structure_to_text import chunked_row

CHUNKER_MODULE = "docpipe.core.operators.functional.chunker"
CONTENT_JSON = OperatorConstants.Columns.CONTENT_JSON
CHUNKED = OperatorConstants.Columns.CHUNKED_CONTENT
STRUCTURE = OperatorConstants.Columns.STRUCTURE
UNLOADABLE_JSON = '{"name": "x", "version": "9.0.0"}'


@pytest.fixture(autouse=True)
def word_tokenizer_chunker():
    """Docling's HybridChunker with a word-count tokenizer, so tests need no model download."""
    with patch.object(ChunkerOperator, "_get_docling_chunker", return_value=hybrid_chunker(max_tokens=64)):
        yield


_DOC = Document(page_content="text", metadata={})


def _operator(**config) -> ChunkerOperator:
    return ChunkerOperator({"chunk_type": "hybrid", "doc_column": "content", **config})


def _rows(*, names: list[str], json_values: list[str | None] | None = None, with_json_column: bool = True) -> pa.Table:
    columns: dict[str, list] = {
        "id": names,
        "name": names,
        "content": [doclang(name) if name.endswith((".pdf", ".docx")) else "# Heading\n\nSome text." for name in names],
    }
    if with_json_column:
        columns[CONTENT_JSON] = json_values if json_values is not None else [content_json(name) for name in names]
    return pa.table(columns)


def _chunks(table: pa.Table) -> list[list[dict]]:
    return table[CHUNKED].to_pylist()


def _warnings(logger_mock: MagicMock) -> list[str]:
    return [call.args[0] % call.args[1:] for call in logger_mock.warning.call_args_list]


@pytest.mark.unit
class TestChunksCutFromTheJsonDocument:
    def test_chunks_are_those_of_the_hybrid_chunker_for_the_json_document_and_have_no_doclang_tags(self):
        names = ["invoice.pdf"]

        tables, metadata = _operator().transform(_rows(names=names))

        chunks = _chunks(tables[0])[0]
        expected = [chunk.text for chunk in chunks_of(document=load_document("invoice.pdf"), max_tokens=64)]
        assert [chunk["chunk"] for chunk in chunks] == expected
        assert not any("<" in chunk["chunk"] and ">" in chunk["chunk"] for chunk in chunks)
        assert all(chunk[STRUCTURE] is not None for chunk in chunks)
        assert [chunk["chunk_sequence_number"] for chunk in chunks] == list(range(len(chunks)))
        assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 0

    def test_doclang_document_column_gives_json_boxes_in_original_page_coordinates(self):
        tables, _ = _operator(doc_format="doclang").transform(_rows(names=["invoice.pdf"]))

        element = _chunks(tables[0])[0][0][STRUCTURE]["elements"][0]
        source = load_document("invoice.pdf").texts[int(element["ref"].rsplit("/", 1)[1])].prov[0].bbox
        box = element["provenance"][0]
        assert (box["l"], box["t"], box["r"], box["b"]) == (source.l, source.t, source.r, source.b)
        assert box["coord_origin"] == source.coord_origin.value

    def test_element_refs_resolve_in_the_row_json(self):
        tables, _ = _operator().transform(_rows(names=["invoice.pdf"]))

        document = DoclingDocument.model_validate_json(tables[0][CONTENT_JSON][0].as_py())
        refs = {RefItem(cref=ref).resolve(document).self_ref for ref in _refs(tables[0])}
        assert refs == set(_refs(tables[0]))

    def test_text_inside_pictures_reaches_the_chunks(self):
        tables, _ = _operator().transform(_rows(names=["bill.pdf"]))

        text = " ".join(chunk["chunk"] for chunk in _chunks(tables[0])[0])
        assert "CITY ELECTRIC SUPPLY" in text
        assert "BL-77120" in text

    def test_hidden_spreadsheet_table_is_in_no_chunk_and_no_structure_entry(self):
        tables, _ = _operator().transform(_rows(names=["stock.xlsx"]))

        chunks = _chunks(tables[0])[0]
        assert not any("classified-alpha" in chunk["chunk"] or "Hidden key" in chunk["chunk"] for chunk in chunks)
        document = load_document("stock.xlsx")
        hidden = [table.self_ref for table in document.tables if table.content_layer.value == "invisible"]
        visible = [table.self_ref for table in document.tables if table.content_layer.value != "invisible"]
        assert hidden
        listed = {t["ref"] for chunk in chunks for t in chunk[STRUCTURE]["tables"]}
        elements = {e["ref"] for chunk in chunks for e in chunk[STRUCTURE]["elements"]}
        assert listed == set(visible)
        assert not elements & set(hidden)


def _refs(table: pa.Table) -> list[str]:
    return [e["ref"] for chunks in _chunks(table) for chunk in chunks for e in chunk[STRUCTURE]["elements"]]


@pytest.mark.unit
class TestRowsWithoutStructure:
    def test_input_without_a_json_column_keeps_todays_chunks_type_and_metadata(self):
        with patch(f"{CHUNKER_MODULE}.logger") as logger:
            tables, metadata = _operator().transform(_rows(names=["page.html"], with_json_column=False))

        value_type = tables[0].schema.field(CHUNKED).type.value_type
        assert value_type.names == ["chunk", "chunk_sequence_number", "start_index"]
        assert STRUCTURE not in _chunks(tables[0])[0][0]
        assert Metrics.External.STRUCTURE_DOCS not in metadata
        assert Metrics.External.STRUCTURE_UNPARSED_DOCS not in metadata
        assert _warnings(logger) == []

    def test_row_without_json_in_a_table_that_has_the_column_gets_the_same_chunks_and_null_structure(self):
        without_column, _ = _operator().transform(_rows(names=["page.html"], with_json_column=False))

        with_column, metadata = _operator().transform(_rows(names=["page.html"], json_values=[None]))

        before = _chunks(without_column[0])[0]
        after = _chunks(with_column[0])[0]
        assert [{k: v for k, v in c.items() if k != STRUCTURE} for c in after] == before
        assert all(c[STRUCTURE] is None for c in after)
        assert Metrics.External.STRUCTURE_DOCS not in metadata

    @pytest.mark.parametrize("chunk_type", ["simple", "semantic"])
    def test_simple_and_semantic_never_read_the_json(self, chunk_type):
        operator = _operator(chunk_type=chunk_type)
        rows = _rows(names=["invoice.pdf"])
        with (
            patch.object(operator, "_split_text", return_value=[_DOC]) as split,
            patch.object(ChunkerOperator, "_load_docling_json") as load,
        ):
            tables, metadata = operator.transform(rows)

        assert split.call_count == 1
        load.assert_not_called()
        assert Metrics.External.STRUCTURE_DOCS not in metadata
        assert STRUCTURE not in tables[0].schema.field(CHUNKED).type.value_type.names

    def test_simple_chunking_output_is_equal_with_and_without_the_json_column(self):
        names = ["page.html"]
        plain, _ = _operator(chunk_type="simple").transform(_rows(names=names, with_json_column=False))
        with_json, _ = _operator(chunk_type="simple").transform(
            _rows(names=names, json_values=[content_json("page.html")])
        )

        assert _chunks(with_json[0]) == _chunks(plain[0])

    def test_remote_provider_never_reads_the_json(self):
        operator = _operator(provider="docling_serve")
        with (
            patch.object(operator, "_docling_serve_split_text", return_value=[_DOC]) as remote,
            patch.object(ChunkerOperator, "_load_docling_json") as load,
        ):
            tables, metadata = operator.transform(_rows(names=["invoice.pdf"]))

        remote.assert_called_once()
        load.assert_not_called()
        assert STRUCTURE not in tables[0].schema.field(CHUNKED).type.value_type.names
        assert Metrics.External.STRUCTURE_DOCS not in metadata


@pytest.mark.unit
class TestUnloadableJson:
    def test_unloadable_json_falls_back_to_todays_chunks_is_counted_and_not_failed(self):
        fallback, _ = _operator().transform(_rows(names=["page.html"], with_json_column=False))

        tables, metadata = _operator().transform(_rows(names=["page.html"], json_values=[UNLOADABLE_JSON]))

        chunks = _chunks(tables[0])[0]
        assert [{k: v for k, v in c.items() if k != STRUCTURE} for c in chunks] == _chunks(fallback[0])[0]
        assert all(c[STRUCTURE] is None for c in chunks)
        assert metadata[Metrics.External.STRUCTURE_UNPARSED_DOCS] == 1
        assert metadata[Metrics.External.STRUCTURE_DOCS] == 0
        assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 0
        assert metadata[Metrics.External.PROCESSED_DOCS] == 1

    def test_mixed_rows_are_counted_and_warned_once_without_changing_node_status(self):
        json_values = [content_json("invoice.pdf"), content_json("contract.pdf"), UNLOADABLE_JSON, None]
        names = ["invoice.pdf", "contract.pdf", "page.html", "other.html"]
        clean_metadata = _operator().transform(_rows(names=["page.html"], with_json_column=False))[1]

        with patch(f"{CHUNKER_MODULE}.logger") as logger:
            tables, metadata = _operator().transform(_rows(names=names, json_values=json_values))

        assert metadata[Metrics.External.STRUCTURE_DOCS] == 2
        assert metadata[Metrics.External.STRUCTURE_UNPARSED_DOCS] == 1
        assert metadata[Metrics.External.NODE_STATUS] == clean_metadata[Metrics.External.NODE_STATUS]
        assert metadata[Metrics.External.NODE_STATUS] == ExecutionStatus.COMPLETED.value
        assert len(_warnings(logger)) == 1
        assert "1 document(s)" in _warnings(logger)[0]
        assert "cannot be loaded as a DoclingDocument" in _warnings(logger)[0]
        assert tables[0].num_rows == 4

    def test_all_loadable_documents_are_all_counted_and_never_warned(self):
        with patch(f"{CHUNKER_MODULE}.logger") as logger:
            _, metadata = _operator().transform(_rows(names=["invoice.pdf", "contract.pdf", "table.pdf"]))

        assert metadata[Metrics.External.STRUCTURE_DOCS] == 3
        assert metadata[Metrics.External.STRUCTURE_UNPARSED_DOCS] == 0
        assert _warnings(logger) == []

    def test_two_unloadable_documents_give_one_warning_naming_two(self):
        names = ["a.html", "b.html"]
        with patch(f"{CHUNKER_MODULE}.logger") as logger:
            _operator().transform(_rows(names=names, json_values=[UNLOADABLE_JSON, "not json at all"]))

        assert len(_warnings(logger)) == 1
        assert "2 document(s)" in _warnings(logger)[0]

    def test_column_with_only_null_values_adds_no_counters_and_no_warning(self):
        with patch(f"{CHUNKER_MODULE}.logger") as logger:
            _, metadata = _operator().transform(_rows(names=["a.html"], json_values=[None]))

        assert Metrics.External.STRUCTURE_DOCS not in metadata
        assert _warnings(logger) == []

    def test_empty_json_text_counts_as_unloadable_and_is_warned(self):
        with patch(f"{CHUNKER_MODULE}.logger") as logger:
            tables, metadata = _operator().transform(_rows(names=["a.html", "b.html"], json_values=["", "  "]))

        assert metadata[Metrics.External.STRUCTURE_UNPARSED_DOCS] == 2
        assert metadata[Metrics.External.STRUCTURE_DOCS] == 0
        assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 0
        assert "2 document(s)" in _warnings(logger)[0]
        assert all(chunk[STRUCTURE] is None for chunks in _chunks(tables[0]) for chunk in chunks)

    @pytest.mark.parametrize("ref", ["#/texts/9999", "#/bogus/0", "#", "#/pages/0"])
    def test_dangling_ref_in_json_counts_as_unloadable_and_keeps_markdown_chunks(self, ref):
        broken = load_result("invoice.pdf")["document"]["json_content"]
        broken["body"]["children"][0]["$ref"] = ref
        table = _rows(names=["invoice.pdf"], json_values=[json.dumps(broken)])

        with patch(f"{CHUNKER_MODULE}.logger") as logger:
            tables, metadata = _operator().transform(table)

        assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 0
        assert metadata[Metrics.External.STRUCTURE_UNPARSED_DOCS] == 1
        assert metadata[Metrics.External.STRUCTURE_DOCS] == 0
        assert "1 document(s)" in _warnings(logger)[0]
        assert tables[0].num_rows == 1
        assert _chunks(tables[0])[0]
        assert all(chunk[STRUCTURE] is None for chunk in _chunks(tables[0])[0])

    def test_blank_primary_text_does_not_drop_a_row_with_loadable_json(self):
        table = _rows(names=["invoice.pdf"]).set_column(2, "content", pa.array(["  "]))

        tables, metadata = _operator().transform(table)

        assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 0
        assert metadata[Metrics.External.STRUCTURE_DOCS] == 1
        assert tables[0].num_rows == 1
        assert all(chunk[STRUCTURE] is not None for chunk in _chunks(tables[0])[0])

    @pytest.mark.parametrize("json_value", [None, UNLOADABLE_JSON, ""])
    def test_blank_primary_text_without_loadable_json_still_fails_the_document(self, json_value):
        table = _rows(names=["page.html"], json_values=[json_value]).set_column(2, "content", pa.array([" "]))

        tables, metadata = _operator().transform(table)

        assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 1
        assert tables[0].num_rows == 0

    def test_chunking_failure_is_recorded_as_a_failed_document_and_not_counted(self):
        operator = _operator()
        with patch.object(operator, "_get_docling_chunker", side_effect=RuntimeError("boom")):
            tables, metadata = operator.transform(_rows(names=["invoice.pdf"]))

        assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 1
        assert metadata[Metrics.External.NODE_STATUS] == ExecutionStatus.COMPLETED_WITH_ERRORS.value
        assert metadata[Metrics.External.STRUCTURE_DOCS] == 0
        assert tables[0].num_rows == 0


@pytest.mark.unit
class TestFixedChunkedContentType:
    def test_inline_type_is_the_fixed_structure_type_for_documents_with_and_without_tables(self):
        names = ["invoice.pdf", "contract.pdf"]

        tables, _ = _operator().transform(_rows(names=names))

        chunk_type = tables[0].schema.field(CHUNKED).type.value_type
        assert chunk_type.field(STRUCTURE).type == CHUNK_STRUCTURE_TYPE
        assert chunk_type.names == ["chunk", "chunk_sequence_number", "start_index", STRUCTURE]
        with_tables, without_tables = [
            [chunk[STRUCTURE]["tables"] for chunk in chunks] for chunks in _chunks(tables[0])
        ]
        assert any(with_tables)
        assert not any(without_tables)

    def test_batches_with_and_without_tables_concatenate(self):
        first, _ = _operator().transform(_rows(names=["invoice.pdf"]))
        second, _ = _operator().transform(_rows(names=["contract.pdf"]))

        combined = _combine_tables(first + second, "chunker")

        assert combined is not None
        assert combined.num_rows == 2

    @pytest.mark.parametrize("values", [[None], [UNLOADABLE_JSON]], ids=["null", "unloadable"])
    def test_batch_with_no_loadable_json_has_the_same_type_and_combines_with_a_structured_batch(self, values):
        structured, _ = _operator().transform(_rows(names=["invoice.pdf"]))
        empty, _ = _operator().transform(_rows(names=["page.html"], json_values=values))

        assert empty[0].schema.field(CHUNKED).type == structured[0].schema.field(CHUNKED).type
        assert all(c[STRUCTURE] is None for c in _chunks(empty[0])[0])
        combined = _combine_tables(structured + empty, "chunker")
        assert combined is not None
        assert combined.num_rows == 2

    def test_batches_with_a_json_column_combine_in_either_order(self):
        structured, _ = _operator().transform(_rows(names=["invoice.pdf"]))
        empty, _ = _operator().transform(_rows(names=["page.html"], json_values=[None]))

        combined = _combine_tables(empty + structured, "chunker")

        assert combined is not None
        assert combined.num_rows == 2

    def test_summarization_adds_summary_beside_structure(self):
        operator = _operator()
        operator.enable_summarization = True
        service = MagicMock()
        service.generate_summary_for_chunked_content.side_effect = lambda *, chunked_content: [
            chunk.__setitem__("summary", f"about {chunk['chunk_sequence_number']}") for chunk in chunked_content
        ]
        operator._summarization_service = service
        with patch.object(operator, "_initialize_summarization", return_value=True):
            tables, _ = operator.transform(_rows(names=["invoice.pdf"]))

        chunk_type = tables[0].schema.field(CHUNKED).type.value_type
        assert chunk_type.names == ["chunk", "chunk_sequence_number", "start_index", "summary", STRUCTURE]
        chunks = _chunks(tables[0])[0]
        assert all(c["summary"] and c[STRUCTURE] for c in chunks)

    def test_zero_row_input_returns_an_empty_table_without_type_errors(self):
        empty = _rows(names=[]).slice(0, 0)

        tables, metadata = _operator().transform(empty)

        assert tables[0].num_rows == 0
        assert Metrics.External.STRUCTURE_DOCS not in metadata

    def test_output_without_a_chunked_row_keeps_typed_chunked_content_and_combines(self):
        empty_input, failed_input = (
            _rows(names=[]).slice(0, 0),
            _rows(names=["page.html"], json_values=[None]).set_column(2, "content", pa.array([""])),
        )
        structured, _ = _operator().transform(_rows(names=["invoice.pdf"]))
        expected_type = structured[0].schema.field(CHUNKED).type

        for no_chunks in (empty_input, failed_input):
            tables, _ = _operator().transform(no_chunks)

            assert tables[0].num_rows == 0
            assert CHUNKED in tables[0].column_names
            assert tables[0].schema.field(CHUNKED).type == expected_type
            for batch_order in ([structured[0], tables[0]], [tables[0], structured[0]]):
                combined = _combine_tables(batch_order, "chunker")
                assert combined.num_rows == 1
                assert combined.schema.field(CHUNKED).type == expected_type

    @pytest.mark.parametrize("empty_kind", ["zero_row", "all_failed"])
    def test_memmap_batch_combines_with_empty_batches_in_both_orders(self, tmp_path, empty_kind):
        operator = _operator(**{DocpipeConstants.MEMMAP_THRESHOLD: 0.000001})
        empty_input = (
            _rows(names=[]).slice(0, 0)
            if empty_kind == "zero_row"
            else _rows(names=["page.html"], json_values=[None]).set_column(2, "content", pa.array([""]))
        )

        with patch(f"{CHUNKER_MODULE}.get_data_path", return_value=str(tmp_path)):
            memmap_tables, _ = operator.transform(_rows(names=["invoice.pdf"]))
        empty_tables, _ = operator.transform(empty_input)

        assert empty_tables[0].num_rows == 0
        assert CHUNKED in empty_tables[0].column_names
        memmap_type = memmap_tables[0].schema.field(CHUNKED).type
        assert DocpipeConstants.CHUNKS_MEMMAP_FILE in [f.name for f in memmap_type]

        for batch_order in ([memmap_tables[0], empty_tables[0]], [empty_tables[0], memmap_tables[0]]):
            combined = _combine_tables(batch_order, "chunker")
            assert combined is not None
            assert combined.num_rows == 1
            assert combined["name"].to_pylist() == ["invoice.pdf"]
            assert combined.schema.field(CHUNKED).type == memmap_type
            ref = combined[CHUNKED].to_pylist()[0]
            assert load_chunks_from_file(filepath=ref[DocpipeConstants.CHUNKS_MEMMAP_FILE])

    def test_missing_confidence_column_gives_null_page_values(self):
        tables, _ = _operator().transform(_rows(names=["invoice.pdf"]))

        pages = [page for chunk in _chunks(tables[0])[0] for page in chunk[STRUCTURE]["pages"]]
        assert pages
        assert all(page["low_grade"] is None for page in pages)

    def test_poor_page_is_still_chunked_and_the_document_is_not_failed(self):
        confidence = from_serve_response(confidence=load_result("invoice.pdf")["confidence"])
        confidence["pages"][0]["low_grade"] = "poor"
        rows = _rows(names=["invoice.pdf"]).append_column(
            "docling_confidence", pa.array([confidence], type=DOCLING_CONFIDENCE_TYPE)
        )

        tables, metadata = _operator().transform(rows)

        chunks = _chunks(tables[0])[0]
        assert chunks
        assert {chunk[STRUCTURE]["low_grade"] for chunk in chunks} == {"poor"}
        assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 0
        assert metadata[Metrics.External.NODE_STATUS] == ExecutionStatus.COMPLETED.value

    def test_shared_row_loads_with_the_explicit_chunk_type(self):
        row = chunked_row()

        column = pa.array([row["chunked_content"]], type=_operator()._chunked_content_type())

        assert column.type.value_type.field(STRUCTURE).type == CHUNK_STRUCTURE_TYPE

    def test_confidence_column_gives_per_page_grades_and_the_chunk_grade(self):
        confidence = from_serve_response(confidence=load_result("invoice.pdf")["confidence"])
        rows = _rows(names=["invoice.pdf"]).append_column(
            "docling_confidence", pa.array([confidence], type=DOCLING_CONFIDENCE_TYPE)
        )

        tables, _ = _operator().transform(rows)

        for chunk in _chunks(tables[0])[0]:
            assert chunk[STRUCTURE]["pages"][0]["low_grade"] == confidence["pages"][0]["low_grade"]
            assert chunk[STRUCTURE]["low_grade"] == confidence["pages"][0]["low_grade"]


@pytest.mark.unit
class TestStorageAndDownstream:
    def test_memmap_file_holds_the_same_structure_as_inline_output(self, tmp_path):
        names = ["invoice.pdf", "table.pdf"]
        inline, _ = _operator().transform(_rows(names=names))
        operator = _operator(**{DocpipeConstants.MEMMAP_THRESHOLD: 0.000001})

        with patch(f"{CHUNKER_MODULE}.get_data_path", return_value=str(tmp_path)):
            stored, _ = operator.transform(_rows(names=names))

        references = stored[0][CHUNKED].to_pylist()
        assert all(DocpipeConstants.CHUNKS_MEMMAP_FILE in reference for reference in references)
        for reference, inline_chunks in zip(references, _chunks(inline[0]), strict=True):
            file_chunks = load_chunks_from_file(filepath=reference[DocpipeConstants.CHUNKS_MEMMAP_FILE])
            assert [c[STRUCTURE] for c in file_chunks] == [c[STRUCTURE] for c in inline_chunks]
            assert [c["chunk"] for c in file_chunks] == [c["chunk"] for c in inline_chunks]

    @pytest.mark.parametrize("summary", [None, "A short summary."])
    def test_embedding_text_ignores_structure(self, summary):
        tables, _ = _operator().transform(_rows(names=["invoice.pdf"]))
        chunk = dict(_chunks(tables[0])[0][1])
        without_structure = {k: v for k, v in chunk.items() if k != STRUCTURE}
        if summary:
            chunk["summary"] = without_structure["summary"] = summary

        with_text = EmbeddingsOperator._build_chunk_text_for_embedding(chunk=chunk)
        plain_text = EmbeddingsOperator._build_chunk_text_for_embedding(chunk=without_structure)

        assert with_text == plain_text
        assert with_text.endswith(chunk["chunk"])
        assert with_text.startswith("abstract: A short summary.") == bool(summary)

    def test_default_feature_mappings_never_name_structure(self):
        features = ChunkerOperator.get_metadata()[OperatorConstants.Config.FEATURES]

        feature = features[STRUCTURE]
        assert feature[OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB] is False
        assert OperatorConstants.Misc.MANDATORY not in feature[OperatorConstants.Misc.TAGS]
        mapped = {item[OperatorConstants.Misc.FEATURE_NAME] for item in compute_default_feature_mappings(features)}
        assert STRUCTURE not in mapped

    @pytest.mark.parametrize("processor", ["opensearch", "milvus"])
    def test_prepared_vector_store_documents_are_identical_with_and_without_structure(self, processor):
        tables, _ = _operator().transform(_rows(names=["invoice.pdf"]))
        chunk = _chunks(tables[0])[0][1]
        features = {
            **ChunkerOperator.get_metadata()[OperatorConstants.Config.FEATURES],
            "content": {"type": "text", "tags": [OperatorConstants.Misc.MANDATORY]},
        }
        mappings = compute_default_feature_mappings(features)
        builders = {
            "opensearch": lambda: OpenSearchBatchProcessor(
                client=MagicMock(), index_name="idx", available_features=features, feature_mappings=mappings
            ),
            "milvus": lambda: MilvusBatchProcessor(
                client=MagicMock(), collection_name="col", available_features=features, feature_mappings=mappings
            ),
        }
        batch_processor = builders[processor]()
        row = {"id": "d1", "name": "invoice.pdf", "content": chunk["chunk"], **chunk}
        row_without = {k: v for k, v in row.items() if k != STRUCTURE}

        assert batch_processor.prepare_document(row_data=row) == batch_processor.prepare_document(row_data=row_without)


@pytest.mark.unit
class TestEveryRecordedFormat:
    @pytest.mark.parametrize(
        "name",
        [
            "invoice.pdf",
            "table.pdf",
            "contract.pdf",
            "bill.pdf",
            "checklist.docx",
            "sales.pptx",
            "stock.xlsx",
            "page.html",
        ],
    )
    def test_every_format_is_counted_with_structure_and_none_unparsed(self, name):
        tables, metadata = _operator().transform(_rows(names=[name]))

        assert metadata[Metrics.External.STRUCTURE_DOCS] == 1
        assert metadata[Metrics.External.STRUCTURE_UNPARSED_DOCS] == 0
        chunks = _chunks(tables[0])[0]
        assert chunks
        assert all(chunk[STRUCTURE] is not None for chunk in chunks)

    def test_docx_has_nested_list_info(self):
        tables, _ = _operator().transform(_rows(names=["checklist.docx"]))

        depths = {
            e["list_info"]["depth"]
            for chunk in _chunks(tables[0])[0]
            for e in chunk[STRUCTURE]["elements"]
            if e["list_info"]
        }
        assert depths == {1, 2}

    def test_pdf_form_has_both_checkbox_states(self):
        tables, _ = _operator().transform(_rows(names=["invoice.pdf"]))

        states = {e["checked"] for chunk in _chunks(tables[0])[0] for e in chunk[STRUCTURE]["elements"]}
        assert {True, False} <= states

    def test_pptx_table_keeps_its_merged_cell_span(self):
        tables, _ = _operator().transform(_rows(names=["sales.pptx"]))

        cells = [c for chunk in _chunks(tables[0])[0] for t in chunk[STRUCTURE]["tables"] for c in t["cells"]]
        assert any(c["end_col"] - c["start_col"] > 1 for c in cells)

    def test_office_formats_keep_unspecified_grades(self):
        confidence = from_serve_response(confidence=load_result("stock.xlsx")["confidence"])
        rows = _rows(names=["stock.xlsx"]).append_column(
            "docling_confidence", pa.array([confidence], type=DOCLING_CONFIDENCE_TYPE)
        )

        tables, _ = _operator().transform(rows)

        for chunk in _chunks(tables[0])[0]:
            assert chunk[STRUCTURE]["low_grade"] is None


@pytest.mark.unit
class TestStrategiesFromTheChunkerUpgradeChange:
    reason = "needs the hierarchical and page chunk types of add-docling-chunker-upgrades, which is not merged here"

    @pytest.mark.skip(reason=reason)
    def test_hierarchical_chunks_carry_structure(self):
        raise AssertionError

    @pytest.mark.skip(reason=reason)
    def test_page_chunks_carry_structure_and_empty_headings(self):
        raise AssertionError


@pytest.mark.unit
class TestContextualize:
    def test_headings_are_added_to_the_text_and_the_structure_stays_the_same(self):
        rows = _rows(names=["invoice.pdf"])
        plain = _chunks(_operator().transform(rows)[0][0])[0]

        with_headings = _chunks(_operator(contextualize=True).transform(rows)[0][0])[0]

        assert any(chunk[STRUCTURE]["headings"] for chunk in plain)
        for before, after in zip(plain, with_headings, strict=True):
            assert after["chunk"] == "\n".join([*(before[STRUCTURE]["headings"] or []), before["chunk"]])
            assert after[STRUCTURE] == before[STRUCTURE]
            assert after["start_index"] == before["start_index"]

    def test_headings_are_added_for_a_row_without_json(self):
        rows = _rows(names=["page.html"], with_json_column=False)

        chunks = _chunks(_operator(contextualize=True).transform(rows)[0][0])[0]

        assert [chunk["chunk"] for chunk in chunks] == ["Heading\nSome text."]

    @pytest.mark.parametrize(("value", "is_valid"), [(True, True), (False, True), ("yes", False), (1, False)])
    def test_only_a_boolean_is_accepted(self, *, value, is_valid):
        errors: list = []

        _operator(contextualize=value, chunk_size=512).validate(errors, [], [])

        assert (not any("contextualize" in str(error) for error in errors)) is is_valid
