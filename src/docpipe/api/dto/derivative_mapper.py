# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""DerivativeMapper - conversion from the derivative domain models to their response DTOs."""

from docpipe.api.dto.derivative_dto import (
    DerivativeConflictResponse,
    DocumentSetDerivativesResponse,
    GraphExtractionResponse,
    GraphResolutionEmbeddingResponse,
    GraphResolutionResponse,
    GraphStoreResponse,
    VectorColumnMappingResponse,
    VectorEmbeddingResponse,
    VectorStoreResponse,
)
from docpipe.core.assets.derivatives.domain.models.derivative import (
    DocumentSetDerivative,
    GraphStoreDerivative,
    VectorStoreDerivative,
)


class DerivativeMapper:
    """Static mapper from a ``DocumentSetDerivative`` to ``DocumentSetDerivativesResponse``.

    Fields are copied one by one, so a field added to a domain model reaches the API only when it is added here.
    """

    @staticmethod
    def to_response(*, derivative: DocumentSetDerivative) -> DocumentSetDerivativesResponse:
        """Convert a resolved derivative to its flat response."""
        return DocumentSetDerivativesResponse(
            document_set_id=derivative.document_set_id,
            updated_at=derivative.updated_at,
            vector_stores=[
                DerivativeMapper.vector_store_to_response(store=store) for store in derivative.vector_stores
            ],
            graph_stores=[DerivativeMapper.graph_store_to_response(store=store) for store in derivative.graph_stores],
            acl_state=derivative.acl_state.value,
            acl_protected=derivative.acl_protected,
            purpose=derivative.purpose,
            summary=derivative.summary,
            language=derivative.language,
            conflicts=[
                DerivativeConflictResponse(provider=conflict.provider, kind=conflict.kind)
                for conflict in derivative.conflicts
            ],
        )

    @staticmethod
    def graph_store_to_response(*, store: GraphStoreDerivative) -> GraphStoreResponse:
        """Convert a graph store derivative to its response."""
        extraction = store.extraction
        embedding = store.resolution.embedding
        return GraphStoreResponse(
            backend=store.backend,
            connection=store.connection,
            namespace=store.namespace,
            extraction=(
                GraphExtractionResponse(
                    provider=extraction.provider, model_id=extraction.model_id, sources=list(extraction.sources)
                )
                if extraction is not None
                else None
            ),
            resolution=GraphResolutionResponse(
                strategy=store.resolution.strategy,
                merge_above=store.resolution.merge_above,
                embedding=(
                    GraphResolutionEmbeddingResponse(provider=embedding.provider, model_id=embedding.model_id)
                    if embedding is not None
                    else None
                ),
            ),
            retrievable=store.retrievable,
        )

    @staticmethod
    def vector_store_to_response(*, store: VectorStoreDerivative) -> VectorStoreResponse:
        """Convert a vector store derivative to its response."""
        embedding = store.embedding
        mapping = store.column_mapping
        return VectorStoreResponse(
            provider=store.provider,
            path=store.path,
            connection=store.connection,
            add_sparse_vector=store.add_sparse_vector,
            embedding=(
                VectorEmbeddingResponse(
                    embedding_type=embedding.embedding_type,
                    provider=embedding.provider,
                    model_id=embedding.model_id,
                    dimension_size=embedding.dimension_size,
                )
                if embedding is not None
                else None
            ),
            column_mapping=VectorColumnMappingResponse(
                document_id=mapping.document_id,
                text=mapping.text,
                vector=mapping.vector,
                sparse=mapping.sparse,
                allowed_users=mapping.allowed_users,
            ),
            correlatable=store.correlatable,
        )
