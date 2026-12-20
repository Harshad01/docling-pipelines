# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Wires a configured provider to its graph store. Adapters load lazily, so the file provider needs no Neo4j driver."""

import importlib.util
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from docpipe.core.adapters.llm_adapter_factory import LLMAdapterFactory
from docpipe.core.operators.graph.domain.ports.graph_store import GraphStorePort
from docpipe.core.operators.graph.domain.provider_config import FILE_PROVIDER, NEO4J_PROVIDER
from docpipe.core.operators.shared.llm_provider_config import LLMEmbeddingProviderConfig, WatsonxEmbeddingProviderConfig
from docpipe.core.ports.llm_embedding_port import LLMEmbeddingPort

NEO4J_INSTALL_HINT = "The neo4j provider needs the Neo4j driver. Install the graph extra, for example: pip install 'docling-pipelines[graph]'."


def neo4j_driver_installed() -> bool:
    """Tell whether the Neo4j driver can be imported."""
    return importlib.util.find_spec("neo4j") is not None


def create_graph_store(*, provider: str, provider_config: Mapping[str, Any], namespace: str) -> GraphStorePort:
    """Open the graph namespace of a provider.

    Raises:
        ValueError: When the provider is unknown, or is `neo4j` and the driver is not installed.
    """
    if provider == FILE_PROVIDER:
        from docpipe.core.operators.graph.adapters.file.adapter import FileGraphStore

        return FileGraphStore.from_config(provider_config=provider_config, namespace=namespace)
    if provider == NEO4J_PROVIDER:
        if not neo4j_driver_installed():
            raise ValueError(NEO4J_INSTALL_HINT)
        from docpipe.core.operators.graph.adapters.neo4j.adapter import Neo4jGraphStore

        return Neo4jGraphStore.from_config(provider_config=provider_config, namespace=namespace)
    msg = f"Unknown graph provider '{provider}'. Supported providers: {NEO4J_PROVIDER}, {FILE_PROVIDER}."
    raise ValueError(msg)


EMBEDDING_PROVIDER_CONFIGS: dict[str, type[BaseModel]] = {
    "litellm": LLMEmbeddingProviderConfig,
    "watsonx": WatsonxEmbeddingProviderConfig,
}


def normalize_embedding_config(*, provider: str, provider_config: Mapping[str, Any] | None) -> dict[str, Any]:
    """Return the embedding settings with the defaults of the provider's shared schema filled in.

    Values are kept as given, including resolved secrets, so the adapter receives exactly what the node holds.
    """
    schema = EMBEDDING_PROVIDER_CONFIGS[provider]
    defaults = {
        name: field.default
        for name, field in schema.model_fields.items()
        if not field.is_required() and field.default is not None
    }
    return {**defaults, **(provider_config or {})}


def create_embedder(*, provider: str, model: str, provider_config: Mapping[str, Any] | None) -> LLMEmbeddingPort:
    """Build the embedding adapter for the resolved provider settings."""
    return LLMAdapterFactory.create_embedding_adapter(
        provider=provider,
        model_id=model,
        provider_config=normalize_embedding_config(provider=provider, provider_config=provider_config),
    )
