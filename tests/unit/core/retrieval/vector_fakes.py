# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Builders and in-memory stand-ins shared by the vector search and agent tests."""

from collections.abc import Sequence
from typing import ClassVar

from docpipe.core.assets.derivatives.domain.models.derivative import (
    AclState,
    ColumnMapping,
    DocumentSetDerivative,
    EmbeddingSpec,
    VectorStoreDerivative,
)
from docpipe.core.assets.derivatives.domain.ports.derivative_resolver import DerivativeResolverPort
from docpipe.core.retrieval.application.graph_connections import GraphConnectionMap
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.agent_run import VectorHit
from docpipe.core.retrieval.domain.embedding_allowlist import EmbeddingAllowlist
from docpipe.core.retrieval.domain.vector_search import VectorSearchPort, VectorSearchTarget

CALLER = "alice"
LOCAL_PRINCIPAL = "<local-principal>"
PASSWORD = "pw-never-shown"  # pragma: allowlist secret
OPENSEARCH_BLOCK = {"opensearch": {"host": "search.internal", "port": 9200, "password": PASSWORD}}


def embedding(*, provider: str | None = "litellm", model_id: str | None = "embed-1", dimension: int | None = 4):
    return EmbeddingSpec(embedding_type="dense", provider=provider, model_id=model_id, dimension_size=dimension)


def vector_store(
    *,
    provider: str = "opensearch",
    path: str = "index-1",
    connection: str | None = None,
    spec: EmbeddingSpec | None = None,
    mapping: ColumnMapping | None = None,
) -> VectorStoreDerivative:
    return VectorStoreDerivative(
        provider=provider,
        path=path,
        connection=connection,
        embedding=spec or embedding(),
        column_mapping=mapping or ColumnMapping(allowed_users="allowed_users"),
    )


def derivative(*stores: VectorStoreDerivative, set_id: str = "set-1", protected: bool = False) -> DocumentSetDerivative:
    return DocumentSetDerivative(
        document_set_id=set_id,
        vector_stores=list(stores),
        acl_protected=protected,
        acl_state=AclState.PROTECTED if protected else AclState.UNPROTECTED,
    )


def allowlist(*, models: dict[str, list[str]] | None = None) -> EmbeddingAllowlist:
    return EmbeddingAllowlist.from_config(
        embeddings={"default_provider": "litellm", "allowed_models": models or {"litellm": ["embed-1"]}}
    )


def connections(*, block: dict | None = None) -> GraphConnectionMap:
    return GraphConnectionMap(graph_stores=OPENSEARCH_BLOCK if block is None else block)


class FakeResolver(DerivativeResolverPort):
    """Returns the same derivatives for every library, so a test can name any library ID."""

    def __init__(self, *derivatives: DocumentSetDerivative) -> None:
        self.derivatives = list(derivatives)
        self.calls = 0

    def list_for_library(self, *, library_id: str) -> list[DocumentSetDerivative]:
        self.calls += 1
        return list(self.derivatives)

    def get_for_document_set(self, *, document_set_id: str) -> DocumentSetDerivative | None:
        return next((item for item in self.derivatives if item.document_set_id == document_set_id), None)


class FakeSearcher(VectorSearchPort):
    """Returns canned hits per index name and records every search."""

    provider: ClassVar[str] = "opensearch"
    supports_acl_filter: ClassVar[bool] = True

    def __init__(self, *, hits: dict[str, Sequence[VectorHit]] | None = None, failing: frozenset[str] = frozenset()):
        self.hits = hits or {}
        self.failing = failing
        self.searches: list[tuple[VectorSearchTarget, str, int, float]] = []
        self.document_ids: list[str | None] = []

    def search(self, *, target, query_vector, limit, caller, timeout_seconds, query_text="", document_id=None):
        self.document_ids.append(document_id)
        self.searches.append((target, caller, limit, timeout_seconds))
        if target.index_name in self.failing:
            raise RuntimeError("host search.internal refused the connection")
        return list(self.hits.get(target.index_name, []))[:limit]


class FakeEmbedder:
    """Embeds every query as a fixed vector and records the models it was asked for."""

    def __init__(self, *, failing_models: frozenset[str] = frozenset()) -> None:
        self.failing_models = failing_models
        self.calls: list[tuple[str, str, str]] = []

    def embed(self, *, provider: str, model_id: str, text: str) -> list[float]:
        self.calls.append((provider, model_id, text))
        if model_id in self.failing_models:
            raise RuntimeError("embedding host unreachable")
        return [0.1, 0.2, 0.3, 0.4]


def fake_retriever(*, resolver: DerivativeResolverPort, searcher: VectorSearchPort | None = None) -> VectorRetriever:
    """A retriever whose model and stores are in memory."""
    return VectorRetriever(
        resolver=resolver,
        connections=connections(),
        allowlist=allowlist(),
        embedder=FakeEmbedder(),
        searchers={"opensearch": searcher or FakeSearcher()},
    )
