# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Adapter tests for DataCardSourceAdapter over LocalAssetRepository."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from docpipe.core.assets.common.adapters.repositories.local_asset_repository import LocalAssetRepository
from docpipe.core.assets.derivatives.adapters.data_card_source_adapter import DataCardSourceAdapter
from docpipe.core.assets.derivatives.application.services.derivative_query_service import DerivativeQueryService
from docpipe.core.assets.document_libraries.application.services.document_library_service import DocumentLibraryService
from docpipe.core.assets.document_libraries.domain.models.document_library import DocumentLibrary
from docpipe.core.assets.document_sets.application.services.data_card_service import DataCardService
from docpipe.core.assets.document_sets.application.services.document_set_service import DocumentSetService
from docpipe.core.assets.document_sets.domain.models.data_card import (
    DataCard,
    DataCardDerivativeStore,
    DataCardFlow,
    DataCardFlowDetails,
    DataCardJob,
    DataCardOperator,
    DataCardRun,
)
from docpipe.core.assets.document_sets.domain.models.document_set import DocumentSet
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode


def _make_adapter(
    tmp_path: Path,
) -> tuple[DataCardSourceAdapter, LocalAssetRepository[DocumentSet], DocumentLibraryService]:
    doc_set_repo = LocalAssetRepository[DocumentSet](asset_type=DocumentSet, storage_path=str(tmp_path / "sets"))
    library_repo = LocalAssetRepository[DocumentLibrary](
        asset_type=DocumentLibrary, storage_path=str(tmp_path / "libs")
    )
    data_card_service = DataCardService(repository=doc_set_repo)
    document_set_service = DocumentSetService(
        metadata_repository=doc_set_repo,
        data_store=MagicMock(),
        attachment_repository=MagicMock(),
    )
    library_service = DocumentLibraryService(repository=library_repo)
    adapter = DataCardSourceAdapter(
        data_card_service=data_card_service,
        document_set_service=document_set_service,
        document_library_service=library_service,
    )
    return adapter, doc_set_repo, library_service


def test_adapter_reads_card_timestamp_and_library_order(tmp_path: Path) -> None:
    adapter, doc_set_repo, library_service = _make_adapter(tmp_path)
    run = DataCardRun(
        id="r1",
        executed_at="2026-01-01T00:00:00Z",
        operators=[
            DataCardOperator(type="vectordb", derivative_store=DataCardDerivativeStore(name="opensearch", path="docs"))
        ],
    )
    card = DataCard(
        propagate_source_acls=True,
        flows=[
            DataCardFlow(
                type="docpipe_flow", details=DataCardFlowDetails(id="f1", jobs=[DataCardJob(id="j1", runs=[run])])
            )
        ],
    )
    first = doc_set_repo.save(asset=DocumentSet(asset_id="set-1", name="First", data_card=card))
    second = doc_set_repo.save(
        asset=DocumentSet(
            asset_id="set-2",
            name="Second",
            metadata={
                "derivatives": [{"provider": "milvus", "path": "ignored"}],
                "retrieval_derivatives": [{"provider": "milvus", "path": "ignored"}],
            },
        )
    )
    library = library_service.create_library(name="Contracts")
    library_service.add_document_sets_bulk(library_id=library.library_id, document_set_ids=["set-2", "set-1"])

    resolver = DerivativeQueryService(source=adapter)
    results = resolver.list_for_library(library_id=library.library_id)

    assert [item.document_set_id for item in results] == ["set-2", "set-1"]
    assert results[0].vector_stores == []
    assert results[0].updated_at == second.updated_at
    assert [store.path for store in results[1].vector_stores] == ["docs"]
    assert results[1].updated_at == first.updated_at


def test_adapter_propagates_404_for_missing_ids(tmp_path: Path) -> None:
    adapter, _, _ = _make_adapter(tmp_path)

    with pytest.raises(DocpipeException) as set_exc:
        adapter.get_card(document_set_id="missing")
    assert (set_exc.value.status_code, set_exc.value.error_code) == (404, ErrorCode.DOCUMENT_SET_NOT_FOUND)

    with pytest.raises(DocpipeException) as lib_exc:
        adapter.list_document_set_ids(library_id="missing")
    assert (lib_exc.value.status_code, lib_exc.value.error_code) == (404, ErrorCode.DOCUMENT_LIBRARY_NOT_FOUND)


def test_adapter_reports_a_set_in_two_libraries_as_shared(tmp_path: Path) -> None:
    adapter, doc_set_repo, library_service = _make_adapter(tmp_path)
    for set_id in ("set-1", "set-2"):
        doc_set_repo.save(asset=DocumentSet(asset_id=set_id, name=set_id))
    first = library_service.create_library(name="First")
    second = library_service.create_library(name="Second")
    library_service.add_document_sets_bulk(library_id=first.library_id, document_set_ids=["set-1", "set-2"])
    library_service.add_document_sets_bulk(library_id=second.library_id, document_set_ids=["set-1"])

    assert adapter.is_shared_document_set(document_set_id="set-1") is True
    assert adapter.is_shared_document_set(document_set_id="set-2") is False
    assert adapter.is_shared_document_set(document_set_id="in-no-library") is False
