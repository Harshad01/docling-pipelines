# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Port that reads the stored cards of authorized documents of one document set."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from docpipe.core.operators.graph.domain.ports.source_chunk_read import SourceRow
from docpipe.core.operators.graph.domain.read_contract import CallDeadline


@dataclass(frozen=True, kw_only=True)
class DocumentCard:
    """A document's name and what extraction wrote about it. A value that the card does not have is None."""

    document_id: str
    document_name: str | None = None
    kind: str | None = None
    title: str | None = None
    summary: str | None = None


class SourceCardReadPort(ABC):
    """Reads document cards from the current attachment of a document set."""

    @abstractmethod
    def read_cards(
        self,
        *,
        set_id: str,
        document_ids: Sequence[str],
        is_authorized: Callable[[str, SourceRow], bool],
        deadline: CallDeadline,
    ) -> list[DocumentCard | None]:
        """Return one entry per requested ID, in order.

        ``is_authorized`` gets the document ID and its access row. It is asked before any card is selected and
        again for the row that carries the card. The entry is None when it refuses, or when the row is missing,
        duplicated or has a malformed access list. A document whose card is missing or malformed still has an entry.

        Raises:
            SourceReadError: When the set cannot be read or the deadline is reached.
        """
