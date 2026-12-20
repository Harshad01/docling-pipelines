# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Stand-in reader for the ``retrieval`` config blocks that graph reads need.

Holds the raw blocks only. The typed retrieval config accessor replaces it once that change lands.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader


@dataclass(frozen=True)
class RetrievalConfig:
    """The ``retrieval.graph_stores`` and ``retrieval.embeddings`` blocks, empty when unset."""

    graph_stores: Mapping[str, Any]
    embeddings: Mapping[str, Any]

    @classmethod
    def load(cls) -> "RetrievalConfig":
        """Read the blocks through ``DocpipeConfigLoader``."""
        retrieval = DocpipeConfigLoader.get(key="retrieval", default={})
        return cls(
            graph_stores=retrieval.get("graph_stores") or {},
            embeddings=retrieval.get("embeddings") or {},
        )
