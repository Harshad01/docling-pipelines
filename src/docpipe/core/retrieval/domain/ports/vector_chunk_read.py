# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Port for reading one exactly identified chunk from a vector index.

Never a similarity search: the request names every identity field, and the reader returns a chunk
only when one stored row matches all of them.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import ClassVar

from docpipe.core.operators.graph.domain.read_contract import CallDeadline


class VectorReadError(Exception):
    """The index cannot answer unambiguously: it failed, timed out, or holds duplicate rows for the identity."""


@dataclass(frozen=True, kw_only=True)
class ExactChunkFields:
    """Index field names that carry one chunk's identity and text. Every one is documented for the target."""

    document_id: str
    chunk_sequence_number: str
    revision: str
    set_scope: str
    text: str


@dataclass(frozen=True, kw_only=True)
class AclFilter:
    """Restricts the read to rows whose ``field`` lists ``user``."""

    field: str
    user: str


@dataclass(frozen=True, kw_only=True)
class ExactChunkRequest:
    """One chunk to read: the index, its documented fields and the identity values to match."""

    index: str
    fields: ExactChunkFields
    document_id: str
    chunk_sequence_number: int
    source_revision: str
    set_id: str
    acl: AclFilter | None


class VectorChunkReadPort(ABC):
    """Exact chunk reads from one vector store."""

    # A protected set may be read only when the store can apply an ACL filter inside the read itself.
    supports_acl_filter: ClassVar[bool] = False

    @abstractmethod
    def read_exact_chunk(self, *, request: ExactChunkRequest, deadline: CallDeadline) -> str | None:
        """Return the stored text of the single row matching every identity value, or None.

        None means no row matches, or the matching row holds no text. The ACL filter, when requested, is part
        of the read, never applied to its result.

        Raises:
            VectorReadError: When more than one row matches, the store fails or the deadline is reached.
        """
