# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Narrow port for the exact, access-checked read of one chunk of one attachment row."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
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
    def read_authorized_chunk(
        self,
        *,
        set_id: str,
        document_id: str,
        chunk_sequence_number: int,
        is_authorized: Callable[[SourceRow], bool],
        deadline: CallDeadline,
    ) -> str | None:
        """Return the chunk text of one row, or None when that same row is not authorized for the caller.

        The row is read once. ``is_authorized`` sees its revision and current ``allowed_users`` before any
        chunk content is resolved, so the access decision and the text always come from one row.
        None means: no row for the ID, ``is_authorized`` refused it, or the sequence is absent.

        Raises:
            SourceReadError: When the row is duplicated, the stored row or chunks are malformed,
                the store cannot be read or the deadline is reached.
        """
