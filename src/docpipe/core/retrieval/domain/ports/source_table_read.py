# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Port that reads the stored native tables of authorized documents of one document set."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from docpipe.core.operators.graph.domain.ports.source_chunk_read import SourceRow
from docpipe.core.operators.graph.domain.read_contract import CallDeadline


@dataclass(frozen=True, kw_only=True)
class DocumentTables:
    """The native tables of one document, or None when they cannot be read for this caller."""

    document_id: str
    document_name: str | None = None
    tables: tuple[Mapping[str, Any], ...] | None = None


class SourceTableReadPort(ABC):
    """Reads ``structure.tables`` entries from the current attachment of a document set."""

    @abstractmethod
    def iter_tables(
        self,
        *,
        set_id: str,
        document_ids: Sequence[str],
        is_authorized: Callable[[str, SourceRow], bool],
        deadline: CallDeadline,
    ) -> Iterator[DocumentTables]:
        """Yield one entry per requested ID, in order.

        ``is_authorized`` gets the document ID and its access row. It is asked before any content is selected
        and again for the row that carries the content. ``tables`` is None when it refuses, when the row is
        missing, duplicated or malformed, or when a chunk was stored without native structure.

        Raises:
            SourceReadError: When the set cannot be read or the deadline is reached.
        """
