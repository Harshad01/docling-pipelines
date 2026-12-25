# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""What a vector search needs to know about one store, and the port that runs the search."""

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, ClassVar

from docpipe.core.retrieval.domain.agent_run import VectorHit


@dataclass(frozen=True, kw_only=True)
class VectorSearchTarget:
    """One routable vector store of one document set.

    ``acl_field`` is the index field that lists the users allowed to read a row. It is None only for a set
    that is not access protected. ``name_field`` is None when the index has no known column for the document
    name. ``connection`` holds credentials, so it stays out of ``repr``.
    """

    set_id: str
    provider: str
    index_name: str
    connection: Mapping[str, Any] = field(repr=False)
    document_id_field: str
    text_field: str
    vector_field: str
    acl_field: str | None
    embedding_provider: str
    embedding_model_id: str
    sparse_field: str | None = None
    name_field: str | None = None

    @property
    def output_fields(self) -> list[str]:
        """The fields of a row that make a hit."""
        fields = [self.document_id_field, self.text_field]
        return fields if self.name_field is None else [*fields, self.name_field]


class VectorSearchPort(ABC):
    """A nearest-neighbour search over one provider's indexes."""

    provider: ClassVar[str]
    supports_acl_filter: ClassVar[bool]

    @abstractmethod
    def search(
        self,
        *,
        target: VectorSearchTarget,
        query_vector: Sequence[float],
        limit: int,
        caller: str,
        timeout_seconds: float,
        query_text: str = "",
        document_id: str | None = None,
    ) -> list[VectorHit]:
        """Return at most ``limit`` hits, best first, of one document when ``document_id`` is given.

        When ``target.acl_field`` is set, the caller's access check is part of the query itself, so a row the
        caller may not read is never returned. The document limit is part of the query as well. There is no unfiltered
        fallback.

        Raises:
            Exception: Any store failure, unchanged. The caller reports it as an unavailable store.
        """
