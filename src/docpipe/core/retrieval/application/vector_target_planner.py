# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Picks the vector stores of a library that the baseline search may query.

Pure: it reads the resolved derivatives, the server connection map and the embedding allowlist, and
touches no store. A store that is skipped adds one fixed note code, never a name, path or setting.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from docpipe.core.assets.derivatives.domain.models.derivative import DocumentSetDerivative, VectorStoreDerivative
from docpipe.core.retrieval.application.graph_connections import GraphConnectionMap
from docpipe.core.retrieval.domain.embedding_allowlist import EmbeddingAllowlist
from docpipe.core.retrieval.domain.vector_search import VectorSearchPort, VectorSearchTarget

# Index fields the vectordb operator writes when the data card records no explicit column mapping.
DEFAULT_DOCUMENT_ID_FIELD = "document_id"
DEFAULT_TEXT_FIELD = "text"
DEFAULT_VECTOR_FIELD = "vector_embeddings"
DEFAULT_MILVUS_SPARSE_FIELD = "sparse_vector"

NO_VECTOR_STORE = "no_vector_store"
NO_EMBEDDING_MODEL = "no_embedding_model"
EMBEDDING_TYPE_UNSUPPORTED = "embedding_type_unsupported"
EMBEDDING_MODEL_NOT_ALLOWED = "embedding_model_not_allowed"
PROVIDER_UNSUPPORTED = "provider_unsupported"
CONNECTION_NOT_CONFIGURED = "connection_not_configured"
ACL_PROTECTED_STORE_SKIPPED = "acl_protected_store_skipped"


@dataclass(frozen=True)
class VectorPlan:
    """The stores to query and the distinct note codes of the stores that were skipped."""

    targets: tuple[VectorSearchTarget, ...]
    notes: tuple[str, ...] = ()

    @property
    def incomplete(self) -> bool:
        return bool(self.notes)


class VectorTargetPlanner:
    """Decides, store by store, whether a library's vector index can be searched for this caller."""

    @staticmethod
    def plan(
        *,
        derivatives: Sequence[DocumentSetDerivative],
        connections: GraphConnectionMap,
        allowlist: EmbeddingAllowlist,
        searchers: Mapping[str, VectorSearchPort],
    ) -> VectorPlan:
        """Plan every vector store of every set of the library.

        A set that has no vector store is itself reported, so a library with nothing to search is not silent.
        """
        targets: list[VectorSearchTarget] = []
        notes: list[str] = []
        for derivative in derivatives:
            if not derivative.vector_stores:
                notes.append(NO_VECTOR_STORE)
            for store in derivative.vector_stores:
                outcome = VectorTargetPlanner._plan_store(
                    derivative=derivative,
                    store=store,
                    connections=connections,
                    allowlist=allowlist,
                    searchers=searchers,
                )
                if isinstance(outcome, VectorSearchTarget):
                    targets.append(outcome)
                else:
                    notes.append(outcome)
        return VectorPlan(targets=tuple(targets), notes=tuple(dict.fromkeys(notes)))

    @staticmethod
    def _plan_store(
        *,
        derivative: DocumentSetDerivative,
        store: VectorStoreDerivative,
        connections: GraphConnectionMap,
        allowlist: EmbeddingAllowlist,
        searchers: Mapping[str, VectorSearchPort],
    ) -> VectorSearchTarget | str:
        """Return the target, or the note code of the first check the store fails."""
        embedding = store.embedding
        if embedding is None or not embedding.model_id or embedding.dimension_size is None:
            return NO_EMBEDDING_MODEL
        if embedding.embedding_type not in (None, "dense"):
            return EMBEDDING_TYPE_UNSUPPORTED
        if not allowlist.allows(provider=embedding.provider, model_id=embedding.model_id):
            return EMBEDDING_MODEL_NOT_ALLOWED
        searcher = searchers.get(store.provider)
        if searcher is None:
            return PROVIDER_UNSUPPORTED
        connection = connections.resolve(backend=store.provider, connection=store.connection)
        if connection is None:
            return CONNECTION_NOT_CONFIGURED
        mapping = store.column_mapping
        acl_field = mapping.allowed_users
        if derivative.acl_protected and not (searcher.supports_acl_filter and acl_field):
            return ACL_PROTECTED_STORE_SKIPPED
        # The allowlist accepted the pair, so a null provider means the configured default one.
        embedding_provider = allowlist.default_provider if embedding.provider is None else embedding.provider
        sparse_field = mapping.sparse if store.add_sparse_vector else None
        if store.add_sparse_vector and store.provider == "milvus":
            sparse_field = sparse_field or DEFAULT_MILVUS_SPARSE_FIELD
        return VectorSearchTarget(
            set_id=str(derivative.document_set_id),
            provider=store.provider,
            index_name=store.path,
            connection=connection.settings,
            document_id_field=mapping.document_id or DEFAULT_DOCUMENT_ID_FIELD,
            text_field=mapping.text or DEFAULT_TEXT_FIELD,
            vector_field=mapping.vector or DEFAULT_VECTOR_FIELD,
            acl_field=acl_field if derivative.acl_protected else None,
            embedding_provider=str(embedding_provider),
            embedding_model_id=embedding.model_id,
            sparse_field=sparse_field,
            name_field=mapping.document_name,
        )
