# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Embeds a search query with the model a vector store was built with."""

from collections.abc import Callable, Mapping
from typing import Any

from docpipe.core.ports.llm_embedding_port import LLMEmbeddingPort
from docpipe.core.retrieval.application.graph_connections import expand_settings
from docpipe.core.retrieval.domain.config_section import mapping_section

EmbeddingAdapterFactory = Callable[..., LLMEmbeddingPort]


class QueryEmbedder:
    """Builds one embedding adapter per ``(provider, model)`` from ``retrieval.embeddings.providers``."""

    def __init__(self, *, providers: Any, create_adapter: EmbeddingAdapterFactory) -> None:
        self._providers = mapping_section(value=providers, name="retrieval.embeddings.providers")
        self._create_adapter = create_adapter
        self._adapters: dict[tuple[str, str], LLMEmbeddingPort] = {}

    def embed(self, *, provider: str, model_id: str, text: str) -> list[float]:
        """Return the query vector.

        Raises:
            ValueError: If a credential reference of the provider block is unset.
            Exception: Any failure of the provider, unchanged.
        """
        key = (provider, model_id)
        adapter = self._adapters.get(key)
        if adapter is None:
            provider_config: Mapping[str, Any] = self._providers.get(provider) or {}
            adapter = self._create_adapter(
                provider=provider, model_id=model_id, provider_config=expand_settings(settings=provider_config)
            )
            self._adapters[key] = adapter
        return adapter.generate_embeddings(text=text)
