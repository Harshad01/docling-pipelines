# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Admission of graph targets before any graph handle is issued.

Pure: takes the library's resolved derivatives, the server connection map and the embedding
allowlist, and reaches no network or store. A target that is not admitted is withheld and
reported as ``unavailable``.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from docpipe.core.assets.derivatives.domain.models.derivative import (
    DocumentSetDerivative,
    GraphStoreDerivative,
    effective_graph_connection,
)
from docpipe.core.operators.graph.domain.read_contract import ReasonCode
from docpipe.core.retrieval.application.graph_connections import GraphConnection, GraphConnectionMap
from docpipe.core.retrieval.domain.embedding_allowlist import EmbeddingAllowlist

EMBEDDING_MODEL_NOT_ALLOWED = "embedding_model_not_allowed"

_ConnectionCache = dict[tuple[str, str], GraphConnection | None]


@dataclass(frozen=True)
class AdmittedGraphTarget:
    """One graph store a library can query and the document sets whose documents it holds."""

    namespace: str
    connection: GraphConnection
    member_set_ids: tuple[str, ...]

    @property
    def backend(self) -> str:
        return self.connection.backend


@dataclass(frozen=True)
class GraphAdmission:
    """Admitted targets plus the reasons and retrieval notes of the targets that were withheld.

    Notes carry fixed codes only, never model names, provider settings or credentials.
    """

    targets: tuple[AdmittedGraphTarget, ...]
    reasons: tuple[ReasonCode, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def incomplete(self) -> bool:
        return bool(self.reasons)


class GraphTargetAdmission:
    """Decides which graph derivatives of a library become targets."""

    @staticmethod
    def admit(
        *,
        derivatives: Sequence[DocumentSetDerivative],
        connections: GraphConnectionMap,
        allowlist: EmbeddingAllowlist,
    ) -> GraphAdmission:
        """Admit each retrievable graph store with an allowed embedding model and a usable connection.

        Sets that share a backend, connection name and namespace become one target. A set the library
        resolver withheld as an ambiguous shared target contributes none.
        """
        connection_cache: _ConnectionCache = {}
        members: dict[tuple[str, str, str], tuple[GraphConnection, list[str]]] = {}
        withheld = False
        embedding_rejected = False
        for derivative in derivatives:
            if derivative.document_set_id is None:
                raise ValueError("Admission needs derivatives resolved for a library, each with a document set ID")
            if any(conflict.kind == "ambiguous_library_target" for conflict in derivative.conflicts):
                withheld = True
                continue
            for store in derivative.graph_stores:
                if not store.retrievable:
                    withheld = True
                    continue
                if not GraphTargetAdmission._embedding_allowed(store=store, allowlist=allowlist):
                    withheld = embedding_rejected = True
                    continue
                connection = GraphTargetAdmission._connection_for(
                    store=store, connections=connections, connection_cache=connection_cache
                )
                if connection is None:
                    withheld = True
                    continue
                _, set_ids = members.setdefault(
                    (connection.backend, connection.name, store.namespace), (connection, [])
                )
                set_ids.append(derivative.document_set_id)

        targets = tuple(
            AdmittedGraphTarget(namespace=namespace, connection=connection, member_set_ids=tuple(set_ids))
            for (_, _, namespace), (connection, set_ids) in members.items()
        )
        return GraphAdmission(
            targets=targets,
            reasons=("unavailable",) if withheld else (),
            notes=(EMBEDDING_MODEL_NOT_ALLOWED,) if embedding_rejected else (),
        )

    @staticmethod
    def _embedding_allowed(*, store: GraphStoreDerivative, allowlist: EmbeddingAllowlist) -> bool:
        """A lexical-only store (no embedding record) skips the allowlist."""
        embedding = store.resolution.embedding
        if embedding is None:
            return True
        return allowlist.allows(provider=embedding.provider, model_id=embedding.model_id)

    @staticmethod
    def _connection_for(
        *, store: GraphStoreDerivative, connections: GraphConnectionMap, connection_cache: _ConnectionCache
    ) -> GraphConnection | None:
        """Return the store's server connection, resolving each backend and name once."""
        cache_key = (store.backend, effective_graph_connection(store.connection))
        if cache_key not in connection_cache:
            connection_cache[cache_key] = connections.resolve(backend=store.backend, connection=store.connection)
        return connection_cache[cache_key]
