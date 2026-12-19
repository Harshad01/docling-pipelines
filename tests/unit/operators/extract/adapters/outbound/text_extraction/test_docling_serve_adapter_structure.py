# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Requested Docling JSON, confidence and heading hierarchy in the docling-serve adapter."""

import json
from unittest.mock import MagicMock, patch

import pytest
import requests
from docling_core.types.doc import DoclingDocument

from docpipe.core.constants import OperatorConstants
from docpipe.core.operators.extract.adapters.outbound.factories.text_extraction_adapter_factory import (
    TextExtractionAdapterFactory,
)
from docpipe.core.operators.extract.adapters.outbound.text_extraction.docling_serve_adapter import DoclingServeAdapter
from docpipe.core.operators.extract.domain.models import TextExtractionMode
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from tests.fixtures.docling_structure import content_json, load_result

ADAPTER_MODULE = "docpipe.core.operators.extract.adapters.outbound.text_extraction.docling_serve_adapter"
CLIENT = f"{ADAPTER_MODULE}.DoclingServeClient"
REQUESTS_GET = f"{ADAPTER_MODULE}.requests.get"

JSON_COLUMN = OperatorConstants.Columns.CONTENT_JSON
CONFIDENCE_COLUMN = OperatorConstants.Columns.DOCLING_CONFIDENCE
SUCCESS = OperatorConstants.Extraction.SUCCESS
ERROR = OperatorConstants.Extraction.ERROR


def _adapter(*, formats: list[str], **serve_config) -> DoclingServeAdapter:
    return DoclingServeAdapter(
        config={"additional_formats": formats, "docling_serve_config": {"base_url": "http://serve", **serve_config}}
    )


def _v2_response(*, with_json_artifact: bool = True, json_uri: str = "http://s3/doc.json") -> dict:
    artifacts = [{"artifact_type": "markdown", "uri": "http://s3/doc.md"}]
    if with_json_artifact:
        artifacts.append({"artifact_type": "json", "uri": json_uri})
    return {"documents": [{"artifacts": artifacts, "confidence": {"low_grade": "good", "pages": {"1": {}}}}]}


def _serve_bodies(bodies: dict[str, str]):
    """requests.get side effect: a body per URL, an HTTP error for every other URL."""

    def fetch(url, *, timeout, verify):
        if url not in bodies:
            raise requests.RequestException(f"HTTP 500 for {url}")
        response = MagicMock()
        response.text = bodies[url]
        return response

    return fetch


@pytest.mark.unit
class TestRequestedJsonV1:
    @patch(CLIENT)
    def test_recorded_response_gives_content_json_and_page_confidence(self, client_class):
        client_class.return_value.process_document.return_value = load_result("invoice.pdf")

        result = _adapter(formats=["json"]).extract_single_document(file_path="invoice.pdf", binary_content=b"pdf")

        assert result[SUCCESS] is True
        assert DoclingDocument.model_validate_json(result[JSON_COLUMN]).name == "invoice"
        assert result[CONFIDENCE_COLUMN]["pages"][0]["page_no"] == 1
        assert result[CONFIDENCE_COLUMN]["low_grade"] == "good"

    @patch(CLIENT)
    def test_json_not_requested_adds_no_json_and_leaves_the_request_unchanged(self, client_class):
        client_class.return_value.process_document.return_value = load_result("invoice.pdf")
        adapter = _adapter(formats=[])

        result = adapter.extract_single_document(file_path="invoice.pdf", binary_content=b"pdf")

        assert result[SUCCESS] is True
        assert JSON_COLUMN not in result
        assert adapter.processing_options == {"pdf_backend": "dlparse_v2", "do_ocr": True}

    @patch(CLIENT)
    def test_response_without_json_content_fails_the_document(self, client_class):
        response = load_result("invoice.pdf")
        del response["document"]["json_content"]
        client_class.return_value.process_document.return_value = response

        result = _adapter(formats=["json"]).extract_single_document(file_path="invoice.pdf", binary_content=b"pdf")

        assert result[SUCCESS] is False
        assert "returned no JSON" in result[ERROR]
        assert JSON_COLUMN not in result

    @patch(CLIENT)
    def test_json_with_an_incompatible_schema_fails_with_the_validation_error(self, client_class):
        response = load_result("invoice.pdf")
        response["document"]["json_content"]["version"] = "9.0.0"
        client_class.return_value.process_document.return_value = response

        result = _adapter(formats=["json"]).extract_single_document(file_path="invoice.pdf", binary_content=b"pdf")

        assert result[SUCCESS] is False
        assert "not a valid DoclingDocument" in result[ERROR]
        assert "Doc version 9.0.0 incompatible" in result[ERROR]

    @patch(CLIENT)
    def test_response_without_confidence_gives_null_confidence(self, client_class):
        response = load_result("invoice.pdf")
        del response["confidence"]
        client_class.return_value.process_document.return_value = response

        result = _adapter(formats=[]).extract_single_document(file_path="invoice.pdf", binary_content=b"pdf")

        assert result[SUCCESS] is True
        assert result[CONFIDENCE_COLUMN] is None

    @patch(CLIENT)
    def test_older_server_without_page_confidence_gives_an_empty_pages_list(self, client_class):
        response = load_result("invoice.pdf")
        del response["confidence"]["pages"]
        client_class.return_value.process_document.return_value = response

        result = _adapter(formats=[]).extract_single_document(file_path="invoice.pdf", binary_content=b"pdf")

        assert result[CONFIDENCE_COLUMN]["pages"] == []
        assert result[CONFIDENCE_COLUMN]["low_grade"] == "good"

    def test_text_file_with_json_requested_still_succeeds_without_confidence(self):
        result = _adapter(formats=["json"]).extract_single_document(file_path="notes.txt", binary_content=b"hello")

        assert result[SUCCESS] is True
        assert JSON_COLUMN in result
        assert CONFIDENCE_COLUMN not in result


@pytest.mark.unit
class TestRequestedJsonV2:
    @patch(CLIENT)
    @patch(REQUESTS_GET)
    def test_valid_json_artifact_fills_content_json_and_confidence(self, get, client_class):
        client_class.return_value.process_document.return_value = _v2_response()
        get.side_effect = _serve_bodies({"http://s3/doc.md": "# md", "http://s3/doc.json": content_json("invoice.pdf")})

        result = _adapter(formats=["json"]).extract_single_document(file_path="doc.pdf", binary_content=b"pdf")

        assert result[SUCCESS] is True
        assert DoclingDocument.model_validate_json(result[JSON_COLUMN]).name == "invoice"
        assert result[CONFIDENCE_COLUMN]["pages"][0]["page_no"] == 1

    @patch(CLIENT)
    @patch(REQUESTS_GET)
    def test_unfetchable_json_artifact_fails_the_document_and_names_the_artifact(self, get, client_class):
        client_class.return_value.process_document.return_value = _v2_response()
        get.side_effect = _serve_bodies({"http://s3/doc.md": "# md"})

        result = _adapter(formats=["json"]).extract_single_document(file_path="doc.pdf", binary_content=b"pdf")

        assert result[SUCCESS] is False
        assert "'json' artifact could not be fetched" in result[ERROR]

    @patch(CLIENT)
    @patch(REQUESTS_GET)
    def test_response_without_a_json_artifact_fails_the_document(self, get, client_class):
        client_class.return_value.process_document.return_value = _v2_response(with_json_artifact=False)
        get.side_effect = _serve_bodies({"http://s3/doc.md": "# md"})

        result = _adapter(formats=["json"]).extract_single_document(file_path="doc.pdf", binary_content=b"pdf")

        assert result[SUCCESS] is False
        assert "returned no JSON" in result[ERROR]

    @patch(CLIENT)
    @patch(REQUESTS_GET)
    def test_json_artifact_without_uri_fails_the_document(self, get, client_class):
        client_class.return_value.process_document.return_value = _v2_response(json_uri="")
        get.side_effect = _serve_bodies({"http://s3/doc.md": "# md"})

        result = _adapter(formats=["json"]).extract_single_document(file_path="doc.pdf", binary_content=b"pdf")

        assert result[SUCCESS] is False
        assert "returned no JSON" in result[ERROR]

    @patch(CLIENT)
    @patch(REQUESTS_GET)
    @pytest.mark.parametrize("body", ["", "{not json"])
    def test_empty_or_malformed_json_artifact_fails_and_is_not_kept(self, get, client_class, body):
        client_class.return_value.process_document.return_value = _v2_response()
        get.side_effect = _serve_bodies({"http://s3/doc.md": "# md", "http://s3/doc.json": body})

        result = _adapter(formats=["json"]).extract_single_document(file_path="doc.pdf", binary_content=b"pdf")

        assert result[SUCCESS] is False
        assert "malformed" in result[ERROR]
        assert JSON_COLUMN not in result

    @patch(CLIENT)
    @patch(REQUESTS_GET)
    def test_valid_json_that_is_not_a_docling_document_fails_with_the_validation_error(self, get, client_class):
        client_class.return_value.process_document.return_value = _v2_response()
        get.side_effect = _serve_bodies({"http://s3/doc.md": "# md", "http://s3/doc.json": json.dumps({"a": 1})})

        result = _adapter(formats=["json"]).extract_single_document(file_path="doc.pdf", binary_content=b"pdf")

        assert result[SUCCESS] is False
        assert "name: Field required" in result[ERROR]

    @patch(CLIENT)
    @patch(REQUESTS_GET)
    def test_other_secondary_artifacts_keep_being_skipped_when_unfetchable(self, get, client_class):
        response = _v2_response(with_json_artifact=False)
        response["documents"][0]["artifacts"].append({"artifact_type": "html", "uri": "http://s3/doc.html"})
        client_class.return_value.process_document.return_value = response
        get.side_effect = _serve_bodies({"http://s3/doc.md": "# md"})

        result = _adapter(formats=["html"]).extract_single_document(file_path="doc.pdf", binary_content=b"pdf")

        assert result[SUCCESS] is True
        assert OperatorConstants.Columns.CONTENT_HTML not in result


@pytest.mark.unit
class TestHeadingHierarchyRequest:
    def test_default_request_options_are_exactly_as_before(self):
        adapter = _adapter(formats=[])

        assert adapter.processing_options == {"pdf_backend": "dlparse_v2", "do_ocr": True}

    def test_false_is_the_same_as_omitted(self):
        assert (
            _adapter(formats=[], heading_hierarchy=False).processing_options == _adapter(formats=[]).processing_options
        )

    def test_enabled_sends_do_pdf_heading_hierarchy(self):
        adapter = _adapter(formats=[], heading_hierarchy=True)

        assert adapter.processing_options["do_pdf_heading_hierarchy"] is True
        assert "heading_hierarchy" not in adapter.processing_options

    def test_saved_panel_setting_maps_to_the_server_field_in_the_outgoing_request(self):
        saved = {
            "provider": "docling_serve",
            "provider_config": {"base_url": "http://serve", "heading_hierarchy": True},
        }
        adapter = TextExtractionAdapterFactory.create_adapter(
            mode=TextExtractionMode.DOCLING_SERVE, text_extraction_config=saved, global_config={}
        )

        client = MagicMock()
        client.process_document.return_value = load_result("contract.pdf")
        with patch(CLIENT, return_value=client):
            adapter.extract_single_document(file_path="contract.pdf", binary_content=b"pdf")

        sent_options = client.process_document.call_args.kwargs["options"]
        assert sent_options["do_pdf_heading_hierarchy"] is True
        assert "heading_hierarchy" not in sent_options

    def test_factory_omits_the_option_when_the_setting_is_absent(self):
        saved = {"provider": "docling_serve", "provider_config": {"base_url": "http://serve"}}
        adapter = TextExtractionAdapterFactory.create_adapter(
            mode=TextExtractionMode.DOCLING_SERVE, text_extraction_config=saved, global_config={}
        )

        assert "do_pdf_heading_hierarchy" not in adapter.processing_options

    @patch(CLIENT)
    def test_server_rejecting_the_option_fails_the_document_without_a_retry(self, client_class):
        client_class.return_value.process_document.side_effect = DocpipeException(
            message="Unknown option do_pdf_heading_hierarchy", status_code=422
        )

        result = _adapter(formats=[], heading_hierarchy=True).extract_single_document(
            file_path="doc.pdf", binary_content=b"pdf"
        )

        assert result[SUCCESS] is False
        assert "do_pdf_heading_hierarchy" in result[ERROR]
        assert client_class.return_value.process_document.call_count == 1


@pytest.mark.unit
class TestUnusableOptionalAndSensitiveData:
    @patch(CLIENT)
    def test_unusable_confidence_values_do_not_fail_a_valid_conversion(self, client_class):
        response = load_result("invoice.pdf")
        response["confidence"]["layout_score"] = "not a number"
        response["confidence"]["parse_score"] = float("inf")
        response["confidence"]["pages"] = {"1": "garbled", "2": {"low_grade": "good", "ocr_score": [1]}}
        client_class.return_value.process_document.return_value = response

        result = _adapter(formats=["json"]).extract_single_document(file_path="invoice.pdf", binary_content=b"pdf")

        assert result[SUCCESS] is True
        confidence = result[CONFIDENCE_COLUMN]
        assert confidence["layout_score"] is None
        assert confidence["parse_score"] is None
        assert [(page["page_no"], page["ocr_score"]) for page in confidence["pages"]] == [(1, None), (2, None)]

    @patch(CLIENT)
    @patch(REQUESTS_GET)
    def test_fetch_failure_names_the_kind_but_not_the_presigned_url(self, get, client_class):
        signed = "http://s3/doc.json?X-Amz-Signature=abc123"  # pragma: allowlist secret
        client_class.return_value.process_document.return_value = _v2_response(json_uri=signed)
        get.side_effect = _serve_bodies({"http://s3/doc.md": "# md"})

        with patch(f"{ADAPTER_MODULE}.logger") as logger:
            result = _adapter(formats=["json"]).extract_single_document(file_path="doc.pdf", binary_content=b"pdf")

        logged = " ".join(str(call) for call in logger.warning.call_args_list)
        for text in (result[ERROR], logged):
            assert "X-Amz-Signature" not in text
            assert "s3/doc.json" not in text
        assert "could not be fetched: RequestException" in result[ERROR]

    @patch(CLIENT)
    @patch(REQUESTS_GET)
    def test_new_warnings_carry_the_job_log_context(self, get, client_class):
        client_class.return_value.process_document.return_value = _v2_response(json_uri="")
        get.side_effect = _serve_bodies({"http://s3/doc.md": "# md"})
        adapter = DoclingServeAdapter(
            config={
                "additional_formats": ["json"],
                "docling_serve_config": {"base_url": "http://serve"},
                "common_log_arguments": {"job_id": "job-1"},
            }
        )

        with patch(f"{ADAPTER_MODULE}.logger") as logger:
            adapter.extract_single_document(file_path="doc.pdf", binary_content=b"pdf")

        assert logger.warning.call_count >= 2
        assert all(call.kwargs.get("extra") == {"job_id": "job-1"} for call in logger.warning.call_args_list)

    @patch(CLIENT)
    @pytest.mark.parametrize("name", ["doc.pdf", "notes.txt"], ids=["document", "text_file"])
    def test_confidence_and_text_json_logs_carry_common_log_arguments(self, client_class, name):
        extra = {"job_id": "job-1", "job_run_id": "run-1"}
        adapter = DoclingServeAdapter(
            config={
                "additional_formats": ["json"],
                "docling_serve_config": {"base_url": "http://serve"},
                "common_log_arguments": extra,
            }
        )
        if name.endswith(".txt"):
            with patch(f"{ADAPTER_MODULE}.OperatorUtils.extract_text_file", return_value={SUCCESS: True}) as extract:
                adapter.extract_single_document(file_path=name, binary_content=b"hello")
            assert extract.call_args.kwargs.get("log_extra") == extra
            return

        response = load_result("invoice.pdf")
        response["confidence"]["pages"]["bad"] = {"low_grade": "poor"}
        client_class.return_value.process_document.return_value = response
        with patch("docpipe.core.operators.docling_confidence.logger") as conf_logger:
            adapter.extract_single_document(file_path=name, binary_content=b"%PDF")

        assert conf_logger.warning.call_count == 1
        assert conf_logger.warning.call_args.kwargs.get("extra") == extra

    @pytest.mark.parametrize("ref", ["#/texts/9999", "#/bogus/0", "#", "#/pages/0"])
    @patch(CLIENT)
    def test_malformed_document_ref_is_flagged_as_a_retryable_artifact_failure(self, client_class, ref):
        response = load_result("invoice.pdf")
        response["document"]["json_content"]["body"]["children"][0]["$ref"] = ref
        client_class.return_value.process_document.return_value = response

        result = _adapter(formats=["json"]).extract_single_document(file_path="invoice.pdf", binary_content=b"pdf")

        assert result[SUCCESS] is False
        assert "not a valid DoclingDocument" in result[ERROR]
        assert result[OperatorConstants.Extraction.RETRYABLE_ARTIFACT_FAILURE] is True

    @pytest.mark.parametrize("response_json", [None, "{not json", {"name": "x", "version": "9.0.0"}])
    @patch(CLIENT)
    def test_unusable_json_is_flagged_as_a_retryable_artifact_failure(self, client_class, response_json):
        response = load_result("invoice.pdf")
        response["document"]["json_content"] = response_json
        client_class.return_value.process_document.return_value = response

        result = _adapter(formats=["json"]).extract_single_document(file_path="invoice.pdf", binary_content=b"pdf")

        assert result[SUCCESS] is False
        assert result[OperatorConstants.Extraction.RETRYABLE_ARTIFACT_FAILURE] is True
