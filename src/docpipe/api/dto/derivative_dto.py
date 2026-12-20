# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Response DTOs for GET /document-sets/{id}/derivatives.

Every field is an allowlisted, non-secret fact. There are no connection settings, hosts, ports, database
names, filesystem paths, credentials or embedding provider configuration, because none is ever read from the
data card into the derivative.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class VectorEmbeddingResponse(BaseModel):
    """Embedding model of a vector store."""

    embedding_type: str | None = Field(default=None, description="Vector kind, dense or binary", examples=["dense"])
    provider: str | None = Field(default=None, description="Embedding provider", examples=["watsonx"])
    model_id: str | None = Field(default=None, description="Model identifier")
    dimension_size: int | None = Field(default=None, description="Vector dimension", examples=[768])


class VectorColumnMappingResponse(BaseModel):
    """Index column names that were mapped explicitly; null means no mapping was recorded."""

    document_id: str | None = Field(default=None, description="Column holding the document ID")
    text: str | None = Field(default=None, description="Column holding the text")
    vector: str | None = Field(default=None, description="Column holding the dense vector")
    sparse: str | None = Field(default=None, description="Column holding the sparse vector")
    allowed_users: str | None = Field(default=None, description="Column holding the allowed users")


class VectorStoreResponse(BaseModel):
    """A vector store of the document set."""

    provider: str = Field(description="Store provider", examples=["opensearch"])
    path: str = Field(description="Index or collection name", examples=["support_v1"])
    connection: str | None = Field(default=None, description="Connection label; null means the default connection")
    add_sparse_vector: bool | None = Field(default=None, description="Whether a sparse vector is also written")
    embedding: VectorEmbeddingResponse | None = Field(default=None, description="Paired embedding model")
    column_mapping: VectorColumnMappingResponse = Field(
        default_factory=VectorColumnMappingResponse, description="Explicit index column names"
    )
    correlatable: bool = Field(default=True, description="Whether index rows can be matched to document IDs")


class GraphResolutionEmbeddingResponse(BaseModel):
    """Embedding model a graph store uses to resolve entity names."""

    provider: str | None = Field(default=None, description="Embedding provider", examples=["watsonx"])
    model_id: str | None = Field(default=None, description="Model identifier")


class GraphResolutionResponse(BaseModel):
    """How a graph store merges same-name entities."""

    strategy: Literal["contextual"] = Field(description="Resolution strategy", examples=["contextual"])
    merge_above: float = Field(ge=0, le=1, description="Similarity at or above which a candidate is merged")
    embedding: GraphResolutionEmbeddingResponse | None = Field(
        default=None, description="Embedding model of the resolution, null for lexical-only resolution"
    )


class GraphExtractionResponse(BaseModel):
    """The knowledge extraction that produced a graph store's facts."""

    provider: str | None = Field(default=None, description="Inference provider", examples=["watsonx"])
    model_id: str | None = Field(default=None, description="Model identifier")
    sources: list[str] = Field(default_factory=list, description="Fact sources observed in the stored documents")


class GraphStoreResponse(BaseModel):
    """A graph store of the document set."""

    backend: str = Field(description="Graph backend", examples=["neo4j"])
    connection: str | None = Field(default=None, description="Connection label; null means the default connection")
    namespace: str = Field(description="Graph namespace", examples=["contracts"])
    extraction: GraphExtractionResponse | None = Field(
        default=None, description="Producing extraction, null for a lexical-only graph"
    )
    resolution: GraphResolutionResponse = Field(description="Entity resolution settings")
    retrievable: bool = Field(description="Whether the graph is persistent and can be read back")


class DerivativeConflictResponse(BaseModel):
    """A conflict between flows, or an ambiguous graph target of a shared set. Names no model, path or namespace."""

    provider: str = Field(description="Store provider the conflict concerns", examples=["neo4j"])
    kind: Literal[
        "embedding_model",
        "embedding_dimension",
        "resolution_threshold",
        "extraction_model",
        "ambiguous_library_target",
    ] = Field(description="Conflict kind")


class DocumentSetDerivativesResponse(BaseModel):
    """Resolved derivatives of one document set, computed from its data card."""

    document_set_id: str | None = Field(default=None, description="Document set identifier")
    updated_at: datetime | None = Field(default=None, description="Last update of the document set")
    vector_stores: list[VectorStoreResponse] = Field(default_factory=list, description="Vector stores")
    graph_stores: list[GraphStoreResponse] = Field(default_factory=list, description="Graph stores")
    acl_state: Literal["protected", "unprotected", "unknown"] = Field(description="Access control state")
    acl_protected: bool = Field(description="True when reads must check the source allowed users")
    purpose: str | None = Field(default=None, description="Why the document set exists")
    summary: str | None = Field(default=None, description="What the document set contains")
    language: str | None = Field(default=None, description="Language of the documents", examples=["en"])
    conflicts: list[DerivativeConflictResponse] = Field(default_factory=list, description="Reported conflicts")
