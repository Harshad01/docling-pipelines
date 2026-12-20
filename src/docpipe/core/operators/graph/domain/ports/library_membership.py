# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Port that lists or counts the documents of one document set, never loading their content."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from docpipe.core.operators.graph.domain.read_contract import CallDeadline


class MembershipUnavailableError(Exception):
    """The inventory of one set cannot be completed: unreadable attachment, deadline reached or a failed read."""


class MembershipLimitExceededError(Exception):
    """The set holds more documents than the caller's remaining document budget."""


@dataclass(frozen=True, kw_only=True)
class MemberDocument:
    """One member document: its ``content:<doc_id_hash>`` revision and, when requested, its current users."""

    revision: str | None
    allowed_users: tuple[str, ...] | None = None


class LibraryMembershipPort(ABC):
    """ID and revision enumeration for the current attachment of a document set."""

    @abstractmethod
    def list_revisions(
        self, *, set_id: str, max_documents: int, include_allowed_users: bool, deadline: CallDeadline
    ) -> dict[str, MemberDocument]:
        """Map each document ID of the set to its member data, in one query.

        The revision is ``content:<doc_id_hash>``, or None when the attachment has no usable hash for that ID
        (missing or duplicated rows). ``allowed_users`` is filled only when ``include_allowed_users`` is true
        and the ID has exactly one row. Document content is never loaded.

        Raises:
            MembershipLimitExceededError: When the set holds more than ``max_documents`` documents.
            MembershipUnavailableError: When the inventory cannot be completed.
        """

    @abstractmethod
    def count_documents(self, *, set_id: str, deadline: CallDeadline) -> int:
        """Return how many documents the set holds, without listing IDs or revisions.

        Raises:
            MembershipUnavailableError: When the count cannot be completed.
        """
