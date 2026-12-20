# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""OpenSearch reader for one exactly identified chunk.

The identity fields named in the request must be exact-value fields (``keyword`` or numeric), as the target
documents them. The read is a single filter-context query, so nothing is scored and nothing is ranked. The
ACL filter of a protected set is part of that same query. Every returned row is checked against the requested
identity, and a row that does not match exactly means a mapped field is analyzed, so the read fails closed.
"""

from __future__ import annotations

from typing import Any, ClassVar

from opensearchpy import OpenSearch
from opensearchpy.exceptions import OpenSearchException

from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.retrieval.domain.ports.vector_chunk_read import (
    AclFilter,
    ExactChunkRequest,
    VectorChunkReadPort,
    VectorReadError,
)
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

# Two rows are enough to tell a unique chunk from a duplicate.
_MAX_ROWS = 2


class OpenSearchChunkReader(VectorChunkReadPort):
    """Reads one chunk from an OpenSearch index through a client the caller has already connected."""

    supports_acl_filter: ClassVar[bool] = True

    def __init__(self, *, client: OpenSearch) -> None:
        """Take a client that makes one attempt per call; the whole read must fit in one deadline."""
        transport = client.transport
        if transport.max_retries != 0 or transport.retry_on_timeout or transport.retry_on_status:
            raise ValueError(
                "The OpenSearch client retries requests; create it with max_retries=0, "
                "retry_on_timeout=False and retry_on_status=()"
            )
        self._client = client

    def read_exact_chunk(self, *, request: ExactChunkRequest, deadline: CallDeadline) -> str | None:
        """Run the one filter query within the remaining deadline and return the text of the single exact row."""
        remaining_seconds = deadline.remaining()
        if remaining_seconds <= 0.0:
            raise VectorReadError("The deadline was reached before the vector index was read")
        try:
            response = self._client.search(
                index=request.index,
                body=self._build_body(request=request, timeout_seconds=remaining_seconds),
                request_timeout=remaining_seconds,
            )
        except OpenSearchException as exc:
            # The driver message can name the host or a credential, so only its type is logged.
            logger.debug("The vector index read failed: %s", type(exc).__name__)
            raise VectorReadError("The vector index could not be read") from None
        return self._single_text(request=request, rows=response["hits"]["hits"])

    @staticmethod
    def _build_body(*, request: ExactChunkRequest, timeout_seconds: float) -> dict[str, Any]:
        """A filter-only query on every identity field, plus the ACL field for a protected set."""
        fields = request.fields
        filters: list[dict[str, Any]] = [
            {"term": {fields.document_id: request.document_id}},
            {"term": {fields.chunk_sequence_number: request.chunk_sequence_number}},
            {"term": {fields.revision: request.source_revision}},
            {"term": {fields.set_scope: request.set_id}},
        ]
        source_fields = [
            fields.document_id,
            fields.chunk_sequence_number,
            fields.revision,
            fields.set_scope,
            fields.text,
        ]
        if request.acl is not None:
            filters.append({"term": {request.acl.field: request.acl.user}})
            source_fields.append(request.acl.field)
        return {
            "size": _MAX_ROWS,
            "timeout": f"{max(1, int(timeout_seconds * 1000))}ms",
            "_source": source_fields,
            "query": {"bool": {"filter": filters}},
        }

    @staticmethod
    def _single_text(*, request: ExactChunkRequest, rows: list[dict[str, Any]]) -> str | None:
        """Return the text of the one exactly matching row; None when there is none or it holds no text."""
        sources = [row.get("_source") or {} for row in rows]
        if not all(OpenSearchChunkReader._is_exact(request=request, source=source) for source in sources):
            raise VectorReadError("A mapped identity field of the vector index is not an exact-value field")
        if len(sources) > 1:
            raise VectorReadError("The vector index holds more than one row for the chunk identity")
        if not sources:
            return None
        text = sources[0].get(request.fields.text)
        return text if isinstance(text, str) else None

    @staticmethod
    def _is_exact(*, request: ExactChunkRequest, source: dict[str, Any]) -> bool:
        """True when the returned row holds exactly the requested identity values."""
        fields = request.fields
        sequence = source.get(fields.chunk_sequence_number)
        return (
            source.get(fields.document_id) == request.document_id
            and isinstance(sequence, int)
            and not isinstance(sequence, bool)
            and sequence == request.chunk_sequence_number
            and source.get(fields.revision) == request.source_revision
            and source.get(fields.set_scope) == request.set_id
            and (request.acl is None or OpenSearchChunkReader._lists_user(source=source, acl=request.acl))
        )

    @staticmethod
    def _lists_user(*, source: dict[str, Any], acl: AclFilter) -> bool:
        """True when the stored ACL value is the user or a list holding the user, word for word."""
        stored = source.get(acl.field)
        return stored == acl.user or (isinstance(stored, list) and acl.user in stored)
