# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Application service implementing ``DerivativeResolverPort``."""

from dataclasses import replace

from docpipe.core.assets.derivatives.application.services.derivative_resolution import DerivativeResolution
from docpipe.core.assets.derivatives.domain.models.derivative import DerivativeConflict, DocumentSetDerivative
from docpipe.core.assets.derivatives.domain.ports.data_card_source import DataCardSourcePort
from docpipe.core.assets.derivatives.domain.ports.derivative_resolver import DerivativeResolverPort


class DerivativeQueryService(DerivativeResolverPort):
    """Resolves document set derivatives at read time via ``DataCardSourcePort``."""

    def __init__(self, *, source: DataCardSourcePort) -> None:
        self._source = source

    def get_for_document_set(self, *, document_set_id: str) -> DocumentSetDerivative:
        """Resolve derivatives for one document set and attach its ID and ``updated_at``."""
        return self._resolve(document_set_id=document_set_id, merge_default_connection=False)

    def list_for_library(self, *, library_id: str) -> list[DocumentSetDerivative]:
        """Resolve derivatives for every set in a library, preserving ``document_set_ids`` order.

        A set shared with another library that resolves to two or more graph targets has no card-level
        binding to this library. Its graph stores are withheld and reported as ambiguous instead of guessed.
        """
        document_set_ids = self._source.list_document_set_ids(library_id=library_id)
        derivatives = [
            self._resolve(document_set_id=doc_set_id, merge_default_connection=True) for doc_set_id in document_set_ids
        ]
        return [self._withhold_ambiguous_graphs(derivative=derivative) for derivative in derivatives]

    def _resolve(self, *, document_set_id: str, merge_default_connection: bool) -> DocumentSetDerivative:
        card = self._source.get_card(document_set_id=document_set_id)
        updated_at = self._source.get_updated_at(document_set_id=document_set_id)
        resolved = DerivativeResolution.resolve(card=card, merge_default_connection=merge_default_connection)
        return replace(resolved, document_set_id=document_set_id, updated_at=updated_at)

    def _withhold_ambiguous_graphs(self, *, derivative: DocumentSetDerivative) -> DocumentSetDerivative:
        """Drop the graph stores of a shared set with two or more targets and add one conflict per backend."""
        if len(derivative.graph_stores) < 2 or derivative.document_set_id is None:
            return derivative
        if not self._source.is_shared_document_set(document_set_id=derivative.document_set_id):
            return derivative

        backends = dict.fromkeys(store.backend for store in derivative.graph_stores)
        ambiguous = [DerivativeConflict(provider=backend, kind="ambiguous_library_target") for backend in backends]
        return replace(derivative, graph_stores=[], conflicts=[*derivative.conflicts, *ambiguous])
