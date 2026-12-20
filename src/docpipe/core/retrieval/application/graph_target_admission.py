# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Admission of graph targets before any graph handle is issued.

Pure: takes the library's resolved derivatives and the server connection map, and reaches no
network or store. A target that is not admitted is withheld and reported as ``unavailable``.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from docpipe.core.assets.derivatives.domain.models.derivative import DocumentSetDerivative, GraphStoreDerivative
from docpipe.core.operators.graph.domain.read_contract import ReasonCode
from docpipe.core.retrieval.application.graph_connections import GraphConnection, GraphConnectionMap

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
    """Admitted targets plus the coverage outcome of the targets that were withheld."""

    targets: tuple[AdmittedGraphTarget, ...]
    reasons: tuple[ReasonCode, ...] = ()

    @property
    def incomplete(self) -> bool:
        return bool(self.reasons)


class GraphTargetAdmission:
    """Decides which graph derivatives of a library become targets."""

    @staticmethod
    def admit(*, derivatives: Sequence[DocumentSetDerivative], connections: GraphConnectionMap) -> GraphAdmission:
        """Admit each retrievable graph store whose connection is mapped and whose credentials resolve.

        Sets that share a backend, connection name and namespace become one target.
        """
        connection_cache: _ConnectionCache = {}
        members: dict[tuple[str, str, str], tuple[GraphConnection, list[str]]] = {}
        withheld = False
        for derivative in derivatives:
            if derivative.document_set_id is None:
                raise ValueError("Admission needs derivatives resolved for a library, each with a document set ID")
            for store in derivative.graph_stores:
                connection = GraphTargetAdmission._admit_store(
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
        return GraphAdmission(targets=targets, reasons=("unavailable",) if withheld else ())

    @staticmethod
    def _admit_store(
        *, store: GraphStoreDerivative, connections: GraphConnectionMap, connection_cache: _ConnectionCache
    ) -> GraphConnection | None:
        """Return the store's server connection, or None when the store is withheld."""
        if not store.retrievable:
            return None
        cache_key = (store.backend, connections.connection_name(connection=store.connection))
        if cache_key not in connection_cache:
            connection_cache[cache_key] = connections.resolve(backend=store.backend, connection=store.connection)
        return connection_cache[cache_key]
