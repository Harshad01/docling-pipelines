# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Map a graph derivative's connection label to server configuration.

Settings live under ``retrieval.graph_stores.<backend>.<connection>``. A flat backend block is the
``default`` connection. The derivative carries only a label, so every address, path and credential
comes from here and never leaves the server.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from docpipe.core.operators.operator_utils import resolve_env_var
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

DEFAULT_CONNECTION = "default"
_CONNECTION_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


@dataclass(frozen=True)
class GraphConnection:
    """A mapped server connection. ``settings`` hold credentials and are kept out of ``repr``."""

    backend: str
    name: str
    settings: Mapping[str, Any] = field(repr=False)


class GraphConnectionMap:
    """Resolves a graph derivative's backend and connection label to a server connection."""

    def __init__(self, *, graph_stores: Mapping[str, Any]) -> None:
        self._graph_stores = graph_stores

    @staticmethod
    def connection_name(*, connection: str | None) -> str:
        """Return the name a derivative's ``connection`` selects: omitted or null means ``default``."""
        return DEFAULT_CONNECTION if connection is None else connection

    def resolve(self, *, backend: str, connection: str | None) -> GraphConnection | None:
        """Return the mapped connection with credentials expanded, or None when it is unavailable.

        An unmapped name never falls back to ``default``. A ``${VAR}`` reference whose variable is
        unset also makes the connection unavailable.
        """
        name = self.connection_name(connection=connection)
        settings = self._named_connections(backend=backend, block=self._graph_stores.get(backend)).get(name)
        if settings is None:
            logger.debug("No graph connection is mapped for backend %s and name %s", backend, name)
            return None
        try:
            expanded = {key: resolve_env_var(value) for key, value in settings.items()}
        except ValueError:
            logger.debug("Graph connection %s of backend %s has an unresolved credential reference", name, backend)
            return None
        return GraphConnection(backend=backend, name=name, settings=expanded)

    @staticmethod
    def _named_connections(*, backend: str, block: Any) -> Mapping[str, Mapping[str, Any]]:
        """Return the connections of one backend block.

        A block whose values are all mappings is nested by connection name. A block with no mapping
        value is flat and is the ``default`` connection. A mixed block or an invalid connection name
        is a configuration error and leaves the backend with no connections.
        """
        if not isinstance(block, Mapping) or not block:
            return {}
        is_mapping = [isinstance(value, Mapping) for value in block.values()]
        if not any(is_mapping):
            return {DEFAULT_CONNECTION: block}
        names_valid = all(isinstance(name, str) and _CONNECTION_NAME.fullmatch(name) for name in block)
        if not all(is_mapping) or not names_valid:
            logger.warning("Ignoring the graph store configuration of backend %s: it is not valid", backend)
            return {}
        return block
