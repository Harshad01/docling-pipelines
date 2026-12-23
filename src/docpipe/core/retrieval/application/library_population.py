# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Which documents of a library a caller may read now, and how many there are."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Set
from dataclasses import dataclass, field

from docpipe.core.assets.derivatives.domain.models.derivative import AclState, DocumentSetDerivative
from docpipe.core.assets.derivatives.domain.ports.derivative_resolver import DerivativeResolverPort
from docpipe.core.operators.graph.domain.ports.library_membership import (
    LibraryMembershipPort,
    MembershipLimitExceededError,
    MembershipUnavailableError,
)
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ReasonCode, merge_reasons
from docpipe.core.retrieval.application.caller_access import visible_revisions
from docpipe.exceptions.docpipe_exceptions import DocpipeException

MAX_POPULATION_DOCUMENTS = 10_000


@dataclass(frozen=True, kw_only=True)
class LibraryDocument:
    """One readable document, the set it is read from and its revision."""

    set_id: str
    document_id: str
    revision: str | None


@dataclass(frozen=True, kw_only=True)
class LibraryPopulation:
    """The readable documents of a library, each ID once.

    ``conflicting_ids`` are documents that two sets hold under different revisions. They count, but neither
    revision can be preferred, so they are not in ``documents``. ``memberships`` holds every readable document of
    every set. A count is None when a set could not be listed.
    """

    documents: tuple[LibraryDocument, ...] = ()
    memberships: frozenset[LibraryDocument] = frozenset()
    conflicting_ids: frozenset[str] = frozenset()
    protected_set_ids: frozenset[str] = frozenset()
    set_counts: Mapping[str, int | None] = field(default_factory=dict)
    reasons: tuple[ReasonCode, ...] = ()

    @property
    def document_count(self) -> int | None:
        """How many different documents the caller may read; None when that is not known."""
        return None if self.reasons else len(self.documents) + len(self.conflicting_ids)

    def still_offers(self, *, documents: Set[LibraryDocument]) -> bool:
        """Whether each document is still readable in its set at the same revision, and in no other revision."""
        return documents <= self.memberships and not any(item.document_id in self.conflicting_ids for item in documents)


class LibraryPopulationReader:
    """Lists a library's documents from the attachment tables, which are the authority on access."""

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

    def read(self, *, library_id: str, caller: str, deadline: CallDeadline) -> LibraryPopulation:
        """Resolve the library again on every call, so a membership or access change shows up at once."""
        try:
            derivatives = self._resolver.list_for_library(library_id=library_id)
        except DocpipeException:
            return LibraryPopulation(reasons=("unavailable",))
        remaining = MAX_POPULATION_DOCUMENTS
        revisions_by_set: dict[str, dict[str, str | None] | None] = {}
        reasons: list[ReasonCode] = []
        for derivative in derivatives:
            set_id = str(derivative.document_set_id)
            try:
                visible, size = self._list_set(
                    derivative=derivative, max_documents=remaining, caller=caller, deadline=deadline
                )
            except MembershipLimitExceededError:
                return LibraryPopulation(
                    set_counts={str(item.document_set_id): None for item in derivatives}, reasons=("candidate_limit",)
                )
            except MembershipUnavailableError:
                revisions_by_set[set_id] = None
                reasons.append("deadline" if deadline.expired() else "unavailable")
                continue
            revisions_by_set[set_id] = visible
            remaining -= size
        memberships = [
            LibraryDocument(set_id=set_id, document_id=document_id, revision=revision)
            for set_id, revisions in revisions_by_set.items()
            for document_id, revision in (revisions or {}).items()
        ]
        documents, conflicting_ids = self._each_once(memberships=memberships)
        return LibraryPopulation(
            documents=documents,
            memberships=frozenset(memberships),
            conflicting_ids=conflicting_ids,
            protected_set_ids=frozenset(
                str(item.document_set_id) for item in derivatives if item.acl_state == AclState.PROTECTED
            ),
            set_counts={key: None if value is None else len(value) for key, value in revisions_by_set.items()},
            reasons=merge_reasons(reasons),
        )

    def _list_set(
        self, *, derivative: DocumentSetDerivative, max_documents: int, caller: str, deadline: CallDeadline
    ) -> tuple[dict[str, str | None], int]:
        """One set's readable documents and its size. A set in an unknown access state is not listed."""
        if derivative.acl_state not in (AclState.PROTECTED, AclState.UNPROTECTED):
            raise MembershipUnavailableError("access state is unknown")
        protected = derivative.acl_state == AclState.PROTECTED
        members = self._membership.list_revisions(
            set_id=str(derivative.document_set_id),
            max_documents=max_documents,
            include_allowed_users=protected,
            deadline=deadline,
        )
        visible = visible_revisions(
            members=members, protected=protected, caller=caller, reserved_principals=self._reserved_principals
        )
        return visible, len(members)

    @staticmethod
    def _each_once(*, memberships: Iterable[LibraryDocument]) -> tuple[tuple[LibraryDocument, ...], frozenset[str]]:
        """Take each ID from the first set that holds it, and set aside IDs with two revisions."""
        first: dict[str, LibraryDocument] = {}
        conflicting: set[str] = set()
        for document in memberships:
            if first.setdefault(document.document_id, document).revision != document.revision:
                conflicting.add(document.document_id)
        documents = tuple(document for key, document in first.items() if key not in conflicting)
        return documents, frozenset(conflicting)
