# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Port that lists the document ID and revision pairs of one document set, never its content."""

from __future__ import annotations

from abc import ABC, abstractmethod

from docpipe.core.operators.graph.domain.read_contract import CallDeadline


class MembershipUnavailableError(Exception):
    """The inventory of one set cannot be completed: unreadable attachment, deadline reached or a failed read."""


class MembershipLimitExceededError(MembershipUnavailableError):
    """The set holds more documents than the caller's remaining document budget."""


class LibraryMembershipPort(ABC):
    """ID and revision enumeration for the current attachment of a document set."""

    @abstractmethod
    def list_revisions(self, *, set_id: str, max_documents: int, deadline: CallDeadline) -> dict[str, str | None]:
        """Map each document ID of the set to ``content:<doc_id_hash>``.

        The revision is None when the attachment has no usable hash for that ID (missing or duplicated rows).
        Document content is never loaded.

        Raises:
            MembershipLimitExceededError: When the set holds more than ``max_documents`` documents.
            MembershipUnavailableError: When the inventory cannot be completed.
        """
