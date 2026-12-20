# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for the Docling confidence mapping and the `docling_confidence` column type."""

import math
from types import SimpleNamespace
from unittest.mock import patch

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


class TestUnusableValuesNeverRaise:
    @pytest.mark.parametrize("value", ["abc", [1], {"a": 1}, math.inf, -math.inf, math.nan, 10**400])
    def test_serve_score_that_is_not_a_finite_number_becomes_null(self, value):
        confidence = from_serve_response(confidence={"mean_grade": "good", "layout_score": value})

        assert confidence["layout_score"] is None
        assert confidence["mean_grade"] == "good"

    @pytest.mark.parametrize("page_key", ["2147483648", "-2147483649"])
    def test_serve_page_key_outside_int32_is_skipped_and_arrow_safe(self, page_key):
        confidence = from_serve_response(
            confidence={"low_grade": "fair", "pages": {page_key: {"low_grade": "poor"}, "1": {"low_grade": "good"}}}
        )

        assert [page["page_no"] for page in confidence["pages"]] == [1]
        pa.array([confidence], type=DOCLING_CONFIDENCE_TYPE)

    def test_library_report_with_out_of_range_page_and_score_is_arrow_safe(self):
        page = SimpleNamespace(parse_score=10**400, ocr_score=0.5, low_grade="good")
        report = SimpleNamespace(pages={1: page, 2147483648: page, -2147483649: page}, mean_score=10**400)

        confidence = from_library_report(report=report)

        assert [(p["page_no"], p["parse_score"], p["ocr_score"]) for p in confidence["pages"]] == [(1, None, 0.5)]
        assert confidence["mean_score"] is None
        pa.array([confidence], type=DOCLING_CONFIDENCE_TYPE)

    def test_serve_confidence_with_garbled_pages_keeps_the_rest(self):
        confidence = from_serve_response(
            confidence={"low_grade": "fair", "pages": {"1": "x", "2": {"low_grade": "good"}}}
        )

        assert [(page["page_no"], page["low_grade"]) for page in confidence["pages"]] == [(1, None), (2, "good")]

    @pytest.mark.parametrize("pages", ["garbled", ["x"], 5])
    def test_serve_pages_that_are_not_a_map_give_an_empty_list(self, pages):
        assert from_serve_response(confidence={"low_grade": "fair", "pages": pages})["pages"] == []

    def test_library_report_with_a_text_score_keeps_the_conversion(self):
        page = SimpleNamespace(parse_score="bad", ocr_score=0.5, low_grade="good")
        report = SimpleNamespace(pages={1: page, "x": page}, mean_score=math.nan)

        confidence = from_library_report(report=report)

        assert [(p["page_no"], p["parse_score"], p["ocr_score"]) for p in confidence["pages"]] == [(1, None, 0.5)]
        assert confidence["mean_score"] is None

    def test_page_key_warnings_carry_log_extra(self):
        extra = {"job_id": "job-1", "job_run_id": "run-1"}
        report = SimpleNamespace(pages={"bad": SimpleNamespace(low_grade="good")}, mean_score=0.5)

        with patch("docpipe.core.operators.docling_confidence.logger") as mock_logger:
            from_library_report(report=report, log_extra=extra)
            from_serve_response(confidence={"pages": {"bad": {"low_grade": "good"}}}, log_extra=extra)

        assert mock_logger.warning.call_count == 2
        assert all(call.kwargs.get("extra") == extra for call in mock_logger.warning.call_args_list)
