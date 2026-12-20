# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Stand-in reader for the ``retrieval`` config blocks that graph reads need.

Holds the raw blocks only. The typed retrieval config accessor replaces it once that change lands.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from docpipe.core.retrieval.domain.config_section import mapping_section
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader


@dataclass(frozen=True)
class RetrievalConfig:
    """The ``retrieval`` blocks that reads need, each empty when unset or not a mapping.

    The blocks hold credentials, so they are kept out of ``repr``.
    """

    graph_stores: Mapping[str, Any] = field(repr=False)
    embeddings: Mapping[str, Any] = field(repr=False)
    vector_stores: Mapping[str, Any] = field(default_factory=dict, repr=False)
    llm: Mapping[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def load(cls) -> "RetrievalConfig":
        """Read the blocks through ``DocpipeConfigLoader``."""
        retrieval = mapping_section(value=DocpipeConfigLoader.get(key="retrieval", default={}), name="retrieval")
        return cls(
            graph_stores=mapping_section(value=retrieval.get("graph_stores"), name="retrieval.graph_stores"),
            embeddings=mapping_section(value=retrieval.get("embeddings"), name="retrieval.embeddings"),
            vector_stores=mapping_section(value=retrieval.get("vector_stores"), name="retrieval.vector_stores"),
            llm=mapping_section(value=retrieval.get("llm"), name="retrieval.llm"),
        )
