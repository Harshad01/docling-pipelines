# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""A document that failed only because its requested Docling JSON was unusable is retried on the next run.

Each case feeds the operator's real failure metadata to `IncrementalUpdateService`, the way the orchestrator does.
"""

import copy
import json
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any, ClassVar
from unittest.mock import MagicMock, patch

import pyarrow as pa
import pytest
import requests
from docling_core.types.doc import DoclingDocument

from docpipe.core.constants.constants import Metrics
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.incremental_metadata.adapters.stores.filesystem import FilesystemIncrementalMetadataStore
from docpipe.core.incremental_metadata.application.services import IncrementalUpdateService
from docpipe.core.operators.extract.extract_operator import ExtractOperator
from docpipe.core.operators.operator_utils import OperatorUtils
from docpipe.integrations.litellm.client import LiteLLMLLMClient
from tests.fixtures.docling_structure import content_json, load_document, load_result

SERVE = "docpipe.core.operators.extract.adapters.outbound.text_extraction.docling_serve_adapter"
JOB = "job"
MODES = pytest.param(False, id="text_only"), pytest.param(True, id="streaming_text_and_entities")


def _input_table() -> pa.Table:
    names = ["invoice.pdf", "contract.pdf"]
    return pa.table(
        {
            "id": [f"id_{name}" for name in names],
            "name": names,
            "path": [f"/tmp/{name}" for name in names],
            "binary_content": [name.encode() for name in names],
            OperatorConstants.Metadata.MODIFIED_TIME: pa.array([100, 200], type=pa.int64()),
        }
    )


def _config(*, provider: str, with_entities: bool) -> dict:
    provider_config: dict[str, Any] = {"additional_formats": ["json"]}
    if provider == "docling_serve":
        provider_config["base_url"] = "http://serve"
    config: dict = {"text_extraction": {"provider": provider, "provider_config": provider_config}, "max_workers": 1}
    if with_entities:
        config["entity_extraction"] = {
            "provider": "litellm",
            "provider_config": {
                "model_id": "openai/m",
                "api_base": "http://localhost:11434/v1",
                "api_key": "t",
            },  # pragma: allowlist secret
            "custom_schema": {"title": "string"},
        }
    return config


@contextmanager
def _serve_operator(
    *, responses: dict[str, dict], with_entities: bool, bodies: dict[str, str] | None = None
) -> Iterator:
    client = MagicMock()
    client.process_document.side_effect = lambda *, filename, **kw: responses[filename]
    bodies = bodies or {}

    def fetch(url, *, timeout, verify):
        if url not in bodies:
            raise requests.HTTPError(
                f"403 Client Error for url: {url}?X-Amz-Signature=secret"
            )  # pragma: allowlist secret
        return SimpleNamespace(text=bodies[url], raise_for_status=lambda: None)

    with (
        patch(f"{SERVE}.DoclingServeClient", return_value=client),
        patch(f"{SERVE}.requests.get", side_effect=fetch),
        patch.object(LiteLLMLLMClient, "__init__", return_value=None),
    ):
        operator = ExtractOperator(config=_config(provider="docling_serve", with_entities=with_entities))
        if with_entities:
            operator.entity_adapter.extract_entities_single = MagicMock(
                return_value={"success": True, "entities": {"title": "t"}, "error": None}
            )
        yield operator


@contextmanager
def _library_operator(*, converters: dict[str, object], with_entities: bool) -> Iterator:
    """Real library extraction code; only the Docling converter is replaced, per document name."""
    real_extract_content = OperatorUtils.extract_content

    def extract_content(**kwargs):
        name = kwargs["file_path"].rsplit("/", 1)[-1]
        return real_extract_content(**{**kwargs, "converter": converters[name]})

    with (
        patch.object(OperatorUtils, "extract_content", side_effect=extract_content),
        patch.object(LiteLLMLLMClient, "__init__", return_value=None),
    ):
        operator = ExtractOperator(config=_config(provider="docling_library", with_entities=with_entities))
        if with_entities:
            operator.entity_adapter.extract_entities_single = MagicMock(
                return_value={"success": True, "entities": {"title": "t"}, "error": None}
            )
        yield operator


class _ExportedDocument(DoclingDocument):
    """A document whose JSON export is replaced, to model a failing or broken export."""

    exported: ClassVar[object] = None
    export_error: ClassVar[Exception | None] = None

    def export_to_dict(self, *args, **kwargs):
        if self.export_error is not None:
            raise self.export_error
        return super().export_to_dict(*args, **kwargs) if self.exported is None else self.exported


def _converter(*, exported: object = None, export_error: Exception | None = None) -> MagicMock:
    document = _ExportedDocument.model_validate(load_document("invoice.pdf").export_to_dict())
    document.__class__ = type("Exported", (_ExportedDocument,), {"exported": exported, "export_error": export_error})
    converter = MagicMock()
    converter.convert.return_value = SimpleNamespace(document=document, confidence=None)
    return converter


def _responses(*, broken: dict) -> dict[str, dict]:
    return {"invoice.pdf": broken, "contract.pdf": load_result("contract.pdf")}


def _without_json() -> dict:
    response = load_result("invoice.pdf")
    del response["document"]["json_content"]
    return response


def _with_json(*, value: object) -> dict:
    response = load_result("invoice.pdf")
    response["document"]["json_content"] = value
    return response


def _with_dangling_ref() -> dict:
    doc = copy.deepcopy(load_result("invoice.pdf")["document"]["json_content"])
    doc["body"]["children"][0]["$ref"] = "#/texts/9999"
    return doc


def _v2_response(*, json_uri: str = "http://s3/doc.json") -> dict:
    artifacts = [{"artifact_type": "markdown", "uri": "http://s3/doc.md"}, {"artifact_type": "json", "uri": json_uri}]
    return {"documents": [{"artifacts": artifacts}]}


def _save_like_the_orchestrator(*, service: IncrementalUpdateService, result: pa.Table, metadata: dict) -> None:
    service.save_metadata_for_incremental_update(
        job_id=JOB,
        job_run_id="run-1",
        tables=[result],
        non_recoverable_docs_table=metadata.get(Metrics.Internal.NON_RECOVERABLE_DOCS_TABLE),
    )


def _service(*, tmp_path) -> IncrementalUpdateService:
    return IncrementalUpdateService(
        store=FilesystemIncrementalMetadataStore(config={"base_dir": str(tmp_path), "lock_timeout": 5.0})
    )


def _assert_retried_on_next_run(*, service: IncrementalUpdateService, metadata: dict) -> None:
    assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 1
    assert metadata[Metrics.External.FAILED_DOCS][0]["name"] == "invoice.pdf"
    assert "will not be processed in future" not in metadata[Metrics.External.FAILED_DOCS][0]["reason"]
    assert set(service.get_all_processed_docs(job_id=JOB)) == {"id_contract.pdf"}


@pytest.mark.unit
@pytest.mark.parametrize("with_entities", MODES)
class TestUnusableRequestedJsonIsRetried:
    @pytest.mark.parametrize(
        ("broken", "bodies"),
        [
            pytest.param(_without_json(), None, id="serve_missing"),
            pytest.param(_with_json(value="{not json"), None, id="serve_malformed"),
            pytest.param(_with_json(value={"name": "x", "version": "9.0.0"}), None, id="serve_invalid_schema"),
        ],
    )
    def test_serve_v1_failures(self, tmp_path, with_entities, broken, bodies):
        service = _service(tmp_path=tmp_path)
        with _serve_operator(responses=_responses(broken=broken), with_entities=with_entities) as operator:
            tables, metadata = operator.transform(_input_table())

        _save_like_the_orchestrator(service=service, result=tables[0], metadata=metadata)

        _assert_retried_on_next_run(service=service, metadata=metadata)

    def test_serve_v1_dangling_ref_uses_artifact_failure_path(self, tmp_path, with_entities):
        service = _service(tmp_path=tmp_path)
        broken = _with_json(value=_with_dangling_ref())
        with _serve_operator(responses=_responses(broken=broken), with_entities=with_entities) as operator:
            tables, metadata = operator.transform(_input_table())

        _save_like_the_orchestrator(service=service, result=tables[0], metadata=metadata)

        _assert_retried_on_next_run(service=service, metadata=metadata)
        assert "not a valid DoclingDocument" in metadata[Metrics.External.FAILED_DOCS][0]["reason"]

    @pytest.mark.parametrize(
        "bodies",
        [
            pytest.param({"http://s3/doc.md": "# md", "http://s3/doc.json": "{not json"}, id="malformed"),
            pytest.param({"http://s3/doc.md": "# md"}, id="unfetchable"),
        ],
    )
    def test_serve_v2_failures(self, tmp_path, with_entities, bodies):
        service = _service(tmp_path=tmp_path)
        responses = {"invoice.pdf": _v2_response(), "contract.pdf": load_result("contract.pdf")}
        with _serve_operator(responses=responses, with_entities=with_entities, bodies=bodies) as operator:
            tables, metadata = operator.transform(_input_table())

        _save_like_the_orchestrator(service=service, result=tables[0], metadata=metadata)

        _assert_retried_on_next_run(service=service, metadata=metadata)

    def test_serve_v2_dangling_ref_uses_artifact_failure_path(self, tmp_path, with_entities):
        service = _service(tmp_path=tmp_path)
        responses = {"invoice.pdf": _v2_response(), "contract.pdf": load_result("contract.pdf")}
        bodies = {"http://s3/doc.md": "# md", "http://s3/doc.json": json.dumps(_with_dangling_ref())}
        with _serve_operator(responses=responses, with_entities=with_entities, bodies=bodies) as operator:
            tables, metadata = operator.transform(_input_table())

        _save_like_the_orchestrator(service=service, result=tables[0], metadata=metadata)

        _assert_retried_on_next_run(service=service, metadata=metadata)
        assert "not a valid DoclingDocument" in metadata[Metrics.External.FAILED_DOCS][0]["reason"]

    @pytest.mark.parametrize(
        "broken",
        [
            pytest.param(lambda: _converter(export_error=RuntimeError("cannot serialize")), id="export_failed"),
            pytest.param(lambda: _converter(exported={}), id="empty_export"),
            pytest.param(lambda: _converter(exported={"name": "x", "version": "9.0.0"}), id="invalid_export"),
        ],
    )
    def test_library_failures(self, tmp_path, with_entities, broken):
        service = _service(tmp_path=tmp_path)
        converters = {"invoice.pdf": broken(), "contract.pdf": _converter()}
        with _library_operator(converters=converters, with_entities=with_entities) as operator:
            tables, metadata = operator.transform(_input_table())

        _save_like_the_orchestrator(service=service, result=tables[0], metadata=metadata)

        _assert_retried_on_next_run(service=service, metadata=metadata)

    def test_library_dangling_ref_uses_artifact_failure_path(self, tmp_path, with_entities):
        service = _service(tmp_path=tmp_path)
        converters: dict[str, object] = {
            "invoice.pdf": _converter(exported=_with_dangling_ref()),
            "contract.pdf": _converter(),
        }
        with _library_operator(converters=converters, with_entities=with_entities) as operator:
            tables, metadata = operator.transform(_input_table())

        _save_like_the_orchestrator(service=service, result=tables[0], metadata=metadata)

        _assert_retried_on_next_run(service=service, metadata=metadata)
        assert "not a valid DoclingDocument" in metadata[Metrics.External.FAILED_DOCS][0]["reason"]

    def test_a_permanent_failure_is_still_not_retried(self, tmp_path, with_entities):
        service = _service(tmp_path=tmp_path)
        locked = {"success": False, "error": "PDF document is encrypted/password protected", "content": None}
        client = MagicMock()
        client.process_document.side_effect = lambda *, filename, **kw: (
            (_ for _ in ()).throw(RuntimeError(locked["error"])) if filename == "invoice.pdf" else load_result(filename)
        )
        with (
            patch(f"{SERVE}.DoclingServeClient", return_value=client),
            patch.object(LiteLLMLLMClient, "__init__", return_value=None),
        ):
            operator = ExtractOperator(config=_config(provider="docling_serve", with_entities=with_entities))
            if with_entities:
                operator.entity_adapter.extract_entities_single = MagicMock(
                    return_value={"success": True, "entities": {"title": "t"}, "error": None}
                )
            tables, metadata = operator.transform(_input_table())

        _save_like_the_orchestrator(service=service, result=tables[0], metadata=metadata)

        assert set(service.get_all_processed_docs(job_id=JOB)) == {"id_contract.pdf", "id_invoice.pdf"}


def test_valid_json_still_succeeds_on_the_library_path():
    document = load_document("invoice.pdf")
    with _library_operator(
        converters={"invoice.pdf": _converter(exported=document.export_to_dict()), "contract.pdf": _converter()},
        with_entities=False,
    ) as operator:
        tables, metadata = operator.transform(_input_table())

    assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 0
    assert DoclingDocument.model_validate_json(tables[0]["content_json"][0].as_py()).name == "invoice"
    assert content_json("invoice.pdf")
