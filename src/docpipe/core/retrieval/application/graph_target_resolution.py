# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Which graph targets of a library the caller can query now, each with its current scope.

One call lists the library once, admits the targets (server connection, embedding allowlist) and
builds the scope of every contributing set from its current attachment. Nothing is cached, so
calling it again is how membership, revisions and ACLs are revalidated.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import NamedTuple

from docpipe.core.assets.derivatives.domain.models.derivative import DocumentSetDerivative
from docpipe.core.assets.derivatives.domain.ports.derivative_resolver import DerivativeResolverPort
from docpipe.core.operators.graph.domain.ports.library_membership import LibraryMembershipPort
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ReadScope, ReasonCode, merge_reasons
from docpipe.core.retrieval.application.graph_connections import GraphConnection, GraphConnectionMap
from docpipe.core.retrieval.application.graph_scope_builder import GraphScopeBuilder
from docpipe.core.retrieval.application.graph_target_admission import GraphTargetAdmission
from docpipe.core.retrieval.domain.embedding_allowlist import EmbeddingAllowlist
from docpipe.exceptions.docpipe_exceptions import DocpipeException


class GraphTargetKey(NamedTuple):
    """The identity of a target: backend, connection name and namespace."""

    backend: str
    connection: str
    namespace: str


@dataclass(frozen=True, kw_only=True)
class ResolvedGraphTarget:
    """An admitted target with the scope of the sets that contribute to it. connection holds credentials."""

    connection: GraphConnection
    scope: ReadScope
    member_set_ids: tuple[str, ...]

    @property
    def key(self) -> GraphTargetKey:
        """The backend, connection and namespace of this target."""
        return GraphTargetKey(self.connection.backend, self.connection.name, self.scope.namespace)


@dataclass(frozen=True, kw_only=True)
class TargetResolution:
    """The targets that can be queried, plus the reasons and retrieval notes of those that cannot."""

    targets: tuple[ResolvedGraphTarget, ...]
    reasons: tuple[ReasonCode, ...] = ()
    notes: tuple[str, ...] = ()


class _ListedDerivatives(DerivativeResolverPort):
    """Hands the scope builder the derivatives that admission already read, so a library is listed once."""

    def __init__(self, *, derivatives: Sequence[DocumentSetDerivative]) -> None:
        self._derivatives = list(derivatives)

    def get_for_document_set(self, *, document_set_id: str) -> DocumentSetDerivative:
        """Not used: only the library listing is needed."""
        raise NotImplementedError

    def list_for_library(self, *, library_id: str) -> list[DocumentSetDerivative]:
        """The library listing read once for this resolution."""
        return list(self._derivatives)


class GraphTargetResolver:
    """Resolves the graph targets of a library for one caller."""

    def __init__(
        self,
        *,
        resolver: DerivativeResolverPort,
        membership: LibraryMembershipPort,
        connections: GraphConnectionMap,
        allowlist: EmbeddingAllowlist,
        reserved_principals: frozenset[str],
    ) -> None:
        self._resolver = resolver
        self._membership = membership
        self._connections = connections
        self._allowlist = allowlist
        self._reserved_principals = reserved_principals

    def resolve(self, *, library_id: str, caller: str, deadline: CallDeadline) -> TargetResolution:
        """Return the queryable targets. A target that cannot be admitted or scoped is left out as unavailable."""
        try:
            derivatives = self._resolver.list_for_library(library_id=library_id)
        except DocpipeException:
            return TargetResolution(targets=(), reasons=("unavailable",))
        admission = GraphTargetAdmission.admit(
            derivatives=derivatives, connections=self._connections, allowlist=self._allowlist
        )
        if not admission.targets:
            return TargetResolution(targets=(), reasons=admission.reasons, notes=admission.notes)
        scopes = GraphScopeBuilder(
            resolver=_ListedDerivatives(derivatives=derivatives),
            membership=self._membership,
            reserved_principals=self._reserved_principals,
        ).build(library_id=library_id, caller=caller, deadline=deadline)
        scope_by_key = {
            GraphTargetKey(found.backend, found.connection, found.scope.namespace): found.scope
            for found in scopes.items
        }
        targets = []
        for admitted in admission.targets:
            key = GraphTargetKey(admitted.backend, admitted.connection.name, admitted.namespace)
            if key in scope_by_key:
                scope = self._only_members(scope=scope_by_key[key], member_set_ids=admitted.member_set_ids)
                targets.append(
                    ResolvedGraphTarget(
                        connection=admitted.connection, scope=scope, member_set_ids=admitted.member_set_ids
                    )
                )
        reasons = merge_reasons(
            admission.reasons, scopes.reasons, ("unavailable",) if len(targets) < len(admission.targets) else ()
        )
        return TargetResolution(targets=tuple(targets), reasons=reasons, notes=admission.notes)

    @staticmethod
    def _only_members(*, scope: ReadScope, member_set_ids: tuple[str, ...]) -> ReadScope:
        """Drop the grants of sets that admission withheld from this target."""
        return replace(scope, grants=tuple(grant for grant in scope.grants if grant.set_id in member_set_ids))
