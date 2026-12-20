# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Graph store operator: publishes each document's structure and verified knowledge as one graph revision."""

import math
import re
from collections.abc import Mapping
from typing import Any

import pyarrow as pa
from pydantic import ValidationError

from docpipe.core.constants.constants import AttributeDataTypes, DocpipeConstants, ExecutionStatus, Metrics
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.abstract_operator import AbstractOperator, OperatorCategory
from docpipe.core.operators.graph.application.context_scoring import ContextScorer, ResolutionError
from docpipe.core.operators.graph.application.document_reader import InvalidDocumentError, read_document
from docpipe.core.operators.graph.application.publisher import DocumentPublisher
from docpipe.core.operators.graph.domain.arrow_schema import KG_COLUMN_TYPES, SEMANTIC_COLUMNS
from docpipe.core.operators.graph.domain.models import PublishCounts, StageTimers
from docpipe.core.operators.graph.domain.ports.graph_store import GraphLockTimeout, GraphStorePort
from docpipe.core.operators.graph.domain.provider_config import (
    FILE_PROVIDER,
    NEO4J_PROVIDER,
    PROVIDER_CONFIGS,
    FileGraphConfig,
    Neo4jGraphConfig,
)
from docpipe.core.operators.graph.factories.graph_store_factory import (
    EMBEDDING_PROVIDER_CONFIGS,
    NEO4J_INSTALL_HINT,
    create_embedder,
    create_graph_store,
    neo4j_driver_installed,
)
from docpipe.core.operators.operator_utils import OperatorUtils
from docpipe.core.operators.secret_fields import build_provider_secret_fields
from docpipe.core.ports.llm_embedding_port import LLMEmbeddingPort
from docpipe.exceptions.docpipe_exceptions import FlowExecutionFailedException
from docpipe.integrations.secrets.secret_value import SecretValue
from docpipe.types import FlowConfig, OperatorMetadata, OperatorOutputMetadata, TransformResult
from docpipe.utils.infrastructure.exception_sanitizer import format_pydantic_errors, sanitize_exception
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

PROVIDER_KEY = OperatorConstants.Config.PROVIDER
PROVIDER_CONFIG_KEY = OperatorConstants.Config.PROVIDER_CONFIG
CONNECTION_KEY = "connection"
NAMESPACE_KEY = "namespace"
EMBEDDING_PROVIDER_KEY = "embedding_provider"
EMBEDDING_MODEL_KEY = "embedding_model"
EMBEDDING_CONFIG_KEY = "embedding_provider_config"
MERGE_ABOVE_KEY = "merge_above"

DEFAULT_PROVIDER = NEO4J_PROVIDER
DEFAULT_MERGE_ABOVE = 0.88
CONNECTION_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")

# Counters that start at zero in the metadata of every run.
_COUNTERS = (
    "documents_written",
    "documents_replaced",
    "chunks_written",
    "sections_written",
    "entities_created",
    "entities_merged",
    "facts_written",
    "flagged_facts",
    "alias_conflicts",
    "resolution_ambiguities",
    "documents_deleted",
)
_TIMERS = ("lexical_seconds", "resolution_seconds", "persistence_seconds")
# Failures whose text we wrote ourselves and that never quote connection values.
_SAFE_FAILURES = (InvalidDocumentError, ResolutionError, GraphLockTimeout)


class GraphStoreOperator(AbstractOperator):
    """Store each input document as one source-grounded graph revision in Neo4j or a local file.

    The input table is returned unchanged. A document that fails to publish keeps its previous revision.
    """

    short_name: str = OperatorConstants.Operators.GRAPH_STORE
    category: OperatorCategory = OperatorCategory.Storage
    owner = DocpipeConstants.OWNER_DOCPIPE

    def __init__(self, config: FlowConfig) -> None:
        super().__init__(config)
        self.provider: str = config.get(PROVIDER_KEY, DEFAULT_PROVIDER)
        self.connection: str | None = config.get(CONNECTION_KEY)
        self.namespace: str | None = config.get(NAMESPACE_KEY)
        self.provider_config: dict[str, Any] = config.get(PROVIDER_CONFIG_KEY) or {}
        self.embedding_provider: str | None = config.get(EMBEDDING_PROVIDER_KEY)
        self.embedding_model: str | None = config.get(EMBEDDING_MODEL_KEY)
        self.embedding_provider_config: dict[str, Any] = config.get(EMBEDDING_CONFIG_KEY) or {}
        self.merge_above: float = config.get(MERGE_ABOVE_KEY, DEFAULT_MERGE_ABOVE)
        self._store: GraphStorePort | None = None

    @staticmethod
    def get_required_features() -> list[str]:
        """Return the columns every input needs."""
        return [OperatorConstants.Columns.ID, OperatorConstants.Columns.CHUNKED_CONTENT]

    @staticmethod
    def get_static_required_features() -> list[str]:
        """Return the columns every input needs, without an instance."""
        return [OperatorConstants.Columns.ID, OperatorConstants.Columns.CHUNKED_CONTENT]

    @staticmethod
    def get_metadata() -> OperatorMetadata:
        """Return the operator metadata for listing and validation."""
        return {
            "short_name": OperatorConstants.Operators.GRAPH_STORE,
            "description": (
                "Store each document's structure and verified facts as one graph revision in Neo4j or a local file. "
                "Resolves entities across documents of the namespace and passes the input table through unchanged."
            ),
            "category": OperatorCategory.Storage.value,
            "owner": DocpipeConstants.OWNER_DOCPIPE,
            OperatorConstants.Misc.LABEL: "Graph Store",
            OperatorConstants.Misc.IS_OPERATOR_AVAILABLE: GraphStoreOperator.is_available(),
            "secret_fields": [],
            "secret_fields_by_provider": GraphStoreOperator._secret_fields_by_provider(),
            # The sink adds no columns: every input column, including the KG columns, passes through.
            OperatorConstants.Config.FEATURES: {},
            OperatorConstants.Config.ATTRIBUTES: {
                PROVIDER_KEY: {
                    OperatorConstants.Misc.NAME: "Graph Backend",
                    OperatorConstants.Config.DESCRIPTION: "Graph backend: neo4j or file (a local DuckDB file).",
                    OperatorConstants.Config.REQUIRED: False,
                    OperatorConstants.Config.DEFAULT: DEFAULT_PROVIDER,
                    OperatorConstants.Config.VALID_VALUES: list(PROVIDER_CONFIGS),
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.STRING,
                },
                CONNECTION_KEY: {
                    OperatorConstants.Misc.NAME: "Connection",
                    OperatorConstants.Config.DESCRIPTION: (
                        "Optional non-secret label of the server connection that readers use for this graph. "
                        "The writer uses provider_config. Letters, digits, '.', '_' and '-'; at most 64 characters."
                    ),
                    OperatorConstants.Config.REQUIRED: False,
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.STRING,
                },
                NAMESPACE_KEY: {
                    OperatorConstants.Misc.NAME: "Namespace",
                    OperatorConstants.Config.DESCRIPTION: (
                        "Graph namespace of the library. Non-empty and without ':'. Each library uses its own."
                    ),
                    OperatorConstants.Config.REQUIRED: True,
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.STRING,
                },
                PROVIDER_CONFIG_KEY: {
                    OperatorConstants.Misc.NAME: "Connection Settings",
                    OperatorConstants.Config.DESCRIPTION: "Connection settings of the selected backend.",
                    OperatorConstants.Config.REQUIRED: True,
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.JSON,
                    OperatorConstants.Config.PROVIDERS: {
                        name: OperatorUtils.model_schema_to_docpipe(schema=schema.model_json_schema())
                        for name, schema in PROVIDER_CONFIGS.items()
                    },
                },
                EMBEDDING_PROVIDER_KEY: {
                    OperatorConstants.Misc.NAME: "Embedding Provider",
                    OperatorConstants.Config.DESCRIPTION: (
                        "Provider that embeds quoted context for entity resolution. "
                        "Required when the input carries the KG columns."
                    ),
                    OperatorConstants.Config.REQUIRED: False,
                    OperatorConstants.Config.VALID_VALUES: list(EMBEDDING_PROVIDER_CONFIGS),
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.STRING,
                },
                EMBEDDING_MODEL_KEY: {
                    OperatorConstants.Misc.NAME: "Embedding Model",
                    OperatorConstants.Config.DESCRIPTION: "Model of the embedding provider. Required with the provider.",
                    OperatorConstants.Config.REQUIRED: False,
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.STRING,
                },
                EMBEDDING_CONFIG_KEY: {
                    OperatorConstants.Misc.NAME: "Embedding Settings",
                    OperatorConstants.Config.DESCRIPTION: "Provider-specific settings of the embedding provider.",
                    OperatorConstants.Config.REQUIRED: False,
                    OperatorConstants.Config.DEFAULT: {},
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.JSON,
                    OperatorConstants.Config.PROVIDERS: {
                        name: OperatorUtils.model_schema_to_docpipe(schema=schema.model_json_schema())
                        for name, schema in EMBEDDING_PROVIDER_CONFIGS.items()
                    },
                },
                MERGE_ABOVE_KEY: {
                    OperatorConstants.Misc.NAME: "Merge Threshold",
                    OperatorConstants.Config.DESCRIPTION: (
                        "Cosine similarity of quoted context at which one same-name candidate is merged."
                    ),
                    OperatorConstants.Config.REQUIRED: False,
                    OperatorConstants.Config.DEFAULT: DEFAULT_MERGE_ABOVE,
                    OperatorConstants.Filtering.MIN_VALUE: 0,
                    OperatorConstants.Filtering.MAX_VALUE: 1,
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.FLOAT,
                },
            },
        }

    @staticmethod
    def card_identity(*, config: Mapping[str, Any]) -> dict[str, str | None]:
        """Return the only facts of a node that a data card may record: backend, connection label and namespace."""
        return {
            "name": config.get(PROVIDER_KEY, DEFAULT_PROVIDER),
            CONNECTION_KEY: config.get(CONNECTION_KEY),
            "path": config.get(NAMESPACE_KEY),
        }

    def validate(self, *, errors: list[str], warnings: list[str], available_features: list[str]) -> None:
        """Check the node configuration against the columns that reach it."""
        super().validate(errors=errors, warnings=warnings, available_features=available_features)
        self._validate_namespace(errors=errors)
        self._validate_connection_label(errors=errors)
        self._validate_provider(errors=errors)
        if not self._valid_threshold(self.merge_above):
            errors.append(f"{MERGE_ABOVE_KEY} must be a number from 0 to 1")
        present = [column for column in SEMANTIC_COLUMNS if column in available_features]
        if 0 < len(present) < len(SEMANTIC_COLUMNS):
            missing = ", ".join(column for column in SEMANTIC_COLUMNS if column not in present)
            errors.append(f"Knowledge-graph input is incomplete; missing columns: {missing}")
        self._validate_embedding(errors=errors, semantic=len(present) == len(SEMANTIC_COLUMNS))

    def transform(self, table: pa.Table) -> TransformResult:
        """Publish every row as one graph revision and return the input table unchanged."""
        metadata = self._new_metadata(total_docs=table.num_rows)
        timers = StageTimers()
        try:
            self._remove_deleted_documents(metadata=metadata)
            if table.num_rows > 0:
                self._publish_rows(table=table, metadata=metadata, timers=timers)
            return [table], metadata
        finally:
            for name in _TIMERS:
                metadata[name] = round(getattr(timers, name), 3)
            self._close_store()

    @staticmethod
    def _secret_fields_by_provider() -> dict[str, dict[str, list[str]]]:
        """Return the secret fields of the graph and embedding providers."""
        graph = build_provider_secret_fields(
            selector=PROVIDER_KEY,
            prefix=PROVIDER_CONFIG_KEY,
            classes={NEO4J_PROVIDER: Neo4jGraphConfig, FILE_PROVIDER: FileGraphConfig},
        )
        embedding = build_provider_secret_fields(
            selector=EMBEDDING_PROVIDER_KEY, prefix=EMBEDDING_CONFIG_KEY, classes=EMBEDDING_PROVIDER_CONFIGS
        )
        return {**graph, **embedding}

    @staticmethod
    def _valid_threshold(value: Any) -> bool:
        """Tell whether a value is a finite number from 0 to 1."""
        return (
            isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value) and 0 <= value <= 1
        )

    @staticmethod
    def _without_secrets(*, settings: Mapping[str, Any]) -> dict[str, Any]:
        """Replace resolved secrets by a stand-in, so the schemas can check a value without revealing it."""
        return {key: "***" if isinstance(value, SecretValue) else value for key, value in settings.items()}

    @staticmethod
    def _new_metadata(*, total_docs: int) -> OperatorOutputMetadata:
        """Return base metadata with zeroed counters and timers."""
        metadata = GraphStoreOperator.create_base_metadata(total_docs_count=total_docs)
        metadata.update(dict.fromkeys(_COUNTERS, 0))
        metadata.update(dict.fromkeys(_TIMERS, 0.0))
        return metadata

    @staticmethod
    def _add_counts(*, metadata: OperatorOutputMetadata, counts: PublishCounts) -> None:
        """Add the counts of one committed document to the metadata."""
        metadata[Metrics.External.PROCESSED_DOCS] += 1
        metadata["documents_written"] += 1
        metadata["documents_replaced"] += counts.replaced
        metadata["chunks_written"] += counts.chunks
        metadata["sections_written"] += counts.sections
        metadata["entities_created"] += counts.entities_created
        metadata["entities_merged"] += counts.entities_merged
        metadata["facts_written"] += counts.facts
        metadata["flagged_facts"] += counts.flagged_facts
        metadata["alias_conflicts"] += counts.alias_conflicts
        metadata["resolution_ambiguities"] += counts.resolution_ambiguities

    def _validate_namespace(self, *, errors: list[str]) -> None:
        """Require a non-empty namespace without a colon."""
        if not isinstance(self.namespace, str) or not self.namespace.strip() or ":" in self.namespace:
            errors.append(f"{NAMESPACE_KEY} must be a non-empty string without ':'")

    def _validate_connection_label(self, *, errors: list[str]) -> None:
        """Require the optional connection label to match its pattern."""
        # The rejected value is never echoed: a mistyped label can be a URI or a secret reference.
        if self.connection is not None and not (
            isinstance(self.connection, str) and CONNECTION_PATTERN.fullmatch(self.connection)
        ):
            errors.append(
                f"{CONNECTION_KEY} must be a label of letters, digits, '.', '_' and '-', starting with a letter or "
                "digit, at most 64 characters"
            )

    def _validate_provider(self, *, errors: list[str]) -> None:
        """Check the provider name, driver and `provider_config`."""
        schema = PROVIDER_CONFIGS.get(self.provider)
        if schema is None:
            errors.append(f"{PROVIDER_KEY} must be one of: {', '.join(PROVIDER_CONFIGS)}")
            return
        if self.provider == NEO4J_PROVIDER and not neo4j_driver_installed():
            errors.append(NEO4J_INSTALL_HINT)
        try:
            schema.model_validate(self._without_secrets(settings=self.provider_config))
        except ValidationError as exc:
            errors.extend(format_pydantic_errors(exc=exc, prefix=PROVIDER_CONFIG_KEY))

    def _validate_embedding(self, *, errors: list[str], semantic: bool) -> None:
        """Require the embedding settings when the input has KG columns or they are set."""
        configured = self.embedding_provider is not None or self.embedding_model is not None
        if not (semantic or configured):
            return
        if self.embedding_provider not in EMBEDDING_PROVIDER_CONFIGS:
            errors.append(f"{EMBEDDING_PROVIDER_KEY} must be one of: {', '.join(EMBEDDING_PROVIDER_CONFIGS)}")
            return
        if not self.embedding_model:
            errors.append(f"{EMBEDDING_MODEL_KEY} is required")
        try:
            EMBEDDING_PROVIDER_CONFIGS[self.embedding_provider].model_validate(
                self._without_secrets(settings=self.embedding_provider_config)
            )
        except ValidationError as exc:
            errors.extend(format_pydantic_errors(exc=exc, prefix=EMBEDDING_CONFIG_KEY))

    def _remove_deleted_documents(self, *, metadata: OperatorOutputMetadata) -> None:
        """Remove the documents the source no longer has, before any input row is looked at.

        A failure reverts every soft-delete mark of the job and fails the run, as the vector store does.
        """
        job_id = self.job_id
        if not job_id:
            return
        try:
            from docpipe.core.incremental_metadata import get_incremental_update_service

            deleted_ids = get_incremental_update_service().get_soft_deleted_doc_ids(job_id=job_id)
            if not deleted_ids:
                return
            publisher = DocumentPublisher(
                store=self._open_store(), scorer=ContextScorer(embedder=None, merge_above=self.merge_above)
            )
            metadata["documents_deleted"] += sum(publisher.delete(document_id=doc_id) for doc_id in sorted(deleted_ids))
        except Exception as exc:
            safe_error = self._failure_reason(exc=exc)
            logger.error(
                "Failed to remove soft-deleted documents from the graph: %s",
                safe_error,
                extra=self.common_log_arguments,
            )
            self._unmark_soft_deleted(job_id=job_id)
            msg = f"Failed to remove soft-deleted documents from the graph: {safe_error}"
            raise FlowExecutionFailedException(msg) from None

    def _unmark_soft_deleted(self, *, job_id: str) -> None:
        """Revert every soft-delete mark of the job after a failed cleanup."""
        try:
            from docpipe.core.incremental_metadata import get_incremental_update_service

            get_incremental_update_service().unmark_soft_deleted_docs(job_id=job_id)
        except Exception as exc:
            logger.error(
                "Failed to unmark soft-deleted documents during rollback: %s",
                self._failure_reason(exc=exc),
                extra=self.common_log_arguments,
            )

    def _publish_rows(self, *, table: pa.Table, metadata: OperatorOutputMetadata, timers: StageTimers) -> None:
        """Publish each row, record failures and set the node status."""
        present = [column for column in SEMANTIC_COLUMNS if column in table.column_names]
        invalid_types = [
            name
            for name, expected in KG_COLUMN_TYPES.items()
            if name in table.column_names and table.schema.field(name).type != expected
        ]
        semantic = bool(present)
        if present and len(present) != len(SEMANTIC_COLUMNS):
            schema_error = "Only some of the knowledge-graph columns are present"
        elif invalid_types:
            schema_error = f"Unexpected Arrow type for: {', '.join(invalid_types)}"
        else:
            schema_error = None

        publisher = None
        for row in table.to_pylist():
            doc_id = str(row.get(OperatorConstants.Columns.ID) or "")
            doc_name = str(row.get(OperatorConstants.Columns.NAME) or doc_id)
            if schema_error is not None:
                self.record_failed_document(metadata=metadata, doc_id=doc_id, doc_name=doc_name, reason=schema_error)
                continue
            if publisher is None:
                publisher = DocumentPublisher(
                    store=self._open_store(),
                    scorer=ContextScorer(
                        embedder=self._open_embedder() if semantic else None, merge_above=self.merge_above
                    ),
                )
            try:
                counts = publisher.publish(document=read_document(row=row, semantic=semantic), timers=timers)
            except Exception as exc:
                reason = self._failure_reason(exc=exc)
                self.record_failed_document(metadata=metadata, doc_id=doc_id, doc_name=doc_name, reason=reason)
                continue
            self._add_counts(metadata=metadata, counts=counts)

        failed = metadata[Metrics.External.FAILED_DOCS_COUNT]
        status = ExecutionStatus.COMPLETED_WITH_ERRORS if failed else ExecutionStatus.COMPLETED
        metadata[Metrics.External.NODE_STATUS] = status.value

    def _open_store(self) -> GraphStorePort:
        """Open the graph store on first use."""
        if self._store is None:
            try:
                self._store = create_graph_store(
                    provider=self.provider, provider_config=self.provider_config, namespace=str(self.namespace)
                )
            except Exception as exc:
                msg = f"Cannot open the graph store: {self._failure_reason(exc=exc)}"
                raise FlowExecutionFailedException(msg) from None
        return self._store

    def _open_embedder(self) -> LLMEmbeddingPort:
        """Build the embedding adapter for entity resolution."""
        try:
            return create_embedder(
                provider=str(self.embedding_provider),
                model=str(self.embedding_model),
                provider_config=self.embedding_provider_config,
            )
        except Exception as exc:
            msg = f"Cannot open the embedding provider: {self._failure_reason(exc=exc)}"
            raise FlowExecutionFailedException(msg) from None

    def _close_store(self) -> None:
        """Close the store if it was opened."""
        if self._store is None:
            return
        try:
            self._store.close()
        except Exception as exc:
            logger.warning(
                "Failed to close the graph store: %s", self._failure_reason(exc=exc), extra=self.common_log_arguments
            )
        self._store = None

    def _failure_reason(self, *, exc: BaseException) -> str:
        """Return text for a failure that is safe to store and log."""
        if isinstance(exc, _SAFE_FAILURES):
            return str(exc)
        return sanitize_exception(exc=exc, config_key=f"{self.short_name}.{PROVIDER_CONFIG_KEY}")
