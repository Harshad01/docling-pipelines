# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Knowledge-graph extraction operator: document chunks in, source-backed entities, facts and aliases out.

The operator reads no graph and keeps no state between runs. `graph_store` owns the graph.
"""

import os
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa

from docpipe.core.adapters.llm_adapter_factory import LLMAdapterFactory
from docpipe.core.constants.constants import AttributeDataTypes, DocpipeConstants, ExecutionStatus, Metrics
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.job_management.adapters.config import get_default_factory
from docpipe.core.job_management.domain.models.node_stats import NodeMetadataItem
from docpipe.core.models.session_info import get_session_info
from docpipe.core.operators.abstract_operator import AbstractOperator, OperatorCategory
from docpipe.core.operators.extract.kg.application.arrow_output import with_kg_columns
from docpipe.core.operators.extract.kg.application.document_extractor import DocumentExtractor, ExtractionSettings
from docpipe.core.operators.extract.kg.application.document_input import InvalidDocumentError, read_document
from docpipe.core.operators.extract.kg.application.model_calls import ModelCaller
from docpipe.core.operators.extract.kg.application.prompts import prompt_versions
from docpipe.core.operators.extract.kg.domain.results import DocumentResult
from docpipe.core.operators.graph.domain.arrow_schema import (
    ALIASES_COLUMN,
    CARD_COLUMN,
    CHUNK_STATUS_COLUMN,
    ENTITIES_COLUMN,
    FACTS_COLUMN,
)
from docpipe.core.operators.operator_utils import OperatorUtils
from docpipe.core.operators.secret_fields import build_provider_secret_fields
from docpipe.core.operators.shared.llm_provider_config import LLMProviderConfig, WatsonxProviderConfig
from docpipe.core.ports.document_class_provider import DocumentClassProvider, get_default_document_class_provider
from docpipe.core.ports.llm_inference_port import LLMInferencePort
from docpipe.exceptions.docpipe_exceptions import FlowExecutionFailedException
from docpipe.types import FlowConfig, OperatorMetadata, OperatorOutputMetadata, TransformResult
from docpipe.utils.infrastructure.exception_sanitizer import sanitize_exception
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

PROVIDER_KEY = OperatorConstants.Config.PROVIDER
MODEL_NAME_KEY = OperatorConstants.Config.MODEL_NAME
PROVIDER_CONFIG_KEY = OperatorConstants.Config.PROVIDER_CONFIG
CHUNKS_COLUMN_KEY = "chunks_column"
ENTITIES_COLUMN_KEY = "entities_column"
DOCUMENT_TYPE_COLUMN_KEY = "document_type_column"
CONTEXT_CHARS_KEY = "context_chars"
MAX_OUTPUT_TOKENS_KEY = "max_output_tokens"
TEMPERATURE_KEY = "temperature"
BATCH_CHARS_KEY = "batch_chars"

DEFAULT_CHUNKS_COLUMN = OperatorConstants.Columns.CHUNKED_CONTENT
DEFAULT_ENTITIES_COLUMN = OperatorConstants.Misc.ENTITIES
DEFAULT_DOCUMENT_TYPE_COLUMN = OperatorConstants.Columns.DOCUMENT_TYPE
DEFAULT_CONTEXT_CHARS = 300
DEFAULT_MAX_OUTPUT_TOKENS = 2048
DEFAULT_TEMPERATURE = 0
DEFAULT_BATCH_CHARS = 8000

SUPPORTED_PROVIDERS = ("litellm", "watsonx")
PROVIDER_CONFIG_CLASSES = {"litellm": LLMProviderConfig, "watsonx": WatsonxProviderConfig}

# Every setting of this operator has a plain name; the `kg_` prefix is reserved, so a key with it is a misspelling.
UNKNOWN_OPTION_PREFIX = "kg_"

# Settings of earlier designs that this operator deliberately does not have.
UNSUPPORTED_SETTINGS = {
    "mode": "extraction sources compose without a mode",
    "from_entities": "upstream entities are hints only",
    "schema_path": "a classified document type supplies its schema",
    "template": "template extraction is not available in this release",
    "templates": "template extraction is not available in this release",
    "docling_graph": "template extraction is not available in this release",
    "graph": "graph access belongs to graph_store",
    "graph_connection": "graph access belongs to graph_store",
    "connection": "graph access belongs to graph_store",
    "skip_known_chunks": "every arriving document is extracted in full",
    "max_chunk_failures": "failures are not remembered between runs",
    "max_retries": "failures are not remembered between runs",
    "retries": "failures are not remembered between runs",
    "nli": "extracted claims are checked by code only",
    "pair_gap": "pair-gap extraction is not available",
    "repair_model": "failed value checks are flagged, not repaired",
    "estimate_only": "estimates are not available",
    "caption_model": "captions are not available",
}

_KG_FEATURES = {
    ENTITIES_COLUMN: "Admitted entities of the document with their quotes and party roles",
    FACTS_COLUMN: "Facts with their roles, literal values, quotes and accepted or flagged disposition",
    ALIASES_COLUMN: "Short names the document defines for its entities",
    CHUNK_STATUS_COLUMN: "One outcome per chunk: extracted, empty or failed, with the reason",
    CARD_COLUMN: "Generated card of the document, built only from accepted facts",
}
_COUNTERS = (
    "accepted_facts",
    "flagged_facts",
    "entity_anchored_facts",
    "document_anchored_facts",
    "admitted_names",
    "rejected_names",
    "alias_conflicts",
    "ambiguous_table_rows",
    "entries_left_out",
    "chunks_extracted",
    "chunks_empty",
    "chunks_failed",
)
_PROGRESS_UPDATE_INTERVAL_SECONDS = 5.0


@dataclass
class _ProgressState:
    """Bounded scalar counters for periodic live job-stats updates."""

    chunks_total: int
    chunks_attempted: int = 0
    accepted_facts: int = 0
    last_written_at: float | None = None


class KGExtractOperator(AbstractOperator):
    """Extract source-backed entities, facts and scoped aliases from the chunks of every arriving document.

    The input table is returned with five added KG columns. A document with a failed chunk is recorded as failed
    and keeps its failed outcomes, so `graph_store` leaves its previous revision untouched.
    """

    short_name: str = OperatorConstants.Operators.KG_EXTRACT
    category: OperatorCategory = OperatorCategory.Extract
    owner = DocpipeConstants.OWNER_DOCPIPE

    def __init__(
        self,
        *,
        config: FlowConfig,
        inference_port: LLMInferencePort | None = None,
        document_class_provider: DocumentClassProvider | None = None,
    ) -> None:
        super().__init__(config)
        self.config = config
        self.provider: Any = config.get(PROVIDER_KEY)
        self.model_name: Any = config.get(MODEL_NAME_KEY)
        self.provider_config: Any = {} if config.get(PROVIDER_CONFIG_KEY) is None else config[PROVIDER_CONFIG_KEY]
        self.chunks_column: Any = config.get(CHUNKS_COLUMN_KEY, DEFAULT_CHUNKS_COLUMN)
        self.entities_column: Any = config.get(ENTITIES_COLUMN_KEY, DEFAULT_ENTITIES_COLUMN)
        self.document_type_column: Any = config.get(DOCUMENT_TYPE_COLUMN_KEY, DEFAULT_DOCUMENT_TYPE_COLUMN)
        self.context_chars: Any = config.get(CONTEXT_CHARS_KEY, DEFAULT_CONTEXT_CHARS)
        self.max_output_tokens: Any = config.get(MAX_OUTPUT_TOKENS_KEY, DEFAULT_MAX_OUTPUT_TOKENS)
        self.temperature: Any = config.get(TEMPERATURE_KEY, DEFAULT_TEMPERATURE)
        self.batch_chars: Any = config.get(BATCH_CHARS_KEY, DEFAULT_BATCH_CHARS)
        self._inference_port = inference_port
        self._document_class_provider = document_class_provider or get_default_document_class_provider()

    @staticmethod
    def get_required_features() -> list[str]:
        """Return the columns every input needs, with the default chunks column name.

        shortcut: discovery calls this on the class, so it cannot read a configured chunks column. `validate` checks
        the configured column. Upgrade when discovery can instantiate operators.
        """
        return [OperatorConstants.Columns.ID, DEFAULT_CHUNKS_COLUMN]

    @staticmethod
    def get_static_required_features() -> list[str]:
        """Return the columns every input needs whatever the configured chunks column is."""
        return [OperatorConstants.Columns.ID]

    @staticmethod
    def get_metadata() -> OperatorMetadata:
        """Return the operator metadata for listing and validation."""
        return {
            "short_name": OperatorConstants.Operators.KG_EXTRACT,
            "description": (
                "Extract source-backed entities, facts and document-scoped aliases from document chunks with an LLM "
                "and native Docling structure. Checks every quote and every number or date in code. Reads and writes "
                "no graph."
            ),
            "category": OperatorCategory.Extract.value,
            "owner": DocpipeConstants.OWNER_DOCPIPE,
            OperatorConstants.Misc.LABEL: "Knowledge Extraction",
            OperatorConstants.Misc.IS_OPERATOR_AVAILABLE: KGExtractOperator.is_available(),
            "secret_fields": [],
            "secret_fields_by_provider": build_provider_secret_fields(
                selector=PROVIDER_KEY, prefix=PROVIDER_CONFIG_KEY, classes=PROVIDER_CONFIG_CLASSES
            ),
            OperatorConstants.Config.FEATURES: {
                name: {
                    OperatorConstants.Misc.NAME: name,
                    OperatorConstants.Config.DESCRIPTION: description,
                    OperatorConstants.Config.AVAILABLE_FOR_FILTER: False,
                    OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB: False,
                    OperatorConstants.Misc.TYPE: OperatorConstants.Types.TYPE_JSON,
                    OperatorConstants.Misc.TAGS: [],
                }
                for name, description in _KG_FEATURES.items()
            },
            OperatorConstants.Config.ATTRIBUTES: {
                PROVIDER_KEY: {
                    OperatorConstants.Misc.NAME: "Provider",
                    OperatorConstants.Config.DESCRIPTION: "Inference provider: litellm or watsonx.",
                    OperatorConstants.Config.REQUIRED: True,
                    OperatorConstants.Config.VALID_VALUES: list(SUPPORTED_PROVIDERS),
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.STRING,
                },
                MODEL_NAME_KEY: {
                    OperatorConstants.Misc.NAME: "Model",
                    OperatorConstants.Config.DESCRIPTION: "Model identifier of the provider.",
                    OperatorConstants.Config.REQUIRED: True,
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.STRING,
                },
                PROVIDER_CONFIG_KEY: {
                    OperatorConstants.Misc.NAME: "Provider Configuration",
                    OperatorConstants.Config.DESCRIPTION: "Connection settings of the provider. Credentials may be secret references.",
                    OperatorConstants.Config.REQUIRED: False,
                    OperatorConstants.Config.DEFAULT: {},
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.JSON,
                    OperatorConstants.Config.PROVIDERS: {
                        name: OperatorUtils.model_schema_to_docpipe(schema=config_class.model_json_schema())
                        for name, config_class in PROVIDER_CONFIG_CLASSES.items()
                    },
                },
                CHUNKS_COLUMN_KEY: _column_attribute(
                    name="Chunks Column", default=DEFAULT_CHUNKS_COLUMN, what="Column holding the chunk records."
                ),
                ENTITIES_COLUMN_KEY: _column_attribute(
                    name="Entities Column",
                    default=DEFAULT_ENTITIES_COLUMN,
                    what="Column of upstream entities, used as hints. A missing column means no hints.",
                ),
                DOCUMENT_TYPE_COLUMN_KEY: _column_attribute(
                    name="Document Type Column",
                    default=DEFAULT_DOCUMENT_TYPE_COLUMN,
                    what="Column of the classified document type. A missing or null value means open extraction.",
                ),
                CONTEXT_CHARS_KEY: {
                    OperatorConstants.Misc.NAME: "Context Characters",
                    OperatorConstants.Config.DESCRIPTION: "Characters of the previous chunk shown as context. Never quotable.",
                    OperatorConstants.Config.REQUIRED: False,
                    OperatorConstants.Config.DEFAULT: DEFAULT_CONTEXT_CHARS,
                    OperatorConstants.Filtering.MIN_VALUE: 0,
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.INTEGER,
                },
                MAX_OUTPUT_TOKENS_KEY: {
                    OperatorConstants.Misc.NAME: "Max Output Tokens",
                    OperatorConstants.Config.DESCRIPTION: "Output token limit of each extraction call.",
                    OperatorConstants.Config.REQUIRED: False,
                    OperatorConstants.Config.DEFAULT: DEFAULT_MAX_OUTPUT_TOKENS,
                    OperatorConstants.Filtering.MIN_VALUE: 1,
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.INTEGER,
                },
                TEMPERATURE_KEY: {
                    OperatorConstants.Misc.NAME: "Temperature",
                    OperatorConstants.Config.DESCRIPTION: "Sampling temperature of every call.",
                    OperatorConstants.Config.REQUIRED: False,
                    OperatorConstants.Config.DEFAULT: DEFAULT_TEMPERATURE,
                    OperatorConstants.Filtering.MIN_VALUE: 0,
                    OperatorConstants.Filtering.MAX_VALUE: 1,
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.FLOAT,
                },
                BATCH_CHARS_KEY: {
                    OperatorConstants.Misc.NAME: "Batch Characters",
                    OperatorConstants.Config.DESCRIPTION: (
                        "Target characters of chunk text per extraction call. A longer chunk is sent alone, never truncated."
                    ),
                    OperatorConstants.Config.REQUIRED: False,
                    OperatorConstants.Config.DEFAULT: DEFAULT_BATCH_CHARS,
                    OperatorConstants.Filtering.MIN_VALUE: 1,
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.INTEGER,
                },
            },
        }

    # The base signature is positional; every framework caller passes keywords, as the design requires here.
    def validate(  # type: ignore[override]
        self, *, errors: list[str], warnings: list[str], available_features: list[str]
    ) -> None:
        """Check the settings and the input columns, both at flow validation and before execution."""
        errors.extend(self._setting_errors())
        required = [OperatorConstants.Columns.ID, self.chunks_column] if isinstance(self.chunks_column, str) else []
        # Same call as AbstractOperator.validate, which passes the plain list the validator collects.
        OperatorUtils.validate_columns(available_features, required, self.short_name, errors)  # type: ignore[arg-type]

    def transform(self, table: pa.Table) -> TransformResult:
        """Extract every row and return the table with the KG columns replaced."""
        problems = self._setting_errors()
        if problems:
            msg = f"Invalid {self.short_name} settings: {'; '.join(problems)}"
            raise FlowExecutionFailedException(msg)
        metadata = self._new_metadata(total_docs=table.num_rows)
        rows = table.to_pylist()
        row_chunk_counts = [self._count_row_chunks(row=row, chunks_column=self.chunks_column) for row in rows]
        progress = _ProgressState(chunks_total=sum(row_chunk_counts))
        if progress.chunks_total > 0:
            self._write_live_progress(progress=progress, force=True)
        extractor = self._open_extractor() if rows else None
        results = [
            self._extract_row(
                row=row,
                row_chunk_count=chunk_count,
                extractor=extractor,
                metadata=metadata,
                progress=progress,
            )
            for row, chunk_count in zip(rows, row_chunk_counts, strict=True)
        ]
        status = (
            ExecutionStatus.COMPLETED_WITH_ERRORS
            if metadata[Metrics.External.FAILED_DOCS_COUNT]
            else ExecutionStatus.COMPLETED
        )
        metadata[Metrics.External.NODE_STATUS] = status.value
        if progress.chunks_total > 0 or progress.accepted_facts > 0:
            metadata[OperatorConstants.Metadata.KG_PROGRESS] = {
                OperatorConstants.Metadata.KG_CHUNKS_TOTAL: progress.chunks_total,
                OperatorConstants.Metadata.KG_CHUNKS_ATTEMPTED: progress.chunks_attempted,
                OperatorConstants.Metadata.KG_ACCEPTED_FACTS: progress.accepted_facts,
            }
        report = metadata["kg_extraction"]
        for name in ("sources", "calls", "name_rejection_reasons"):
            report[name] = dict(report[name])
        report["timings_seconds"] = {name: round(seconds, 3) for name, seconds in report["timings_seconds"].items()}
        return [with_kg_columns(table=table, results=results)], metadata

    @staticmethod
    def _new_metadata(*, total_docs: int) -> OperatorOutputMetadata:
        """Return base metadata with the zeroed extraction counters."""
        metadata = KGExtractOperator.create_base_metadata(total_docs_count=total_docs)
        metadata["kg_extraction"] = {
            **dict.fromkeys(_COUNTERS, 0),
            "sources": Counter(),
            "name_rejection_reasons": Counter(),
            "warnings": [],
            "calls": Counter(),
            "timings_seconds": Counter(),
            "prompt_versions": prompt_versions(),
        }
        return metadata

    def _setting_errors(self) -> list[str]:
        """Return a message for every invalid or unsupported setting."""
        errors = [
            f"{key} is not supported: {reason}" for key, reason in UNSUPPORTED_SETTINGS.items() if key in self.config
        ]
        errors.extend(
            f"{key} is not a {self.short_name} setting"
            for key in self.config
            if isinstance(key, str) and key.startswith(UNKNOWN_OPTION_PREFIX)
        )
        if self.provider not in SUPPORTED_PROVIDERS:
            errors.append(f"{PROVIDER_KEY} must be one of: {', '.join(SUPPORTED_PROVIDERS)}")
        if not isinstance(self.model_name, str) or not self.model_name.strip():
            errors.append(f"{MODEL_NAME_KEY} must be a non-empty string")
        if not isinstance(self.provider_config, dict):
            errors.append(f"{PROVIDER_CONFIG_KEY} must be an object")
        errors.extend(
            f"{key} must be a non-empty string"
            for key, value in (
                (CHUNKS_COLUMN_KEY, self.chunks_column),
                (ENTITIES_COLUMN_KEY, self.entities_column),
                (DOCUMENT_TYPE_COLUMN_KEY, self.document_type_column),
            )
            if not isinstance(value, str) or not value.strip()
        )
        errors.extend(
            f"{key} must be an integer {bound}"
            for key, value, minimum, bound in (
                (CONTEXT_CHARS_KEY, self.context_chars, 0, "of 0 or more"),
                (MAX_OUTPUT_TOKENS_KEY, self.max_output_tokens, 1, "above 0"),
                (BATCH_CHARS_KEY, self.batch_chars, 1, "above 0"),
            )
            if isinstance(value, bool) or not isinstance(value, int) or value < minimum
        )
        if not self._valid_temperature(self.temperature):
            errors.append(f"{TEMPERATURE_KEY} must be a number from 0 to 1")
        return errors

    @staticmethod
    def _valid_temperature(value: Any) -> bool:
        """Tell whether a value is a number from 0 to 1. The range test also rejects NaN and infinity."""
        return isinstance(value, int | float) and not isinstance(value, bool) and 0 <= value <= 1

    def _open_extractor(self) -> DocumentExtractor:
        """Build the extractor on first use, with the inference port of the configured provider."""
        port = self._inference_port
        if port is None:
            try:
                port = LLMAdapterFactory.create_inference_adapter(
                    provider=self.provider, model_id=self.model_name, provider_config=self.provider_config
                )
            except Exception as exc:
                msg = f"Cannot open the {self.provider} inference provider: {self._failure_reason(exc=exc)}"
                raise FlowExecutionFailedException(msg) from None
        return DocumentExtractor(
            model=ModelCaller(port=port, temperature=float(self.temperature), max_output_tokens=self.max_output_tokens),
            class_provider=self._document_class_provider,
            settings=ExtractionSettings(context_chars=self.context_chars, batch_chars=self.batch_chars),
        )

    def _extract_row(
        self,
        *,
        row: dict[str, Any],
        row_chunk_count: int,
        extractor: DocumentExtractor | None,
        metadata: OperatorOutputMetadata,
        progress: _ProgressState,
    ) -> DocumentResult:
        """Extract one row and record it in the metadata."""
        doc_id = str(row.get(OperatorConstants.Columns.ID) or "")
        doc_name = str(row.get(OperatorConstants.Columns.NAME) or doc_id)

        def _advance_chunks(count: int) -> None:
            if count <= 0:
                return
            progress.chunks_attempted = min(progress.chunks_total, progress.chunks_attempted + count)
            self._write_live_progress(progress=progress)

        try:
            document = read_document(
                row=row,
                chunks_column=self.chunks_column,
                entities_column=self.entities_column,
                document_type_column=self.document_type_column,
            )
        except InvalidDocumentError as exc:
            _advance_chunks(row_chunk_count)
            result = DocumentResult.failed(reason=str(exc))
        else:
            result = (
                extractor.extract(document=document, on_chunks_attempted=_advance_chunks)
                if extractor
                else DocumentResult()
            )
        if result.failure:
            self.record_failed_document(metadata=metadata, doc_id=doc_id, doc_name=doc_name, reason=result.failure)
        else:
            metadata[Metrics.External.PROCESSED_DOCS] += 1
        # Only verified accepted facts (post admission and value checks) advance accepted_facts.
        progress.accepted_facts += result.counts["accepted_facts"]
        self._write_live_progress(progress=progress)
        self._add_counts(metadata=metadata, result=result)
        return result

    @staticmethod
    def _count_row_chunks(*, row: dict[str, Any], chunks_column: str) -> int:
        """Count chunks in one row without decoding payloads into memory."""
        raw = row.get(chunks_column)
        if isinstance(raw, list | tuple):
            return len(raw)
        if isinstance(raw, dict):
            path = raw.get(DocpipeConstants.CHUNKS_MEMMAP_FILE)
            if not isinstance(path, str) or not path:
                return 0
            return KGExtractOperator._count_memmap_chunks(path=path)
        return 0

    @staticmethod
    def _count_memmap_chunks(*, path: str) -> int:
        """Count chunks in a binary chunk file by seeking past record lengths."""
        try:
            count = 0
            with Path(path).open("rb") as handle:
                file_size = os.fstat(handle.fileno()).st_size
                while True:
                    length_bytes = handle.read(4)
                    if not length_bytes:
                        break
                    if len(length_bytes) < 4:
                        return 0
                    length = int.from_bytes(length_bytes, byteorder="little")
                    if handle.tell() + length > file_size:
                        return 0
                    handle.seek(length, os.SEEK_CUR)
                    count += 1
        except OSError:
            return 0
        return count

    def _write_live_progress(self, *, progress: _ProgressState, force: bool = False) -> None:
        """Persist bounded scalar chunk and accepted-fact counters while extraction runs."""
        if progress.chunks_total <= 0 and progress.accepted_facts <= 0:
            return
        job_run_id = self.job_run_id or get_session_info().job_run_id
        node_id = self.config.get(DocpipeConstants.NODE_ID) or self.id
        if not job_run_id or not node_id:
            return
        now = time.monotonic()
        if (
            not force
            and progress.last_written_at is not None
            and (now - progress.last_written_at) < _PROGRESS_UPDATE_INTERVAL_SECONDS
        ):
            return
        progress.last_written_at = now
        node_name = self.config.get(DocpipeConstants.NODE_NAME) or self.name or "KGExtractOperator"
        batch_id = self.config.get(DocpipeConstants.BATCH_ID)
        metadata_item = NodeMetadataItem(
            id=str(node_id),
            operator=str(node_name),
            node_metadata={
                OperatorConstants.Metadata.KG_PROGRESS: {
                    OperatorConstants.Metadata.KG_CHUNKS_TOTAL: progress.chunks_total,
                    OperatorConstants.Metadata.KG_CHUNKS_ATTEMPTED: progress.chunks_attempted,
                    OperatorConstants.Metadata.KG_ACCEPTED_FACTS: progress.accepted_facts,
                }
            },
        )
        node_stats = {OperatorConstants.Metadata.NODE_METADATA: metadata_item.model_dump()}
        try:
            factory = get_default_factory()
            job_tracker = factory.create_job_stats_service()
            job_tracker.update_node_stats(
                job_run_id=str(job_run_id),
                node_id=str(node_id),
                node_stats=node_stats,
                batch_id=batch_id,
            )
            logger.info(
                "KG progress update: chunks=%s/%s accepted_facts=%s",
                progress.chunks_attempted,
                progress.chunks_total,
                progress.accepted_facts,
                extra=self.common_log_arguments,
            )
        except Exception as exc:
            logger.warning(
                "Failed to update KG progress (%s)",
                type(exc).__name__,
                extra=self.common_log_arguments,
            )

    @staticmethod
    def _add_counts(*, metadata: OperatorOutputMetadata, result: DocumentResult) -> None:
        """Add the counts, calls, warnings and timings of one document to the `kg_extraction` metadata."""
        report = metadata["kg_extraction"]
        for name in _COUNTERS:
            report[name] += result.counts[name]
        report["sources"].update(result.source_counts)
        report["name_rejection_reasons"].update(result.rejection_reasons)
        report["calls"].update(result.call_counts)
        for stage, seconds in result.timings.items():
            report["timings_seconds"][stage] += seconds
        report["warnings"].extend(result.warnings)

    def _failure_reason(self, *, exc: BaseException) -> str:
        """Return text for a failure that is safe to store and log."""
        return sanitize_exception(exc=exc, config_key=f"{self.short_name}.{PROVIDER_CONFIG_KEY}")


def _column_attribute(*, name: str, default: str, what: str) -> dict[str, Any]:
    """Return the metadata of a column-name setting."""
    return {
        OperatorConstants.Misc.NAME: name,
        OperatorConstants.Config.DESCRIPTION: what,
        OperatorConstants.Config.REQUIRED: False,
        OperatorConstants.Config.DEFAULT: default,
        OperatorConstants.Misc.TYPE: AttributeDataTypes.STRING,
    }
