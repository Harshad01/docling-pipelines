# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Narrow ID/revision and exact chunk reads over a document set's current attachment table.

The two ports never load a whole table and never use ``preview_data``: membership selects only the
``id`` and ``doc_id_hash`` columns, and the exact reads address one document by ``id``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator
from typing import Any, NoReturn

from docpipe.core.assets.common.domain.ports.attachment_repository import AttachmentRepository
from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.graph.domain.models import CONTENT_REVISION_PREFIX
from docpipe.core.operators.graph.domain.ports.library_membership import (
    LibraryMembershipPort,
    MembershipLimitExceededError,
    MembershipUnavailableError,
)
from docpipe.core.operators.graph.domain.ports.source_chunk_read import (
    SourceChunkReadPort,
    SourceReadError,
    SourceRow,
)
from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.storage.interfaces.table_storage_port import TableStoragePort
from docpipe.utils.core.memmap_file_utils import yield_chunks_from_file

_ID_COLUMN = OperatorConstants.Columns.ID
_HASH_COLUMN = OperatorConstants.Columns.DOC_ID_HASH_DEFAULT
_USERS_COLUMN = OperatorConstants.Columns.ALLOWED_USERS
_CHUNKS_COLUMN = OperatorConstants.Columns.CHUNKED_CONTENT
_TABLE_NAME = re.compile(r"^\w+$")


class _AttachmentUnreadableError(Exception):
    """Internal: the attachment, its table or a row cannot be read. Public methods translate it."""


class DuckDBSourceReader(LibraryMembershipPort, SourceChunkReadPort):
    """Reads document IDs, revisions, access state and exact chunks from a set's attachment table."""

    def __init__(self, *, table_storage: TableStoragePort, attachment_repository: AttachmentRepository) -> None:
        self._storage = table_storage
        self._attachments = attachment_repository

    def list_revisions(self, *, set_id: str, max_documents: int, deadline: CallDeadline) -> dict[str, str | None]:
        """Select only ``id`` and ``doc_id_hash``; one extra row detects that the budget is exceeded."""
        try:
            table, columns = self._open(set_id=set_id, deadline=deadline)
            hash_column = self._column_or_null(columns=columns, name=_HASH_COLUMN)
            rows = self._query(
                query=f'SELECT "id", {hash_column} AS doc_id_hash FROM "{table}" ORDER BY "id" LIMIT ?',  # nosec B608
                params=[max_documents + 1],
                deadline=deadline,
            )
        except _AttachmentUnreadableError as error:
            raise MembershipUnavailableError("document set attachment cannot be read") from error
        if len(rows) > max_documents:
            raise MembershipLimitExceededError("document set holds more documents than the remaining budget")
        return self._revisions(rows=rows)

    def read_source_row(self, *, set_id: str, document_id: str, deadline: CallDeadline) -> SourceRow | None:
        """Read the revision and current ``allowed_users`` of one document, never its chunks."""
        try:
            rows = self._select_document(
                set_id=set_id, document_id=document_id, wanted=(_HASH_COLUMN, _USERS_COLUMN), deadline=deadline
            )
            if len(rows) > 1:
                self._unreadable("document has more than one attachment row")
            return self._source_row(row=rows[0]) if rows else None
        except (_AttachmentUnreadableError, ValueError) as error:
            raise SourceReadError("attachment row cannot be read") from error

    def read_chunk_text(
        self, *, set_id: str, document_id: str, chunk_sequence_number: int, deadline: CallDeadline
    ) -> str | None:
        """Load the chunk list of one document only and return the text at ``chunk_sequence_number``."""
        try:
            rows = self._select_document(
                set_id=set_id, document_id=document_id, wanted=(_CHUNKS_COLUMN,), deadline=deadline
            )
            if len(rows) != 1:
                self._unreadable("document has no unique attachment row")
            return self._chunk_text(chunks=self._chunks(value=rows[0][_CHUNKS_COLUMN]), sequence=chunk_sequence_number)
        except (_AttachmentUnreadableError, OSError, ValueError) as error:
            raise SourceReadError("attachment chunk cannot be read") from error

    def _open(self, *, set_id: str, deadline: CallDeadline) -> tuple[str, set[str]]:
        """Return the attachment's validated table name and its column names, which include ``id``."""
        try:
            reference = self._attachments.get(asset_id=set_id)
        except DocpipeException as error:
            raise _AttachmentUnreadableError("attachment lookup failed") from error
        table = None if reference is None else reference.details.get("table_name")
        if not isinstance(table, str) or not _TABLE_NAME.match(table):
            self._unreadable("attachment has no usable table")
        rows = self._query(
            query="SELECT column_name FROM information_schema.columns WHERE table_name = ?",
            params=[table],
            deadline=deadline,
        )
        columns = {row["column_name"] for row in rows}
        if _ID_COLUMN not in columns:
            self._unreadable("attachment table does not exist or has no id column")
        return table, columns

    def _select_document(
        self, *, set_id: str, document_id: str, wanted: tuple[str, ...], deadline: CallDeadline
    ) -> list[dict[str, Any]]:
        """Select ``wanted`` columns for one ID, with absent columns read as NULL; two rows at most."""
        table, columns = self._open(set_id=set_id, deadline=deadline)
        selected = ", ".join(f"{self._column_or_null(columns=columns, name=name)} AS {name}" for name in wanted)
        return self._query(
            query=f'SELECT {selected} FROM "{table}" WHERE "id" = ? LIMIT 2',  # nosec B608 - names are validated
            params=[document_id],
            deadline=deadline,
        )

    def _query(self, *, query: str, params: list[Any], deadline: CallDeadline) -> list[dict[str, Any]]:
        """Run one read query, refusing to start once the call deadline is reached."""
        if deadline.expired():
            self._unreadable("deadline reached")
        try:
            return self._storage.execute_query(query=query, params=params).to_pylist()
        except DocpipeException as error:
            raise _AttachmentUnreadableError("storage query failed") from error

    @staticmethod
    def _unreadable(reason: str) -> NoReturn:
        """Fail with the internal error that the public methods translate into their port error."""
        raise _AttachmentUnreadableError(reason)

    @staticmethod
    def _column_or_null(*, columns: Iterable[str], name: str) -> str:
        """Quote a column that exists, or select NULL so older tables without it read as missing data."""
        return f'"{name}"' if name in columns else "NULL"

    @staticmethod
    def _revision(*, doc_hash: Any) -> str | None:
        """Build ``content:<doc_id_hash>`` from the raw hash, matching the revision stored in graph rows."""
        if isinstance(doc_hash, str) and doc_hash.strip():
            return f"{CONTENT_REVISION_PREFIX}{doc_hash}"
        return None

    @staticmethod
    def _revisions(*, rows: list[dict[str, Any]]) -> dict[str, str | None]:
        """Map IDs to revisions; an ID that appears twice has no provable revision."""
        revisions: dict[str, str | None] = {}
        repeated: set[str] = set()
        for row in rows:
            document_id = row["id"]
            if document_id is None:
                continue
            if document_id in revisions:
                repeated.add(document_id)
            revisions[document_id] = DuckDBSourceReader._revision(doc_hash=row["doc_id_hash"])
        return {key: None if key in repeated else value for key, value in revisions.items()}

    @staticmethod
    def _source_row(*, row: dict[str, Any]) -> SourceRow:
        """Convert one selected row into its revision and ``allowed_users`` tuple."""
        users = DuckDBSourceReader._json_value(value=row[_USERS_COLUMN])
        if users is not None and not isinstance(users, list):
            raise ValueError("allowed_users is not a list")
        return SourceRow(
            revision=DuckDBSourceReader._revision(doc_hash=row[_HASH_COLUMN]),
            allowed_users=None if users is None else tuple(str(user) for user in users),
        )

    @staticmethod
    def _json_value(*, value: Any) -> Any:
        """The table storage keeps list and struct columns as JSON text; other stores may return objects."""
        return json.loads(value) if isinstance(value, str) else value

    @staticmethod
    def _chunks(*, value: Any) -> Iterator[Any]:
        """Iterate the stored chunks, inline or from the chunk file the row points to."""
        parsed = DuckDBSourceReader._json_value(value=value)
        if isinstance(parsed, dict):
            path = parsed.get(DocpipeConstants.CHUNKS_MEMMAP_FILE)
            if not path:
                raise ValueError("chunk reference has no file path")
            return (json.loads(serialized) for serialized in yield_chunks_from_file(path))
        if isinstance(parsed, list):
            return iter(parsed)
        raise ValueError("row has no chunks")

    @staticmethod
    def _chunk_text(*, chunks: Iterator[Any], sequence: int) -> str | None:
        """Return the text of the one chunk with ``sequence``; two chunks with it are ambiguous."""
        matches = [
            chunk
            for chunk in chunks
            if isinstance(chunk, dict) and chunk.get(OperatorConstants.Columns.CHUNK_SEQUENCE_NUMBER) == sequence
        ]
        if len(matches) > 1:
            raise ValueError("chunk sequence is not unique")
        text = matches[0].get(OperatorConstants.Columns.CHUNK) if matches else None
        return text if isinstance(text, str) else None
