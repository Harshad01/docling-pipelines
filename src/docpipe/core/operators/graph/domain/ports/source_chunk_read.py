# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Narrow port for the exact, access-checked read of one chunk of one attachment row."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial

from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ChunkRef


class SourceReadError(Exception):
    """The attachment row or chunk cannot be read unambiguously, or the deadline is reached."""


@dataclass(frozen=True, kw_only=True)
class SourceRow:
    """Access and revision state of one attachment row, without any content."""

    revision: str | None
    allowed_users: tuple[str, ...] | None


@dataclass(frozen=True, kw_only=True)
class ChunkEvidence:
    """Exact chunk text and nullable citation provenance from one authorized attachment row."""

    text: str
    pages: tuple[int, ...] | None = None
    document_name: str | None = None
    document_location: str | None = None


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
        """Return the chunk text of one row, or None when that row is not authorized for the caller.

        ``is_authorized`` first judges the row's revision and current ``allowed_users`` read without any chunk
        column. Only an accepted row has its chunks selected, and the row that carries them is judged again,
        so text from a row that changed in between is discarded. ``is_authorized`` may therefore be called
        twice. None means: no row for the ID, ``is_authorized`` refused it, or the sequence is absent.

        Raises:
            SourceReadError: When the row is duplicated, the stored row or chunks are malformed,
                the store cannot be read or the deadline is reached.
        """

    @abstractmethod
    def read_authorized_chunk_evidence(
        self,
        *,
        set_id: str,
        document_id: str,
        chunk_sequence_number: int,
        is_authorized: Callable[[SourceRow], bool],
        deadline: CallDeadline,
    ) -> ChunkEvidence | None:
        """Return exact chunk text and nullable citation provenance for one authorized row.

        Follows the same two-step guard as ``read_authorized_chunk``: chunks and document metadata are
        selected only after ``is_authorized`` accepts the access row, and the carrying row is judged again.
        Missing or unreadable native pages, document name or document location yield None rather than an
        error. None means: no row for the ID, ``is_authorized`` refused it, or the sequence is absent.

        Raises:
            SourceReadError: When the row is duplicated, the stored row or chunks are malformed,
                the store cannot be read or the deadline is reached.
        """

    def read_authorized_chunks(
        self,
        *,
        set_id: str,
        chunks: Sequence[ChunkRef],
        is_authorized: Callable[[str, SourceRow], bool],
        deadline: CallDeadline,
    ) -> dict[ChunkRef, ChunkEvidence]:
        """Return the evidence of every chunk that can be read, under the guard of ``read_authorized_chunk_evidence``.

        ``is_authorized`` also gets the document ID. A chunk is left out when its document is refused, duplicated
        or malformed, or when the sequence is absent; the other chunks are not affected. A store that can read
        many rows with one query overrides this.

        Raises:
            SourceReadError: When the store cannot be read or the deadline is reached.
        """
        found = {}
        for chunk in chunks:
            try:
                evidence = self.read_authorized_chunk_evidence(
                    set_id=set_id,
                    document_id=chunk.document_id,
                    chunk_sequence_number=chunk.chunk_sequence_number,
                    is_authorized=partial(is_authorized, chunk.document_id),
                    deadline=deadline,
                )
            except SourceReadError:
                if deadline.expired():
                    raise
                continue
            if evidence is not None:
                found[chunk] = evidence
        return found
