# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Opens the read-only graph reader of a mapped server connection. Adapters load lazily."""

from docpipe.core.operators.graph.domain.ports.graph_read import GraphReadPort
from docpipe.core.operators.graph.domain.provider_config import (
    FILE_PROVIDER,
    NEO4J_PROVIDER,
    FileGraphConfig,
    Neo4jGraphConfig,
)
from docpipe.core.retrieval.application.graph_connections import GraphConnection

_NEO4J_DRIVER_MISSING = "The neo4j graph reader needs the Neo4j driver"


def open_graph_reader(*, connection: GraphConnection, namespace: str) -> GraphReadPort:
    """Open a reader on the connection; it never creates a file, a schema or an index.

    Raises:
        ValueError: When the backend is unknown or the settings are incomplete. The message names no setting value.
        FileNotFoundError: When a file backend has no graph file.
        Exception: Any driver or DuckDB error of the open itself, for the caller to map to ``unavailable``.
    """
    settings = dict(connection.settings)
    if connection.backend == FILE_PROVIDER:
        from docpipe.core.operators.graph.adapters.file.graph_reader import FileGraphReader

        return FileGraphReader.open(storage_path=_validated(config=FileGraphConfig, settings=settings).storage_path)
    if connection.backend == NEO4J_PROVIDER:
        from docpipe.core.operators.graph.factories.graph_store_factory import neo4j_driver_installed

        if not neo4j_driver_installed():
            raise ValueError(_NEO4J_DRIVER_MISSING)
        from docpipe.core.operators.graph.adapters.neo4j.graph_reader import Neo4jGraphReader

        config = _validated(config=Neo4jGraphConfig, settings=settings)
        return Neo4jGraphReader(
            uri=config.uri,
            username=config.username,
            password=config.password,
            database=config.database,
            namespace=namespace,
        )
    raise ValueError("The graph backend is not supported")


def _validated[T: (FileGraphConfig, Neo4jGraphConfig)](*, config: type[T], settings: dict) -> T:
    """Validate the settings; a failure is replaced by a fixed message because pydantic echoes the input."""
    try:
        return config.model_validate(settings)
    except ValueError:
        raise ValueError("The graph connection settings are incomplete") from None
