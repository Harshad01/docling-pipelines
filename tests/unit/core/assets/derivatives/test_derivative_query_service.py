# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for DerivativeQueryService using an in-memory DataCardSourcePort."""

from datetime import UTC, datetime

import pytest

from docpipe.core.assets.derivatives.application.services.derivative_query_service import DerivativeQueryService
from docpipe.core.assets.derivatives.domain.models.derivative import AclState
from docpipe.core.assets.derivatives.domain.ports.data_card_source import DataCardSourcePort
from docpipe.core.assets.document_sets.domain.models.data_card import (
    DataCard,
    DataCardDerivativeStore,
    DataCardFlow,
    DataCardFlowDetails,
    DataCardJob,
    DataCardOperator,
    DataCardRun,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode


class FakeDataCardSource(DataCardSourcePort):
    def __init__(
        self,
        *,
        cards: dict[str, DataCard | None],
        updated_at: dict[str, datetime | None],
        libraries: dict[str, list[str]],
    ) -> None:
        self._cards = cards
        self._updated_at = updated_at
        self._libraries = libraries

    def get_card(self, *, document_set_id: str) -> DataCard | None:
        if document_set_id not in self._cards:
            raise DocpipeException(
                f"Document set {document_set_id} not found",
                status_code=404,
                error_code=ErrorCode.DOCUMENT_SET_NOT_FOUND,
            )
        return self._cards[document_set_id]

    def get_updated_at(self, *, document_set_id: str) -> datetime | None:
        if document_set_id not in self._updated_at:
            raise DocpipeException(
                f"Document set {document_set_id} not found",
                status_code=404,
                error_code=ErrorCode.DOCUMENT_SET_NOT_FOUND,
            )
        return self._updated_at[document_set_id]

    def list_document_set_ids(self, *, library_id: str) -> list[str]:
        if library_id not in self._libraries:
            raise DocpipeException(
                f"Library {library_id} not found",
                status_code=404,
                error_code=ErrorCode.DOCUMENT_LIBRARY_NOT_FOUND,
            )
        return list(self._libraries[library_id])


def _card_with_store(path: str) -> DataCard:
    run = DataCardRun(
        id="r1",
        executed_at="2026-01-01T00:00:00Z",
        operators=[
            DataCardOperator(type="vectordb", derivative_store=DataCardDerivativeStore(name="opensearch", path=path))
        ],
    )
    return DataCard(
        propagate_source_acls=False,
        flows=[
            DataCardFlow(
                type="docpipe_flow", details=DataCardFlowDetails(id="f1", jobs=[DataCardJob(id="j1", runs=[run])])
            )
        ],
    )


def test_list_for_library_preserves_order_and_populates_fields() -> None:
    t1 = datetime(2026, 1, 1, tzinfo=UTC)
    t2 = datetime(2026, 1, 2, tzinfo=UTC)
    source = FakeDataCardSource(
        cards={"set-b": _card_with_store("idx-b"), "set-a": _card_with_store("idx-a"), "set-c": None},
        updated_at={"set-b": t2, "set-a": t1, "set-c": None},
        libraries={"lib-1": ["set-b", "set-c", "set-a"]},
    )
    service = DerivativeQueryService(source=source)

    results = service.list_for_library(library_id="lib-1")

    assert [item.document_set_id for item in results] == ["set-b", "set-c", "set-a"]
    assert [item.updated_at for item in results] == [t2, None, t1]
    assert [item.vector_stores[0].path if item.vector_stores else None for item in results] == ["idx-b", None, "idx-a"]
    assert results[1].acl_state is AclState.UNKNOWN
    assert results[1].acl_protected is True


def test_get_for_unknown_document_set_raises_404() -> None:
    service = DerivativeQueryService(source=FakeDataCardSource(cards={}, updated_at={}, libraries={}))

    with pytest.raises(DocpipeException) as exc_info:
        service.get_for_document_set(document_set_id="missing")

    assert exc_info.value.status_code == 404
    assert exc_info.value.error_code == ErrorCode.DOCUMENT_SET_NOT_FOUND


def test_list_for_unknown_library_raises_404() -> None:
    service = DerivativeQueryService(source=FakeDataCardSource(cards={}, updated_at={}, libraries={}))

    with pytest.raises(DocpipeException) as exc_info:
        service.list_for_library(library_id="missing")

    assert exc_info.value.status_code == 404
    assert exc_info.value.error_code == ErrorCode.DOCUMENT_LIBRARY_NOT_FOUND
