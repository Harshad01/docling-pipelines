# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Server wiring of the interim retrieval agent: the stores behind the run callback of the agent routes."""

from docpipe.api.auth.dependencies import LOCAL_PRINCIPAL_USERNAME
from docpipe.api.dependencies import (
    get_document_library_repository,
    get_document_set_attachment_repository,
    get_document_set_data_store,
    get_document_set_repository,
)
from docpipe.core.assets.derivatives.adapters.data_card_source_adapter import DataCardSourceAdapter
from docpipe.core.assets.derivatives.application.services.derivative_query_service import DerivativeQueryService
from docpipe.core.assets.derivatives.domain.ports.derivative_resolver import DerivativeResolverPort
from docpipe.core.assets.document_libraries.application.services.document_library_service import (
    DocumentLibraryService,
)
from docpipe.core.assets.document_sets.application.services.data_card_service import DataCardService
from docpipe.core.assets.document_sets.application.services.document_set_service import DocumentSetService
from docpipe.core.retrieval.domain.agent_run import AgentRunCallback
from docpipe.core.retrieval.factories.retrieval_agent_factory import RetrievalAgentFactory


def build_retrieval_agent_run() -> AgentRunCallback | None:
    """Return the baseline agent run callback, or None while retrieval or its model is not configured."""
    return RetrievalAgentFactory.create(
        resolver_factory=_derivative_resolver, reserved_principals=frozenset({LOCAL_PRINCIPAL_USERNAME})
    )


def _derivative_resolver() -> DerivativeResolverPort:
    """Compose the read-time derivative resolver over the same cached repositories the API routes use."""
    set_repository = get_document_set_repository()
    source = DataCardSourceAdapter(
        data_card_service=DataCardService(repository=set_repository),
        document_set_service=DocumentSetService(
            metadata_repository=set_repository,
            data_store=get_document_set_data_store(),
            attachment_repository=get_document_set_attachment_repository(),
        ),
        document_library_service=DocumentLibraryService(repository=get_document_library_repository()),
    )
    return DerivativeQueryService(source=source)
