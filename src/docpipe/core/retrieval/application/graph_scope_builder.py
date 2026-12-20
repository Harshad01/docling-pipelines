# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Builds trusted per-target graph scopes from a library's resolved derivatives and set attachments."""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

from docpipe.core.assets.derivatives.domain.models.derivative import AclState, DocumentSetDerivative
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

DEFAULT_CONNECTION = "default"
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
    attachment names the caller. The size bound counts every document of every member set, graph or not.
    An incomplete inventory of any contributing set removes that whole target, and a library over the
    bound or past the deadline removes every target. A partial inventory is never used.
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
            documents, failed_sets = self._read_inventories(
                derivatives=derivatives, targets=targets, caller=caller, deadline=deadline
            )
        except MembershipLimitExceededError:
            return self._unavailable()
        if deadline.expired():
            return self._unavailable()
        available = [
            self._target_scope(key=key, members=members, documents=documents, library_id=library_id, caller=caller)
            for key, members in targets.items()
            if not failed_sets.intersection(self._set_ids(members=members))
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
        """Walk every member set once against one document budget for the whole library.

        Sets that grant documents are listed; all others (no graph, unknown ACL) are only counted.
        """
        contributing = {set_id for members in targets.values() for set_id in self._set_ids(members=members)}
        documents: dict[str, dict[str, str | None]] = {}
        failed: set[str] = set()
        remaining = MAX_LIBRARY_DOCUMENTS
        for derivative in derivatives:
            set_id = str(derivative.document_set_id)
            if set_id in documents or set_id in failed:
                continue
            lists_documents = set_id in contributing and derivative.acl_state in _KNOWN_ACL_STATES
            try:
                if lists_documents:
                    members = self._membership.list_revisions(
                        set_id=set_id,
                        max_documents=remaining,
                        include_allowed_users=derivative.acl_state == AclState.PROTECTED,
                        deadline=deadline,
                    )
                    documents[set_id] = self._visible(members=members, derivative=derivative, caller=caller)
                    remaining -= len(members)
                else:
                    remaining -= self._membership.count_documents(set_id=set_id, deadline=deadline)
            except MembershipUnavailableError:
                if lists_documents:
                    failed.add(set_id)
                continue
            if remaining < 0:
                raise MembershipLimitExceededError("library holds more documents than the interim bound")
        return documents, failed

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
                key = _TargetKey(store.backend, store.connection or DEFAULT_CONNECTION, store.namespace)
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
