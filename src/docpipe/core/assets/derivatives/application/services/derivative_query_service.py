# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Application service implementing ``DerivativeResolverPort``."""

from dataclasses import replace

from docpipe.core.assets.derivatives.application.services.derivative_resolution import DerivativeResolution
from docpipe.core.assets.derivatives.domain.models.derivative import DocumentSetDerivative
from docpipe.core.assets.derivatives.domain.ports.data_card_source import DataCardSourcePort
from docpipe.core.assets.derivatives.domain.ports.derivative_resolver import DerivativeResolverPort


class DerivativeQueryService(DerivativeResolverPort):
    """Resolves document set derivatives at read time via ``DataCardSourcePort``."""

    def __init__(self, *, source: DataCardSourcePort) -> None:
        self._source = source

    def get_for_document_set(self, *, document_set_id: str) -> DocumentSetDerivative:
        """Resolve derivatives for one document set and attach its ID and ``updated_at``."""
        card = self._source.get_card(document_set_id=document_set_id)
        updated_at = self._source.get_updated_at(document_set_id=document_set_id)
        resolved = DerivativeResolution.resolve(card=card)
        return replace(resolved, document_set_id=document_set_id, updated_at=updated_at)

    def list_for_library(self, *, library_id: str) -> list[DocumentSetDerivative]:
        """Resolve derivatives for every set in a library, preserving ``document_set_ids`` order."""
        document_set_ids = self._source.list_document_set_ids(library_id=library_id)
        return [self.get_for_document_set(document_set_id=doc_set_id) for doc_set_id in document_set_ids]
