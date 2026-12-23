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
from docpipe.core.assets.common.factories.asset_repository_factory import AssetRepositoryFactory, RepositoryType
from docpipe.core.assets.derivatives.adapters.data_card_source_adapter import DataCardSourceAdapter
from docpipe.core.assets.derivatives.application.services.derivative_query_service import DerivativeQueryService
from docpipe.core.assets.derivatives.domain.ports.derivative_resolver import DerivativeResolverPort
from docpipe.core.assets.document_libraries.application.services.document_library_service import (
    DocumentLibraryService,
)
from docpipe.core.assets.document_sets.adapters.duckdb.source_reader import DuckDBSourceReader
from docpipe.core.assets.document_sets.application.services.data_card_service import DataCardService
from docpipe.core.assets.document_sets.application.services.document_set_service import DocumentSetService
from docpipe.core.assets.document_sets.domain.models.document_set import DocumentSet
from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.retrieval.agent.extension import AgentExtension
from docpipe.core.retrieval.agent.graph_extension import GraphExtension
from docpipe.core.retrieval.application.agent_host_settings import RetrievalAgentSettings
from docpipe.core.retrieval.application.graph_connections import GraphConnectionMap
from docpipe.core.retrieval.application.graph_target_resolution import GraphTargetResolver
from docpipe.core.retrieval.application.retrieval_config import RetrievalConfig
from docpipe.core.retrieval.domain.agent_run import AgentRunCallback
from docpipe.core.retrieval.domain.embedding_allowlist import EmbeddingAllowlist
from docpipe.core.retrieval.factories.graph_reader_factory import open_graph_reader
from docpipe.core.retrieval.factories.retrieval_agent_factory import RetrievalAgentFactory
from docpipe.storage import StorageFactory
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()


def build_retrieval_agent_run() -> AgentRunCallback | None:
    """Return the agent run callback, or None while retrieval or its model is not configured.

    The arm is chosen here and nowhere else: ``retrieval.agent.graph_tools`` adds the graph extension, and
    without it the agent runs the baseline. A graph arm that cannot be built keeps the agent off.
    """
    reserved = frozenset({LOCAL_PRINCIPAL_USERNAME})
    source_reader = None
    extension = None
    try:
        settings = RetrievalAgentSettings.load()
        if settings.enabled and settings.graph_tools:
            source_reader = _source_reader()
            extension = _graph_extension(settings=settings, reserved_principals=reserved, source_reader=source_reader)
        elif settings.enabled:
            source_reader = _optional_source_reader()
    except Exception as exc:
        logger.error(
            "The graph arm of the retrieval agent could not be built, so the agent stays off: %s", type(exc).__name__
        )
        return None
    return RetrievalAgentFactory.create(
        resolver_factory=_derivative_resolver,
        reserved_principals=reserved,
        source_reader=source_reader,
        extension=extension,
    )


def _graph_extension(
    *, settings: RetrievalAgentSettings, reserved_principals: frozenset[str], source_reader: DuckDBSourceReader | None
) -> AgentExtension:
    """Compose the graph arm over the same asset stores and the ``retrieval`` config blocks."""
    if source_reader is None:
        msg = "graph tools need the DuckDB document set store"
        raise ValueError(msg)
    config = RetrievalConfig.load()
    resolver = GraphTargetResolver(
        resolver=_derivative_resolver(),
        membership=source_reader,
        connections=GraphConnectionMap(graph_stores=config.graph_stores),
        allowlist=EmbeddingAllowlist.from_config(embeddings=config.embeddings),
        reserved_principals=reserved_principals,
    )
    return GraphExtension.create(
        resolver=resolver,
        open_reader=open_graph_reader,
        source_reader=source_reader,
        reserved_principals=reserved_principals,
        max_evidence_chars=settings.limits.max_synthesis_chars,
        max_result_chars=settings.limits.max_tool_result_chars,
    )


def _optional_source_reader() -> DuckDBSourceReader | None:
    """The reader for counts and table tools; the baseline also runs without them."""
    try:
        return _source_reader()
    except Exception as exc:
        logger.error("The retrieval agent runs without counts and table tools: %s", type(exc).__name__)
        return None


def _source_reader() -> DuckDBSourceReader | None:
    """The reader of the DuckDB store the document sets live in, or None when they live in another store."""
    _, repo_config = AssetRepositoryFactory.get_repository_config(asset_type_name=DocumentSet.get_config_key())
    if repo_config.get("storage_adapter", RepositoryType.DUCKDB.value) != RepositoryType.DUCKDB.value:
        return None
    database_path = repo_config.get("database_path", DocpipeConstants.DOCUMENT_SET_DEFAULT_DB_PATH)
    return DuckDBSourceReader(
        table_storage=StorageFactory.create_table_storage(storage_type="duckdb", database_path=database_path),
        attachment_repository=get_document_set_attachment_repository(),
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
