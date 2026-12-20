# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Builds trusted per-target graph scopes from a library's resolved derivatives and set attachments."""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

from docpipe.core.assets.derivatives.domain.models.derivative import (
    AclState,
    DocumentSetDerivative,
    effective_graph_connection,
)
from docpipe.core.assets.derivatives.domain.ports.derivative_resolver import DerivativeResolverPort
from docpipe.core.operators.graph.domain.ports.library_membership import (
    LibraryMembershipPort,
    MemberDocument,
    MembershipLimitExceededError,
    MembershipUnavailableError,
)
from docpipe.core.operators.graph.domain.projection import SetGrant
from docpipe.core.operators.graph.domain.read_contract import (
    MAX_LIBRARY_DOCUMENTS,
    MAX_LIBRARY_SETS,
    CallDeadline,
    ReadEnvelope,
    ReadScope,
)
from docpipe.core.retrieval.application.caller_access import caller_is_listed
from docpipe.exceptions.docpipe_exceptions import DocpipeException

_KNOWN_ACL_STATES = (AclState.PROTECTED, AclState.UNPROTECTED)


class _TargetKey(NamedTuple):
    """Identity of a graph target; a missing connection label is the ``default`` connection."""

    backend: str
    connection: str
    namespace: str


@dataclass(frozen=True, kw_only=True)
class GraphTargetScope:
    """One graph target of a library with the scope of every member set that contributes to it."""

    backend: str
    connection: str
    scope: ReadScope


class GraphScopeBuilder:
    """Resolves a library's graph targets and attaches each contributing set's ACL state and revisions.

    The scope is prefiltered for the caller: a protected set lists only the documents whose current
    attachment names the caller. Every member set is counted against one library-wide document bound,
    graph or not. A library whose member count is unknown, that is over the bound, or that runs past the
    deadline loses every target. A set that is counted but whose revisions cannot be listed loses only
    the targets it contributes to. A partial inventory is never used.
    """

    def __init__(
        self,
        *,
        resolver: DerivativeResolverPort,
        membership: LibraryMembershipPort,
        reserved_principals: frozenset[str],
    ) -> None:
        self._resolver = resolver
        self._membership = membership
        self._reserved_principals = reserved_principals

    def build(self, *, library_id: str, caller: str, deadline: CallDeadline) -> ReadEnvelope[GraphTargetScope]:
        """Return the available targets; ``unavailable`` marks the result incomplete when any target is withheld."""
        if deadline.expired():
            return self._unavailable()
        try:
            derivatives = self._resolver.list_for_library(library_id=library_id)
        except DocpipeException:
            return self._unavailable()
        if len(derivatives) > MAX_LIBRARY_SETS or deadline.expired():
            return self._unavailable()
        if any(derivative.document_set_id is None for derivative in derivatives):
            raise ValueError("resolver returned a derivative without a document set id")
        targets = self._group_targets(derivatives=derivatives)
        try:
            documents, unlisted_sets = self._read_inventories(
                derivatives=derivatives, targets=targets, caller=caller, deadline=deadline
            )
        except (MembershipLimitExceededError, MembershipUnavailableError):
            return self._unavailable()
        if deadline.expired():
            return self._unavailable()
        available = [
            self._target_scope(key=key, members=members, documents=documents, library_id=library_id, caller=caller)
            for key, members in targets.items()
            if not unlisted_sets.intersection(self._set_ids(members=members))
        ]
        if len(available) == len(targets):
            return ReadEnvelope(items=tuple(available), incomplete=False)
        return ReadEnvelope(items=tuple(available), incomplete=True, reasons=("unavailable",))

    def _read_inventories(
        self,
        *,
        derivatives: list[DocumentSetDerivative],
        targets: dict[_TargetKey, list[DocumentSetDerivative]],
        caller: str,
        deadline: CallDeadline,
    ) -> tuple[dict[str, dict[str, str | None]], set[str]]:
        """Count every member set against one library-wide budget and list the sets that grant documents.

        Returns the visible documents of the listed sets and the IDs of sets that could not be listed.
        An unknown count or an exhausted budget raises, because the library size is then not established.
        """
        contributing = {set_id for members in targets.values() for set_id in self._set_ids(members=members)}
        derivative_by_set: dict[str, DocumentSetDerivative] = {}
        for derivative in derivatives:
            derivative_by_set.setdefault(str(derivative.document_set_id), derivative)
        documents: dict[str, dict[str, str | None]] = {}
        unlisted: set[str] = set()
        remaining = MAX_LIBRARY_DOCUMENTS
        for set_id, derivative in derivative_by_set.items():
            if deadline.expired():
                raise MembershipUnavailableError("deadline reached")
            if set_id not in contributing or derivative.acl_state not in _KNOWN_ACL_STATES:
                remaining -= self._membership.count_documents(set_id=set_id, deadline=deadline)
            else:
                visible, count = self._list_visible(
                    derivative=derivative, max_documents=remaining, caller=caller, deadline=deadline
                )
                remaining -= count
                if visible is None:
                    unlisted.add(set_id)
                else:
                    documents[set_id] = visible
            if remaining < 0:
                raise MembershipLimitExceededError("library holds more documents than the interim bound")
        return documents, unlisted

    def _list_visible(
        self, *, derivative: DocumentSetDerivative, max_documents: int, caller: str, deadline: CallDeadline
    ) -> tuple[dict[str, str | None] | None, int]:
        """List one set's visible documents with its count; when listing fails, only the count is returned."""
        set_id = str(derivative.document_set_id)
        try:
            members = self._membership.list_revisions(
                set_id=set_id,
                max_documents=max_documents,
                include_allowed_users=derivative.acl_state == AclState.PROTECTED,
                deadline=deadline,
            )
        except MembershipUnavailableError:
            return None, self._membership.count_documents(set_id=set_id, deadline=deadline)
        return self._visible(members=members, derivative=derivative, caller=caller), len(members)

    def _visible(
        self, *, members: dict[str, MemberDocument], derivative: DocumentSetDerivative, caller: str
    ) -> dict[str, str | None]:
        """Keep every document of an open set, and only the caller's documents of a protected set."""
        protected = derivative.acl_state == AclState.PROTECTED
        return {
            document_id: member.revision
            for document_id, member in members.items()
            if not protected
            or caller_is_listed(
                caller=caller, allowed_users=member.allowed_users, reserved_principals=self._reserved_principals
            )
        }

    @staticmethod
    def _group_targets(*, derivatives: list[DocumentSetDerivative]) -> dict[_TargetKey, list[DocumentSetDerivative]]:
        """Group retrievable graph stores by (backend, connection, namespace), keeping library order."""
        targets: dict[_TargetKey, list[DocumentSetDerivative]] = {}
        for derivative in derivatives:
            for store in derivative.graph_stores:
                if not store.retrievable:
                    continue
                key = _TargetKey(store.backend, effective_graph_connection(store.connection), store.namespace)
                members = targets.setdefault(key, [])
                if not members or members[-1] is not derivative:
                    members.append(derivative)
        return targets

    @staticmethod
    def _set_ids(*, members: list[DocumentSetDerivative]) -> set[str]:
        """IDs of the sets that contribute to one target."""
        return {str(derivative.document_set_id) for derivative in members}

    @staticmethod
    def _target_scope(
        *,
        key: _TargetKey,
        members: list[DocumentSetDerivative],
        documents: dict[str, dict[str, str | None]],
        library_id: str,
        caller: str,
    ) -> GraphTargetScope:
        """Give every contributing set its own grant; an unknown set has no inventory and so no documents."""
        grants = tuple(
            SetGrant(
                set_id=str(derivative.document_set_id),
                acl_state=derivative.acl_state.value,
                documents=documents.get(str(derivative.document_set_id), {}),
            )
            for derivative in members
        )
        scope = ReadScope(library_id=library_id, caller=caller, namespace=key.namespace, grants=grants)
        return GraphTargetScope(backend=key.backend, connection=key.connection, scope=scope)

    @staticmethod
    def _unavailable() -> ReadEnvelope[GraphTargetScope]:
        """Withhold every target of the library."""
        return ReadEnvelope(items=(), incomplete=True, reasons=("unavailable",))
