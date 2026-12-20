# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""In-memory data card source and card builders shared by the derivative and graph admission tests."""

from datetime import datetime

from docpipe.core.assets.derivatives.domain.ports.data_card_source import DataCardSourcePort
from docpipe.core.assets.document_sets.domain.models.data_card import (
    DataCard,
    DataCardDerivativeStore,
    DataCardFlow,
    DataCardFlowDetails,
    DataCardGraphResolution,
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

    def is_shared_document_set(self, *, document_set_id: str) -> bool:
        return sum(document_set_id in members for members in self._libraries.values()) >= 2


def card_with_graphs(*targets: tuple[str, str | None, str], retrievable: bool | None = True) -> DataCard:
    """Card whose latest run writes one graph store per ``(backend, connection, namespace)`` target."""
    operators = [
        DataCardOperator(
            type="graph_store",
            node_id=f"graph-{index}",
            derivative_store=DataCardDerivativeStore(
                name=backend,
                connection=connection,
                path=namespace,
                resolution=DataCardGraphResolution(merge_above=0.88),
                retrievable=retrievable,
            ),
        )
        for index, (backend, connection, namespace) in enumerate(targets)
    ]
    run = DataCardRun(id="r1", executed_at="2026-01-01T00:00:00Z", operators=operators)
    return DataCard(
        propagate_source_acls=False,
        flows=[
            DataCardFlow(
                type="docpipe_flow", details=DataCardFlowDetails(id="f1", jobs=[DataCardJob(id="j1", runs=[run])])
            )
        ],
    )
