# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Narrow port for exact reads of one attachment row and one of its chunks."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from docpipe.core.operators.graph.domain.read_contract import CallDeadline


class SourceReadError(Exception):
    """The attachment row or chunk cannot be read unambiguously, or the deadline is reached."""


@dataclass(frozen=True, kw_only=True)
class SourceRow:
    """Access and revision state of one attachment row, without any content."""

    revision: str | None
    allowed_users: tuple[str, ...] | None


class SourceChunkReadPort(ABC):
    """Exact reads from the current attachment of a document set."""

    @abstractmethod
    def read_source_row(self, *, set_id: str, document_id: str, deadline: CallDeadline) -> SourceRow | None:
        """Return the row's revision and current ``allowed_users``, or None when the ID has no row.

        Raises:
            SourceReadError: When the row is duplicated or the attachment cannot be read.
        """

    @abstractmethod
    def read_chunk_text(
        self, *, set_id: str, document_id: str, chunk_sequence_number: int, deadline: CallDeadline
    ) -> str | None:
        """Return the text of the chunk at ``chunk_sequence_number``, or None when the sequence is absent.

        Raises:
            SourceReadError: When the row is missing or duplicated, the sequence is ambiguous
                or the chunk store cannot be read.
        """
