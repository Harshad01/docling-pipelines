# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for the Docling confidence mapping and the `docling_confidence` column type."""

import math

import pyarrow as pa
import pytest
from docling.datamodel.base_models import ConfidenceReport, PageConfidenceScores

from docpipe.core.constants.constants import Metrics
from docpipe.core.operators.docling_confidence import (
    DOCLING_CONFIDENCE_TYPE,
    from_library_report,
    from_serve_response,
    record_low_quality_document,
)
from tests.fixtures.docling_structure import load_result


def _page_scores(*, layout: float, ocr: float = math.nan) -> PageConfidenceScores:
    return PageConfidenceScores(parse_score=0.9, layout_score=layout, table_score=math.nan, ocr_score=ocr)


class TestFromServeResponse:
    def test_maps_document_and_page_values_from_the_recorded_response(self):
        confidence = from_serve_response(confidence=load_result("invoice.pdf")["confidence"])

        assert confidence["low_grade"] == "good"
        assert confidence["mean_grade"] == "excellent"
        assert [page["page_no"] for page in confidence["pages"]] == [1]
        assert confidence["pages"][0]["low_grade"] == "good"
        pa.array([confidence], type=DOCLING_CONFIDENCE_TYPE)

    def test_page_keys_sent_as_strings_become_integers(self):
        response = {"low_grade": "fair", "pages": {"10": {"low_grade": "poor"}, "2": {"low_grade": "good"}}}

        confidence = from_serve_response(confidence=response)

        assert [(page["page_no"], page["low_grade"]) for page in confidence["pages"]] == [(2, "good"), (10, "poor")]

    @pytest.mark.parametrize("pages", [None, {}])
    def test_server_without_per_page_confidence_gives_an_empty_pages_list(self, pages):
        confidence = from_serve_response(confidence={"mean_grade": "good", "low_grade": "fair", "pages": pages})

        assert confidence["low_grade"] == "fair"
        assert confidence["pages"] == []

    def test_a_key_that_is_not_a_page_number_is_skipped(self):
        confidence = from_serve_response(
            confidence={"pages": {"one": {"low_grade": "poor"}, "1": {"low_grade": "good"}}}
        )

        assert [page["page_no"] for page in confidence["pages"]] == [1]

    def test_missing_and_nan_scores_stay_null_and_never_zero(self):
        confidence = from_serve_response(
            confidence={"parse_score": 0.5, "table_score": math.nan, "ocr_score": None, "mean_grade": "fair"}
        )

        assert confidence["parse_score"] == 0.5
        assert confidence["table_score"] is None
        assert confidence["ocr_score"] is None
        assert confidence["layout_score"] is None

    def test_unspecified_grade_of_an_office_document_is_kept(self):
        confidence = from_serve_response(confidence=load_result("sales.pptx")["confidence"])

        assert confidence["mean_grade"] == "unspecified"
        assert confidence["low_grade"] == "unspecified"
        assert confidence["mean_score"] is None
        assert confidence["pages"] == []

    @pytest.mark.parametrize("confidence", [None, {}])
    def test_no_report_gives_none(self, confidence):
        assert from_serve_response(confidence=confidence) is None


class TestFromLibraryReport:
    def test_maps_document_and_every_page(self):
        report = ConfidenceReport(
            pages={1: _page_scores(layout=0.95), 2: _page_scores(layout=0.4), 3: _page_scores(layout=0.85)}
        )

        confidence = from_library_report(report=report)

        assert [page["page_no"] for page in confidence["pages"]] == [1, 2, 3]
        assert confidence["pages"][1]["layout_score"] == 0.4
        assert confidence["pages"][1]["low_grade"] == "poor"
        assert confidence["pages"][0]["table_score"] is None
        assert confidence["low_grade"] in {"poor", "fair"}
        pa.array([confidence], type=DOCLING_CONFIDENCE_TYPE)

    def test_no_report_gives_none(self):
        assert from_library_report(report=None) is None


class TestRecordLowQualityDocument:
    @staticmethod
    def _metadata() -> dict:
        return {Metrics.External.FAILED_DOCS_COUNT: 0}

    def test_poor_document_is_counted_and_listed(self):
        metadata = self._metadata()

        record_low_quality_document(metadata=metadata, doc_id="d1", doc_name="a.pdf", confidence={"low_grade": "poor"})
        record_low_quality_document(metadata=metadata, doc_id="d2", doc_name="b.pdf", confidence={"low_grade": "poor"})

        assert metadata[Metrics.External.LOW_QUALITY_DOCS] == 2
        assert metadata[Metrics.External.LOW_QUALITY_DOCUMENTS][0] == {
            "doc_id": "d1",
            "doc_name": "a.pdf",
            "low_grade": "poor",
        }

    @pytest.mark.parametrize(
        "confidence", [{"low_grade": "fair"}, {"low_grade": "unspecified"}, {"low_grade": None}, None]
    )
    def test_other_grades_and_missing_confidence_are_not_counted(self, confidence):
        metadata = self._metadata()

        record_low_quality_document(metadata=metadata, doc_id="d1", doc_name="a.pdf", confidence=confidence)

        assert Metrics.External.LOW_QUALITY_DOCS not in metadata
        assert Metrics.External.LOW_QUALITY_DOCUMENTS not in metadata
