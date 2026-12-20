# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Allowlist of embedding models the server accepts for retrieval."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from docpipe.core.retrieval.domain.config_section import mapping_section

ALL_MODELS = "*"


@dataclass(frozen=True)
class EmbeddingAllowlist:
    """Models allowed per provider, read from ``retrieval.embeddings``.

    ``allowed_models`` maps a provider to exact model IDs, or to ``"*"`` for every model of that
    provider. A provider with no entry allows nothing, so the default is fail closed.
    """

    allowed_models: Mapping[str, frozenset[str]] = field(default_factory=dict)
    default_provider: str | None = None

    @classmethod
    def from_config(cls, *, embeddings: Any) -> "EmbeddingAllowlist":
        """Build the allowlist from the ``retrieval.embeddings`` block.

        A block that is not a mapping allows nothing. An absent or null ``allowed_models`` also allows
        nothing.

        Raises:
            ValueError: If ``allowed_models`` is set but is not a map of provider to a list of strings,
                or ``default_provider`` is not a string.
        """
        embeddings = mapping_section(value=embeddings, name="retrieval.embeddings")
        raw_models = embeddings.get("allowed_models")
        if raw_models is None:
            raw_models = {}
        if not isinstance(raw_models, Mapping) or not all(
            isinstance(provider, str) and isinstance(models, list) and all(isinstance(model, str) for model in models)
            for provider, models in raw_models.items()
        ):
            raise ValueError("retrieval.embeddings.allowed_models must map a provider to a list of model IDs")
        default_provider = embeddings.get("default_provider")
        if default_provider is not None and not isinstance(default_provider, str):
            raise ValueError("retrieval.embeddings.default_provider must be a string")
        return cls(
            allowed_models={provider: frozenset(models) for provider, models in raw_models.items()},
            default_provider=default_provider,
        )

    def allows(self, *, provider: str | None, model_id: str | None) -> bool:
        """Return True when the model is allowed for the provider, using ``default_provider`` for a null one.

        Only None selects the default provider; an empty provider is looked up as is. A missing model ID
        is never allowed, even for a provider listed as ``"*"``.
        """
        if not model_id:
            return False
        effective_provider = self.default_provider if provider is None else provider
        if effective_provider is None:
            return False
        models = self.allowed_models.get(effective_provider)
        return models is not None and (ALL_MODELS in models or model_id in models)
