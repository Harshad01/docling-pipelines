# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Builds the real run callback of the interim agent host from the ``retrieval`` configuration."""

from collections.abc import Callable, Mapping
from typing import Any

from docpipe.core.adapters.llm_adapter_factory import LLMAdapterFactory
from docpipe.core.assets.derivatives.domain.ports.derivative_resolver import DerivativeResolverPort
from docpipe.core.assets.document_sets.adapters.duckdb.source_reader import DuckDBSourceReader
from docpipe.core.ports.llm_tool_calling_port import LLMToolCallingPort
from docpipe.core.retrieval.adapters.milvus_vector_search import MilvusVectorSearch
from docpipe.core.retrieval.adapters.opensearch_vector_search import OpenSearchVectorSearch
from docpipe.core.retrieval.agent.agent_runner import RetrievalAgentRunner
from docpipe.core.retrieval.agent.extension import AgentExtension
from docpipe.core.retrieval.application.agent_host_settings import RetrievalAgentSettings
from docpipe.core.retrieval.application.graph_connections import GraphConnectionMap, expand_settings
from docpipe.core.retrieval.application.library_population import LibraryPopulationReader
from docpipe.core.retrieval.application.library_tables import LibraryTableSource
from docpipe.core.retrieval.application.query_embedder import QueryEmbedder
from docpipe.core.retrieval.application.retrieval_config import RetrievalConfig
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.agent_run import AgentRunCallback
from docpipe.core.retrieval.domain.embedding_allowlist import EmbeddingAllowlist
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()


class RetrievalAgentFactory:
    """Wires the model, the vector search and the loop into one run callback."""

    @staticmethod
    def create(
        *,
        resolver_factory: Callable[[], DerivativeResolverPort],
        reserved_principals: frozenset[str],
        source_reader: DuckDBSourceReader | None = None,
        extension: AgentExtension | None = None,
    ) -> AgentRunCallback | None:
        """Return the run callback, or None when the agent must stay off.

        The agent stays off, with one log line that names no setting value, when the routes are disabled,
        ``retrieval.llm`` is missing or unusable, or the model adapter cannot call tools. Without a
        ``source_reader`` the agent has no counts, no document list and no table tools. ``extension`` is the only difference
        between the two evaluation arms.
        """
        try:
            settings = RetrievalAgentSettings.load()
            if not settings.enabled:
                return None
            config = RetrievalConfig.load()
            llm = RetrievalAgentFactory._create_llm(llm_block=config.llm)
            if llm is None:
                return None
            opensearch = OpenSearchVectorSearch(reserved_principals=reserved_principals)
            milvus = MilvusVectorSearch()
            # The map reads any ``<backend>.<connection>`` block, so it also resolves the vector stores.
            vector_store_connections = GraphConnectionMap(graph_stores=config.vector_stores)
            resolver = resolver_factory()
            retriever = VectorRetriever(
                resolver=resolver,
                connections=vector_store_connections,
                allowlist=EmbeddingAllowlist.from_config(embeddings=config.embeddings),
                embedder=QueryEmbedder(
                    providers=config.embeddings.get("providers"),
                    create_adapter=LLMAdapterFactory.create_embedding_adapter,
                ),
                searchers={opensearch.provider: opensearch, milvus.provider: milvus},
            )
            table_source = None
            if source_reader is not None:
                table_source = LibraryTableSource(
                    population=LibraryPopulationReader(
                        resolver=resolver, membership=source_reader, reserved_principals=reserved_principals
                    ),
                    reader=source_reader,
                    reserved_principals=reserved_principals,
                    max_result_chars=settings.limits.max_tool_result_chars,
                )
            return RetrievalAgentRunner(
                llm=llm,
                retriever=retriever,
                limits=settings.limits,
                table_source=table_source,
                card_reader=source_reader,
                extension=extension,
            )
        except Exception as exc:
            logger.error("The retrieval agent could not be built and stays disabled: %s", type(exc).__name__)
            return None

    @staticmethod
    def _create_llm(*, llm_block: Mapping[str, Any]) -> LLMToolCallingPort | None:
        """Build the chat model of ``retrieval.llm``; None when it is not configured or cannot call tools."""
        provider, model_id = llm_block.get("provider"), llm_block.get("model_id")
        if not provider or not model_id:
            logger.warning("The retrieval agent is enabled but retrieval.llm names no model, so it stays disabled")
            return None
        adapter = LLMAdapterFactory.create_inference_adapter(
            provider=provider,
            model_id=model_id,
            provider_config=expand_settings(settings=llm_block.get("provider_config") or {}),
        )
        if not isinstance(adapter, LLMToolCallingPort):
            logger.warning("The configured retrieval model provider cannot call tools, so the agent stays disabled")
            return None
        return adapter
