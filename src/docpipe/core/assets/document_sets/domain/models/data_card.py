# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Data card domain model for Document Sets.

A data card is the provenance record of a document set. It is nested the way the
enterprise data card is: ``flows -> jobs -> runs -> operators``, with the details
of each operator (sources, embeddings, chunking, derivative store) under the
operator entry.

Loading is lenient. ``from_dict`` reads only the documented keys, ignores unknown
keys, tolerates missing keys and wrong container types, and loads a card written in
the former flat shape as an empty card. ``to_dict`` emits only documented keys and
emits null values so that the stored shape is stable.

The module holds plain dataclasses and no framework imports.
"""

from dataclasses import dataclass, field
from typing import Any, Final, Literal

GRAPH_RESOLUTION_STRATEGY: Final = "contextual"


def _str_or_none(value: Any) -> str | None:
    """Return the value when it is a string, otherwise None."""
    return value if isinstance(value, str) else None


def _int_or_none(value: Any) -> int | None:
    """Return the value when it is an integer (not a bool), otherwise None."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _bool_or_none(value: Any) -> bool | None:
    """Return the value when it is a bool, otherwise None."""
    return value if isinstance(value, bool) else None


def merge_above_or_none(value: Any) -> float | None:
    """Return the similarity threshold as a float when it is a number from 0 to 1 inclusive, otherwise None.

    The range is checked before the float conversion so that an integer too large for a float cannot raise.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        return None
    return float(value)


def _str_items(value: Any) -> list[str]:
    """Return the string items of a list, or an empty list when the value is not a list."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def _dict_items(value: Any) -> list[dict[str, Any]]:
    """Return the dictionary items of a list, or an empty list when the value is not a list."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


@dataclass
class DataCardCurator:
    """The person or group that curates a document set.

    Attributes:
        id: Identifier of the curator
        type: Kind of curator, for example ``user``
    """

    id: str | None = None
    type: str | None = None

    @classmethod
    def from_dict(cls, *, data: Any) -> "DataCardCurator | None":
        """Create a curator from a dictionary, or None when the value is not a dictionary."""
        if not isinstance(data, dict):
            return None
        return cls(id=_str_or_none(data.get("id")), type=_str_or_none(data.get("type")))

    def to_dict(self) -> dict[str, Any]:
        """Convert the curator to its dictionary representation."""
        return {"id": self.id, "type": self.type}


@dataclass
class DataCardDocuments:
    """Document counts and sizes of a job.

    Attributes:
        input_count: Number of documents received
        processed_count: Number of documents stored
        input_size: Size of the input in bytes, when known
        processed_size: Size of the stored data in bytes, when known
    """

    input_count: int | None = None
    processed_count: int | None = None
    input_size: int | None = None
    processed_size: int | None = None

    @classmethod
    def from_dict(cls, *, data: Any) -> "DataCardDocuments | None":
        """Create document counts from a dictionary, or None when the value is not a dictionary."""
        if not isinstance(data, dict):
            return None
        return cls(
            input_count=_int_or_none(data.get("input_count")),
            processed_count=_int_or_none(data.get("processed_count")),
            input_size=_int_or_none(data.get("input_size")),
            processed_size=_int_or_none(data.get("processed_size")),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert the document counts to their dictionary representation."""
        return {
            "input_count": self.input_count,
            "processed_count": self.processed_count,
            "input_size": self.input_size,
            "processed_size": self.processed_size,
        }


@dataclass
class DataCardSource:
    """A data source an ingest operator read from.

    Attributes:
        input: Provider name, for example ``filesystem`` or ``s3``
        name: Display name of the source location
        paths: Non-secret location values built from the provider's location fields
    """

    input: str | None = None
    name: str | None = None
    paths: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, *, data: Any) -> "DataCardSource":
        """Create a source from a dictionary."""
        if not isinstance(data, dict):
            return cls()
        raw_paths = data.get("paths")
        paths = [item for item in raw_paths if isinstance(item, str)] if isinstance(raw_paths, list) else []
        return cls(input=_str_or_none(data.get("input")), name=_str_or_none(data.get("name")), paths=paths)

    def to_dict(self) -> dict[str, Any]:
        """Convert the source to its dictionary representation."""
        return {"input": self.input, "name": self.name, "paths": list(self.paths)}


@dataclass
class DataCardEmbedding:
    """The embeddings an embeddings operator produced.

    Attributes:
        type: ``dense`` or ``binary``
        provider: Embedding provider (an OSS addition to the enterprise schema)
        model_id: Model identifier
        feature: Source table column holding the vectors, not an index field
        dimension_size: Vector dimension, when it could be detected
    """

    type: str | None = None
    provider: str | None = None
    model_id: str | None = None
    feature: str | None = None
    dimension_size: int | None = None

    @classmethod
    def from_dict(cls, *, data: Any) -> "DataCardEmbedding":
        """Create an embedding entry from a dictionary."""
        if not isinstance(data, dict):
            return cls()
        return cls(
            type=_str_or_none(data.get("type")),
            provider=_str_or_none(data.get("provider")),
            model_id=_str_or_none(data.get("model_id")),
            feature=_str_or_none(data.get("feature")),
            dimension_size=_int_or_none(data.get("dimension_size")),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert the embedding entry to its dictionary representation."""
        return {
            "type": self.type,
            "provider": self.provider,
            "model_id": self.model_id,
            "feature": self.feature,
            "dimension_size": self.dimension_size,
        }


@dataclass
class DataCardChunkDetails:
    """How a chunker operator split the documents.

    Attributes:
        type: Chunk type, for example ``hybrid``
        size: Configured chunk size, when set
    """

    type: str | None = None
    size: int | None = None

    @classmethod
    def from_dict(cls, *, data: Any) -> "DataCardChunkDetails | None":
        """Create chunk details from a dictionary, or None when the value is not a dictionary."""
        if not isinstance(data, dict):
            return None
        return cls(type=_str_or_none(data.get("type")), size=_int_or_none(data.get("size")))

    def to_dict(self) -> dict[str, Any]:
        """Convert the chunk details to their dictionary representation."""
        return {"type": self.type, "size": self.size}


@dataclass
class DataCardFeatureMapping:
    """Which index column holds a feature, as written on a vectordb operator.

    Attributes:
        feature_name: Feature name, for example ``embeddings``
        mapped_column_name: Column name in the index
    """

    feature_name: str | None = None
    mapped_column_name: str | None = None

    @classmethod
    def from_dict(cls, *, data: Any) -> "DataCardFeatureMapping":
        """Create a feature mapping from a dictionary."""
        if not isinstance(data, dict):
            return cls()
        return cls(
            feature_name=_str_or_none(data.get("feature_name")),
            mapped_column_name=_str_or_none(data.get("mapped_column_name")),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert the feature mapping to its dictionary representation."""
        return {"feature_name": self.feature_name, "mapped_column_name": self.mapped_column_name}


@dataclass
class DataCardGraphEmbedding:
    """The embedding model a graph store uses to resolve entity names. Holds no connection settings.

    Attributes:
        provider: Lower-cased provider name; None when it was not set or was a secret reference
        model_id: Model identifier; None when it was not set or was a secret reference
    """

    provider: str | None = None
    model_id: str | None = None

    @classmethod
    def from_dict(cls, *, data: Any) -> "DataCardGraphEmbedding | None":
        """Create a graph embedding from a dictionary, or None when the value is not a dictionary."""
        if not isinstance(data, dict):
            return None
        return cls(provider=_str_or_none(data.get("provider")), model_id=_str_or_none(data.get("model_id")))

    def to_dict(self) -> dict[str, Any]:
        """Convert the graph embedding to its dictionary representation."""
        return {"provider": self.provider, "model_id": self.model_id}


@dataclass
class DataCardGraphResolution:
    """How a graph store merges same-name entities.

    Attributes:
        strategy: Resolution strategy; always ``contextual``
        merge_above: Similarity from 0 to 1 at or above which one same-name candidate is merged
        embedding: Embedding model of the resolution, or None for lexical-only resolution
    """

    merge_above: float
    strategy: Literal["contextual"] = GRAPH_RESOLUTION_STRATEGY
    embedding: DataCardGraphEmbedding | None = None

    @classmethod
    def from_dict(cls, *, data: Any) -> "DataCardGraphResolution | None":
        """Create a resolution from a dictionary.

        Returns None when the value is not a dictionary, ``merge_above`` is not a number from 0 to 1, or the
        strategy is set to anything but ``contextual``. A missing strategy reads as ``contextual``. A
        resolution that cannot be read back as written is dropped rather than rewritten.
        """
        if not isinstance(data, dict):
            return None
        merge_above = merge_above_or_none(data.get("merge_above"))
        if merge_above is None or data.get("strategy") not in (None, GRAPH_RESOLUTION_STRATEGY):
            return None
        return cls(
            merge_above=merge_above,
            embedding=DataCardGraphEmbedding.from_dict(data=data.get("embedding")),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert the resolution to its dictionary representation."""
        return {
            "strategy": self.strategy,
            "merge_above": self.merge_above,
            "embedding": self.embedding.to_dict() if self.embedding is not None else None,
        }


@dataclass
class DataCardExtractionDetails:
    """The model of a knowledge graph extraction operator and the fact sources seen in its output.

    Attributes:
        provider: Inference provider; None when it was not set or was a secret reference
        model_id: Model identifier
        sources: Sorted unique fact sources observed in the stored table
    """

    provider: str | None = None
    model_id: str | None = None
    sources: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, *, data: Any) -> "DataCardExtractionDetails | None":
        """Create extraction details from a dictionary, or None when the value is not a dictionary."""
        if not isinstance(data, dict):
            return None
        return cls(
            provider=_str_or_none(data.get("provider")),
            model_id=_str_or_none(data.get("model_id")),
            sources=_str_items(data.get("sources")),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert the extraction details to their dictionary representation."""
        return {"provider": self.provider, "model_id": self.model_id, "sources": list(self.sources)}


@dataclass
class DataCardDerivativeStore:
    """The index or graph a vectordb or graph_store operator writes to. Holds no connection parameters.

    Attributes:
        name: Provider name, for example ``opensearch`` or ``neo4j``
        path: Index or collection name, or the graph namespace
        connection: Non-secret label of the named cluster (an OSS addition); None means the default connection
        add_sparse_vector: Whether the index also holds a sparse or text field (an OSS addition)
        feature_mappings: Mappings as written on the operator, or None when none were set
        resolution: Entity resolution settings (graph stores only)
        retrievable: Whether the store is persistent and can be read back; set for graph stores only
        producing_extraction_node_ids: Node IDs of the extraction operator that feeds a graph store;
            empty for a lexical-only store, and never longer than one
    """

    name: str | None = None
    path: str | None = None
    connection: str | None = None
    add_sparse_vector: bool | None = None
    feature_mappings: list[DataCardFeatureMapping] | None = None
    resolution: DataCardGraphResolution | None = None
    retrievable: bool | None = None
    producing_extraction_node_ids: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, *, data: Any) -> "DataCardDerivativeStore | None":
        """Create a derivative store from a dictionary, or None when the value is not a dictionary.

        A ``feature_mappings`` value that is not a list loads as None, and list items that are
        not objects are dropped. The graph fields load as None or an empty list when missing.
        """
        if not isinstance(data, dict):
            return None
        raw_mappings = data.get("feature_mappings")
        mappings = (
            [DataCardFeatureMapping.from_dict(data=item) for item in _dict_items(raw_mappings)]
            if isinstance(raw_mappings, list)
            else None
        )
        return cls(
            name=_str_or_none(data.get("name")),
            path=_str_or_none(data.get("path")),
            connection=_str_or_none(data.get("connection")),
            add_sparse_vector=_bool_or_none(data.get("add_sparse_vector")),
            feature_mappings=mappings,
            resolution=DataCardGraphResolution.from_dict(data=data.get("resolution")),
            retrievable=_bool_or_none(data.get("retrievable")),
            producing_extraction_node_ids=_str_items(data.get("producing_extraction_node_ids")),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert the derivative store to its dictionary representation."""
        return {
            "name": self.name,
            "path": self.path,
            "connection": self.connection,
            "add_sparse_vector": self.add_sparse_vector,
            "feature_mappings": (
                [mapping.to_dict() for mapping in self.feature_mappings] if self.feature_mappings is not None else None
            ),
            "resolution": self.resolution.to_dict() if self.resolution is not None else None,
            "retrievable": self.retrievable,
            "producing_extraction_node_ids": list(self.producing_extraction_node_ids),
        }


@dataclass
class DataCardOperator:
    """An operator that took part in a run, with the details recorded for its type.

    Attributes:
        type: Operator short name
        node_id: Identifier of the node in the flow definition
        name: Node name
        sources: Data sources (ingest operators)
        embeddings: Embeddings produced (embeddings operators)
        chunk_details: Chunking details (chunker operators)
        derivative_store: Index or graph written (vectordb and graph_store operators)
        extraction: Extraction model and observed fact sources (kg_extract operators)
    """

    type: str | None = None
    node_id: str | None = None
    name: str | None = None
    sources: list[DataCardSource] = field(default_factory=list)
    embeddings: list[DataCardEmbedding] = field(default_factory=list)
    chunk_details: DataCardChunkDetails | None = None
    derivative_store: DataCardDerivativeStore | None = None
    extraction: DataCardExtractionDetails | None = None

    @classmethod
    def from_dict(cls, *, data: Any) -> "DataCardOperator":
        """Create an operator entry from a dictionary."""
        if not isinstance(data, dict):
            return cls()
        return cls(
            type=_str_or_none(data.get("type")),
            node_id=_str_or_none(data.get("node_id")),
            name=_str_or_none(data.get("name")),
            sources=[DataCardSource.from_dict(data=item) for item in _dict_items(data.get("sources"))],
            embeddings=[DataCardEmbedding.from_dict(data=item) for item in _dict_items(data.get("embeddings"))],
            chunk_details=DataCardChunkDetails.from_dict(data=data.get("chunk_details")),
            derivative_store=DataCardDerivativeStore.from_dict(data=data.get("derivative_store")),
            extraction=DataCardExtractionDetails.from_dict(data=data.get("extraction")),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert the operator entry to its dictionary representation."""
        return {
            "type": self.type,
            "node_id": self.node_id,
            "name": self.name,
            "sources": [source.to_dict() for source in self.sources],
            "embeddings": [embedding.to_dict() for embedding in self.embeddings],
            "chunk_details": self.chunk_details.to_dict() if self.chunk_details is not None else None,
            "derivative_store": self.derivative_store.to_dict() if self.derivative_store is not None else None,
            "extraction": self.extraction.to_dict() if self.extraction is not None else None,
        }


@dataclass
class DataCardRun:
    """One execution of a job.

    Attributes:
        id: Job run identifier
        executed_at: Start of the run as an RFC 3339 UTC timestamp
        duration: Whole seconds elapsed when the run was last recorded
        operators: Operators of the run, upstream to downstream
    """

    id: str | None = None
    executed_at: str | None = None
    duration: int | None = None
    operators: list[DataCardOperator] = field(default_factory=list)

    @classmethod
    def from_dict(cls, *, data: Any) -> "DataCardRun":
        """Create a run from a dictionary."""
        if not isinstance(data, dict):
            return cls()
        return cls(
            id=_str_or_none(data.get("id")),
            executed_at=_str_or_none(data.get("executed_at")),
            duration=_int_or_none(data.get("duration")),
            operators=[DataCardOperator.from_dict(data=item) for item in _dict_items(data.get("operators"))],
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert the run to its dictionary representation."""
        return {
            "id": self.id,
            "executed_at": self.executed_at,
            "duration": self.duration,
            "operators": [operator.to_dict() for operator in self.operators],
        }


@dataclass
class DataCardJob:
    """A job of a flow, with its document counts and runs.

    Attributes:
        id: Job identifier
        name: Job name; always None for jobs written by this project
        documents: Document counts of the job
        runs: Runs of the job
    """

    id: str | None = None
    name: str | None = None
    documents: DataCardDocuments | None = None
    runs: list[DataCardRun] = field(default_factory=list)

    @classmethod
    def from_dict(cls, *, data: Any) -> "DataCardJob":
        """Create a job from a dictionary."""
        if not isinstance(data, dict):
            return cls()
        return cls(
            id=_str_or_none(data.get("id")),
            name=_str_or_none(data.get("name")),
            documents=DataCardDocuments.from_dict(data=data.get("documents")),
            runs=[DataCardRun.from_dict(data=item) for item in _dict_items(data.get("runs"))],
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert the job to its dictionary representation."""
        return {
            "id": self.id,
            "name": self.name,
            "documents": self.documents.to_dict() if self.documents is not None else None,
            "runs": [run.to_dict() for run in self.runs],
        }


@dataclass
class DataCardFlowDetails:
    """Identity of a flow and its jobs.

    Attributes:
        id: Flow identifier, or the flow name for an inline flow without an ID
        name: Flow name as recorded; refreshed from the flow when read through the API
        jobs: Jobs of the flow
    """

    id: str | None = None
    name: str | None = None
    jobs: list[DataCardJob] = field(default_factory=list)

    @classmethod
    def from_dict(cls, *, data: Any) -> "DataCardFlowDetails":
        """Create flow details from a dictionary; a value that is not a dictionary yields empty details."""
        if not isinstance(data, dict):
            return cls()
        return cls(
            id=_str_or_none(data.get("id")),
            name=_str_or_none(data.get("name")),
            jobs=[DataCardJob.from_dict(data=item) for item in _dict_items(data.get("jobs"))],
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert the flow details to their dictionary representation."""
        return {"id": self.id, "name": self.name, "jobs": [job.to_dict() for job in self.jobs]}


@dataclass
class DataCardFlow:
    """A flow that wrote to the document set.

    Attributes:
        type: Flow type; ``docpipe_flow`` for entries written by this project, and enterprise
            values such as ``ibm_udp_flow`` are preserved when loaded
        details: Identity and jobs of the flow
    """

    type: str | None = None
    details: DataCardFlowDetails = field(default_factory=DataCardFlowDetails)

    @classmethod
    def from_dict(cls, *, data: Any) -> "DataCardFlow":
        """Create a flow from a dictionary."""
        if not isinstance(data, dict):
            return cls()
        return cls(
            type=_str_or_none(data.get("type")),
            details=DataCardFlowDetails.from_dict(data=data.get("details")),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert the flow to its dictionary representation."""
        return {"type": self.type, "details": self.details.to_dict()}


@dataclass
class DataCard:
    """Data card for document set provenance.

    Attributes:
        purpose: Why the document set exists
        summary: Short description of the content
        curator: Who curates the document set
        language: Main language of the content
        collection_criteria: How documents were chosen
        propagate_source_acls: True when source access control was carried into the data, false when it was
            not, and None while unknown. None means no run has been recorded and must be read as protected.
        flows: Flows that wrote to the document set
    """

    purpose: str | None = None
    summary: str | None = None
    curator: DataCardCurator | None = None
    language: str | None = None
    collection_criteria: str | None = None
    propagate_source_acls: bool | None = None
    flows: list[DataCardFlow] = field(default_factory=list)

    @classmethod
    def from_dict(cls, *, data: Any) -> "DataCard":
        """Create a data card from a dictionary.

        A value that is not a dictionary loads as an empty card. Unknown keys are ignored and missing keys
        load as null. A card in the former flat shape (``flow_id``, ``flow_name``, ``job_id``, ``job_run_id``
        and a flat list of operator names) loads as a card with no flows.

        Args:
            data: Dictionary representation of a data card

        Returns:
            DataCard instance
        """
        if not isinstance(data, dict):
            return cls()
        return cls(
            purpose=_str_or_none(data.get("purpose")),
            summary=_str_or_none(data.get("summary")),
            curator=DataCardCurator.from_dict(data=data.get("curator")),
            language=_str_or_none(data.get("language")),
            collection_criteria=_str_or_none(data.get("collection_criteria")),
            propagate_source_acls=_bool_or_none(data.get("propagate_source_acls")),
            flows=[DataCardFlow.from_dict(data=item) for item in _dict_items(data.get("flows"))],
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert the data card to its dictionary representation.

        Returns:
            Dictionary with the documented keys; null values are included
        """
        return {
            "purpose": self.purpose,
            "summary": self.summary,
            "curator": self.curator.to_dict() if self.curator is not None else None,
            "language": self.language,
            "collection_criteria": self.collection_criteria,
            "propagate_source_acls": self.propagate_source_acls,
            "flows": [flow.to_dict() for flow in self.flows],
        }
