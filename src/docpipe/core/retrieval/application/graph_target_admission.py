# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Admission of graph targets before any graph handle is issued.

Pure: takes the library's resolved derivatives, the server connection map and the embedding
allowlist, and reaches no network or store. A target that is not admitted is withheld and
reported as ``unavailable``.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from docpipe.core.assets.derivatives.domain.models.derivative import DocumentSetDerivative, GraphStoreDerivative
from docpipe.core.operators.graph.domain.read_contract import ReasonCode
from docpipe.core.retrieval.application.graph_connections import GraphConnection, GraphConnectionMap
from docpipe.core.retrieval.domain.embedding_allowlist import EmbeddingAllowlist

EMBEDDING_MODEL_NOT_ALLOWED = "embedding_model_not_allowed"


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


@dataclass(frozen=True)
class _AdmittedStore:
    """One graph store of one document set that passed every check."""

    set_id: str
    namespace: str
    connection: GraphConnection


@dataclass(frozen=True)
class _StoreDecision:
    """Outcome for one store: admitted, or withheld with a flag for an embedding rejection."""

    admitted: _AdmittedStore | None = None
    embedding_rejected: bool = False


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
        decisions = [
            decision
            for derivative in derivatives
            for decision in GraphTargetAdmission._decide_set(
                derivative=derivative, connections=connections, allowlist=allowlist
            )
        ]
        admitted = [decision.admitted for decision in decisions if decision.admitted is not None]
        withheld = [decision for decision in decisions if decision.admitted is None]
        return GraphAdmission(
            targets=GraphTargetAdmission._group_into_targets(admitted=admitted),
            reasons=("unavailable",) if withheld else (),
            notes=(EMBEDDING_MODEL_NOT_ALLOWED,) if any(decision.embedding_rejected for decision in withheld) else (),
        )

    @staticmethod
    def _decide_set(
        *, derivative: DocumentSetDerivative, connections: GraphConnectionMap, allowlist: EmbeddingAllowlist
    ) -> list[_StoreDecision]:
        """Decide every graph store of one set; an ambiguous shared set is one withheld decision."""
        if derivative.document_set_id is None:
            raise ValueError("Admission needs derivatives resolved for a library, each with a document set ID")
        if any(conflict.kind == "ambiguous_library_target" for conflict in derivative.conflicts):
            return [_StoreDecision()]
        return [
            GraphTargetAdmission._decide_store(
                set_id=derivative.document_set_id, store=store, connections=connections, allowlist=allowlist
            )
            for store in derivative.graph_stores
        ]

    @staticmethod
    def _decide_store(
        *, set_id: str, store: GraphStoreDerivative, connections: GraphConnectionMap, allowlist: EmbeddingAllowlist
    ) -> _StoreDecision:
        """Check one store in order: retrievable, embedding model, mapped server connection."""
        if not store.retrievable:
            return _StoreDecision()
        if not GraphTargetAdmission._embedding_allowed(store=store, allowlist=allowlist):
            return _StoreDecision(embedding_rejected=True)
        connection = connections.resolve(backend=store.backend, connection=store.connection)
        if connection is None:
            return _StoreDecision()
        return _StoreDecision(admitted=_AdmittedStore(set_id=set_id, namespace=store.namespace, connection=connection))

    @staticmethod
    def _embedding_allowed(*, store: GraphStoreDerivative, allowlist: EmbeddingAllowlist) -> bool:
        """A lexical-only store (no embedding record) skips the allowlist."""
        embedding = store.resolution.embedding
        if embedding is None:
            return True
        return allowlist.allows(provider=embedding.provider, model_id=embedding.model_id)

    @staticmethod
    def _group_into_targets(*, admitted: Sequence[_AdmittedStore]) -> tuple[AdmittedGraphTarget, ...]:
        """Merge stores sharing a backend, connection name and namespace into one target."""
        stores_by_target: dict[tuple[str, str, str], list[_AdmittedStore]] = {}
        for store in admitted:
            target_key = (store.connection.backend, store.connection.name, store.namespace)
            stores_by_target.setdefault(target_key, []).append(store)
        return tuple(
            AdmittedGraphTarget(
                namespace=stores[0].namespace,
                connection=stores[0].connection,
                member_set_ids=tuple(store.set_id for store in stores),
            )
            for stores in stores_by_target.values()
        )
