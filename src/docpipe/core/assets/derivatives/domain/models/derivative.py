# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Pure Python domain models for document set derivatives.

A derivative is the resolved, credential-free summary of where a document set's
searchable vector and graph stores live and how they were built. It is computed from
the document set's data card at read time and never persisted.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Literal

ConflictKind = Literal[
    "embedding_model",
    "embedding_dimension",
    "resolution_threshold",
    "extraction_model",
    "ambiguous_library_target",
]


DEFAULT_GRAPH_CONNECTION = "default"


def effective_graph_connection(connection: str | None) -> str:
    """Return the connection name a graph derivative selects: omitted or null means ``default``."""
    return DEFAULT_GRAPH_CONNECTION if connection is None else connection


class AclState(StrEnum):
    """Access control state derived from a document set's data card."""

    PROTECTED = "protected"
    UNPROTECTED = "unprotected"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class EmbeddingSpec:
    """Embedding model metadata paired with a vector store."""

    embedding_type: str | None = None
    provider: str | None = None
    model_id: str | None = None
    dimension_size: int | None = None


@dataclass(frozen=True)
class ColumnMapping:
    """Explicit index column names mapped from a vectordb operator's feature_mappings.

    Null means no explicit mapping was recorded; consumers apply operator defaults
    for every field except ``allowed_users`` and ``document_name``, which have no default.
    """

    document_id: str | None = None
    text: str | None = None
    vector: str | None = None
    sparse: str | None = None
    allowed_users: str | None = None
    document_name: str | None = None


@dataclass(frozen=True)
class VectorStoreDerivative:
    """Resolved summary of one vector store declared in a document set's data card."""

    provider: str
    path: str
    connection: str | None = None
    add_sparse_vector: bool | None = None
    embedding: EmbeddingSpec | None = None
    column_mapping: ColumnMapping = field(default_factory=ColumnMapping)
    correlatable: bool = True


@dataclass(frozen=True)
class GraphExtractionSpec:
    """The knowledge extraction that produced a graph store's facts."""

    provider: str | None = None
    model_id: str | None = None
    sources: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class GraphResolutionEmbeddingSpec:
    """The embedding model a graph store uses to resolve entity names."""

    provider: str | None = None
    model_id: str | None = None


@dataclass(frozen=True)
class GraphResolutionSpec:
    """How a graph store merges same-name entities. ``embedding`` is None for lexical-only resolution."""

    strategy: str
    merge_above: float
    embedding: GraphResolutionEmbeddingSpec | None = None


@dataclass(frozen=True)
class GraphStoreDerivative:
    """Resolved summary of one graph store declared in a document set's data card.

    ``connection`` is the non-secret label of a named server connection. None (omitted or null) and the
    string ``"default"`` both select the ``default`` connection; a label with no server mapping is unavailable
    and never falls back to ``default``.
    ``retrievable`` is a static card-level fact, not a live reachability check.
    """

    backend: str
    namespace: str
    resolution: GraphResolutionSpec
    connection: str | None = None
    extraction: GraphExtractionSpec | None = None
    retrievable: bool = True


@dataclass(frozen=True)
class DerivativeConflict:
    """Conflict reported when flows disagree on one store, or a shared set's graph target is ambiguous.

    Carries only the store provider and conflict kind, never model names, index, namespace, or path.
    """

    provider: str
    kind: ConflictKind


@dataclass(frozen=True)
class DocumentSetDerivative:
    """Resolved derivatives for a single document set."""

    document_set_id: str | None = None
    updated_at: datetime | None = None
    vector_stores: list[VectorStoreDerivative] = field(default_factory=list)
    graph_stores: list[GraphStoreDerivative] = field(default_factory=list)
    acl_state: AclState = AclState.UNKNOWN
    acl_protected: bool = True
    purpose: str | None = None
    summary: str | None = None
    language: str | None = None
    conflicts: list[DerivativeConflict] = field(default_factory=list)
