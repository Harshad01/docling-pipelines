# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Requested Docling JSON, confidence and heading hierarchy on the docling_library provider."""

import math
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from docling.datamodel.base_models import ConfidenceReport, InputFormat, PageConfidenceScores
from docling_core.types.doc import DoclingDocument

from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.extract.adapters.outbound.factories.text_extraction_adapter_factory import (
    TextExtractionAdapterFactory,
)
from docpipe.core.operators.extract.adapters.outbound.text_extraction.docling_adapter import DoclingAdapter
from docpipe.core.operators.extract.domain.models import TextExtractionMode
from docpipe.core.operators.operator_utils import OperatorUtils
from tests.fixtures.docling_structure import load_document

SUCCESS = OperatorConstants.Extraction.SUCCESS
ERROR = OperatorConstants.Extraction.ERROR
JSON_COLUMN = OperatorConstants.Columns.CONTENT_JSON
CONFIDENCE = OperatorConstants.Columns.DOCLING_CONFIDENCE


def _converter(*, document: DoclingDocument, confidence: ConfidenceReport | None = None) -> MagicMock:
    converter = MagicMock()
    converter.convert.return_value = SimpleNamespace(document=document, confidence=confidence)
    return converter


def _three_page_report() -> ConfidenceReport:
    page = PageConfidenceScores(parse_score=0.9, layout_score=0.8, table_score=math.nan, ocr_score=math.nan)
    return ConfidenceReport(pages={1: page, 2: page, 3: page})


def _extract(*, converter: MagicMock, formats: list[str], doc_format: str = "markdown", name: str = "doc.pdf") -> dict:
    return OperatorUtils.extract_content(
        file_path=name,
        binary_content=b"%PDF",
        additional_formats=formats,
        converter=converter,
        doc_format=doc_format,
    )


@pytest.mark.unit
class TestRequestedJson:
    def test_json_is_a_valid_docling_document_with_the_same_page_count_while_the_column_is_doclang(self):
        document = load_document("invoice.pdf")

        result = _extract(converter=_converter(document=document), formats=["json"], doc_format="doclang")

        assert result[SUCCESS] is True
        assert result[OperatorConstants.Columns.DOC_COLUMN_DEFAULT].lstrip().startswith("<")
        exported = DoclingDocument.model_validate_json(result[JSON_COLUMN])
        assert len(exported.pages) == len(document.pages)

    def test_json_not_requested_adds_no_column(self):
        result = _extract(converter=_converter(document=load_document("invoice.pdf")), formats=["html"])

        assert result[SUCCESS] is True
        assert JSON_COLUMN not in result

    def test_failed_json_export_fails_the_document_instead_of_giving_null(self):
        document = load_document("invoice.pdf")

        with patch.object(DoclingDocument, "export_to_dict", side_effect=RuntimeError("cannot serialize")):
            result = _extract(converter=_converter(document=document), formats=["json"])

        assert result[SUCCESS] is False
        assert "JSON format" in result[ERROR]
        assert "cannot serialize" in result[ERROR]
        assert JSON_COLUMN not in result

    def test_a_failed_export_of_another_format_keeps_todays_behaviour(self):
        document = load_document("invoice.pdf")

        with patch.object(DoclingDocument, "export_to_html", side_effect=RuntimeError("no html")):
            result = _extract(converter=_converter(document=document), formats=["html", "json"])

        assert result[SUCCESS] is True
        assert result[OperatorConstants.Columns.CONTENT_HTML] is None
        assert JSON_COLUMN in result

    def test_text_file_with_json_requested_still_succeeds(self):
        result = _extract(converter=MagicMock(), formats=["json"], name="notes.txt")

        assert result[SUCCESS] is True
        assert DoclingDocument.model_validate_json(result[JSON_COLUMN])


@pytest.mark.unit
class TestLibraryConfidence:
    def test_three_page_report_gives_three_page_entries(self):
        result = _extract(
            converter=_converter(document=load_document("invoice.pdf"), confidence=_three_page_report()), formats=[]
        )

        confidence = result[CONFIDENCE]
        assert [page["page_no"] for page in confidence["pages"]] == [1, 2, 3]
        assert confidence["pages"][0]["parse_score"] == pytest.approx(0.9)
        assert confidence["pages"][0]["table_score"] is None

    def test_text_file_has_no_confidence(self):
        result = _extract(converter=MagicMock(), formats=[], name="notes.txt")

        assert result.get(CONFIDENCE) is None


def _pdf_options(*, config: dict) -> Any:
    """The PDF pipeline options the adapter hands to the converter, or None when it hands none."""
    adapter = DoclingAdapter(config={"max_workers": 1, "use_processes": False, **config})
    with patch.object(OperatorUtils, "extract_content", return_value={SUCCESS: True, "metadata": {}}) as extract:
        adapter.extract_single_document(file_path="doc.pdf", binary_content=b"%PDF")
    converter_config = extract.call_args.kwargs["converter_config"]
    if not converter_config:
        return None
    return converter_config[OperatorConstants.Config.FORMAT_OPTIONS][InputFormat.PDF].pipeline_options


@pytest.mark.unit
class TestHeadingHierarchyOption:
    def test_default_hands_the_converter_no_options(self):
        assert _pdf_options(config={}) is None

    def test_false_is_the_same_as_omitted(self):
        assert _pdf_options(config={OperatorConstants.Config.HEADING_HIERARCHY: False}) is None

    def test_enabled_turns_on_the_standard_pipeline_option_and_keeps_the_other_defaults(self):
        options = _pdf_options(config={OperatorConstants.Config.HEADING_HIERARCHY: True})

        assert options.heading_hierarchy_options.enabled is True
        assert options.do_ocr is True
        assert options.ocr_options.kind == "auto"

    def test_enabled_together_with_custom_ocr(self):
        options = _pdf_options(
            config={
                OperatorConstants.Config.HEADING_HIERARCHY: True,
                OperatorConstants.Config.OCR_BLOCK: {"enabled": False},
            }
        )

        assert options.heading_hierarchy_options.enabled is True
        assert options.do_ocr is False

    def test_gpu_pipeline_options_follow_the_setting(self):
        adapter = DoclingAdapter(
            config={
                OperatorConstants.Extraction.DEVICE: "cuda",
                OperatorConstants.Config.HEADING_HIERARCHY: True,
            }
        )

        options = adapter._gpu_converter_config[OperatorConstants.Config.FORMAT_OPTIONS][
            InputFormat.PDF
        ].pipeline_options
        assert options.heading_hierarchy_options.enabled is True

    def test_saved_panel_setting_reaches_the_adapter_for_the_library_provider(self):
        saved = {"provider": "docling_library", "provider_config": {"heading_hierarchy": True}}

        adapter = TextExtractionAdapterFactory.create_adapter(
            mode=TextExtractionMode.DOCLING_LIBRARY, text_extraction_config=saved, global_config={}
        )

        assert adapter.heading_hierarchy is True


@pytest.mark.unit
class TestRequestedJsonMustBeAValidDocument:
    @pytest.mark.parametrize("exported", [{}, {"name": "x", "version": "9.0.0"}], ids=["empty", "incompatible"])
    def test_library_export_that_is_not_a_docling_document_fails_the_document(self, exported):
        with patch.object(DoclingDocument, "export_to_dict", return_value=exported):
            result = _extract(converter=_converter(document=load_document("invoice.pdf")), formats=["json"])

        assert result[SUCCESS] is False
        assert "not a valid DoclingDocument" in result[ERROR]
        assert result[OperatorConstants.Extraction.RETRYABLE_ARTIFACT_FAILURE] is True
        assert JSON_COLUMN not in result

    def test_library_export_error_is_flagged_retryable(self):
        with patch.object(DoclingDocument, "export_to_dict", side_effect=RuntimeError("cannot serialize")):
            result = _extract(converter=_converter(document=load_document("invoice.pdf")), formats=["json"])

        assert result[OperatorConstants.Extraction.RETRYABLE_ARTIFACT_FAILURE] is True

    @pytest.mark.parametrize("exported", [{}, RuntimeError("cannot serialize")], ids=["empty", "error"])
    def test_plain_text_file_with_unusable_json_fails_the_document(self, exported):
        patched = (
            patch.object(DoclingDocument, "export_to_dict", side_effect=exported)
            if isinstance(exported, Exception)
            else patch.object(DoclingDocument, "export_to_dict", return_value=exported)
        )
        with patched:
            result = _extract(converter=MagicMock(), formats=["json"], name="notes.txt")

        assert result[SUCCESS] is False
        assert result[OperatorConstants.Extraction.RETRYABLE_ARTIFACT_FAILURE] is True

    @pytest.mark.parametrize("name", ["doc.pdf", "notes.txt"], ids=["document", "text_file"])
    def test_requested_json_error_log_carries_log_extra(self, name):
        extra = {"job_id": "job-1", "job_run_id": "run-1"}
        with (
            patch.object(DoclingDocument, "export_to_dict", return_value={}),
            patch("docpipe.core.operators.operator_utils.logger") as mock_logger,
        ):
            result = OperatorUtils.extract_content(
                file_path=name,
                binary_content=b"%PDF" if name.endswith(".pdf") else b"hello",
                additional_formats=["json"],
                converter=_converter(document=load_document("invoice.pdf")),
                log_extra=extra,
            )

        assert result[SUCCESS] is False
        assert mock_logger.error.call_count == 1
        assert mock_logger.error.call_args.kwargs.get("extra") == extra

    def test_adapter_passes_common_log_arguments_to_extract_content(self):
        extra = {"job_id": "job-1", "job_run_id": "run-1"}
        adapter = DoclingAdapter(config={"max_workers": 1, "use_processes": False, "common_log_arguments": extra})
        with patch.object(OperatorUtils, "extract_content", return_value={SUCCESS: True, "metadata": {}}) as extract:
            adapter.extract_single_document(file_path="doc.pdf", binary_content=b"%PDF")

        assert extract.call_args.kwargs.get("log_extra") == extra
