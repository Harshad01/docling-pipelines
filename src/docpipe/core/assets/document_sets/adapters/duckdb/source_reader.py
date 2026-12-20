# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Narrow ID/revision and exact chunk reads over a document set's current attachment table.

The two ports never load a whole table and never use ``preview_data``: membership selects only the
``id``, ``doc_id_hash`` and ``allowed_users`` columns, and the exact reads address one document by ``id``.
A chunk column is selected only for a row that passed the caller's guard.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Iterator
from typing import Any

from docpipe.core.assets.common.domain.ports.attachment_repository import AttachmentRepository
from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.graph.domain.models import CONTENT_REVISION_PREFIX
from docpipe.core.operators.graph.domain.ports.library_membership import (
    LibraryMembershipPort,
    MemberDocument,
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

    def list_revisions(
        self, *, set_id: str, max_documents: int, include_allowed_users: bool, deadline: CallDeadline
    ) -> dict[str, MemberDocument]:
        """Select only ``id``, ``doc_id_hash`` and, on request, ``allowed_users``; one extra row detects overage."""
        try:
            table, columns = self._open(set_id=set_id, deadline=deadline)
            hash_column = self._column_or_null(columns=columns, name=_HASH_COLUMN)
            users_column = (
                self._column_or_null(columns=columns, name=_USERS_COLUMN) if include_allowed_users else "NULL"
            )
            rows = self._query(
                query=(
                    f'SELECT "id", {hash_column} AS doc_id_hash, {users_column} AS allowed_users '  # nosec B608
                    f'FROM "{table}" ORDER BY "id" LIMIT ?'
                ),
                params=[max_documents + 1],
                deadline=deadline,
            )
            if len(rows) > max_documents:
                raise MembershipLimitExceededError("document set holds more documents than the remaining budget")
            return self._members(rows=rows)
        except (_AttachmentUnreadableError, ValueError) as error:
            raise MembershipUnavailableError("document set attachment cannot be read") from error

    def count_documents(self, *, set_id: str, deadline: CallDeadline) -> int:
        """Count the rows of the attachment table; no ID, hash or content column is selected."""
        try:
            table, _ = self._open(set_id=set_id, deadline=deadline)
            rows = self._query(
                query=f'SELECT COUNT(*) AS document_count FROM "{table}"',  # nosec B608 - name is validated
                params=[],
                deadline=deadline,
            )
        except _AttachmentUnreadableError as error:
            raise MembershipUnavailableError("document set attachment cannot be read") from error
        return int(rows[0]["document_count"])

    def read_authorized_chunk(
        self,
        *,
        set_id: str,
        document_id: str,
        chunk_sequence_number: int,
        is_authorized: Callable[[SourceRow], bool],
        deadline: CallDeadline,
    ) -> str | None:
        """Return one chunk's text, selecting the chunk column only for a row ``is_authorized`` accepts.

        Storage gives no transaction across two selects, so the row that carries the chunks is judged
        again; a row that changed in between is refused and its text discarded.
        """
        try:
            table, columns = self._open(set_id=set_id, deadline=deadline)
            access_row = self._read_access(table=table, columns=columns, document_id=document_id, deadline=deadline)
            if access_row is None or not is_authorized(self._source_row(row=access_row)):
                return None
            chunk_row = self._read_access_and_chunks(
                table=table, columns=columns, document_id=document_id, deadline=deadline
            )
            if chunk_row is None or not is_authorized(self._source_row(row=chunk_row)):
                return None
            chunks = self._chunks(value=chunk_row[_CHUNKS_COLUMN], deadline=deadline)
            text = self._chunk_text(chunks=chunks, sequence=chunk_sequence_number)
            if deadline.expired():
                raise _AttachmentUnreadableError("deadline reached")
            return text
        except (_AttachmentUnreadableError, OSError, ValueError) as error:
            raise SourceReadError("attachment chunk cannot be read") from error

    def _open(self, *, set_id: str, deadline: CallDeadline) -> tuple[str, set[str]]:
        """Return the attachment's validated table name and its column names, which include ``id``."""
        if deadline.expired():
            raise _AttachmentUnreadableError("deadline reached")
        try:
            reference = self._attachments.get(asset_id=set_id)
        except DocpipeException as error:
            raise _AttachmentUnreadableError("attachment lookup failed") from error
        table = None if reference is None else reference.details.get("table_name")
        if not isinstance(table, str) or not _TABLE_NAME.match(table):
            raise _AttachmentUnreadableError("attachment has no usable table")
        rows = self._query(
            query="SELECT column_name FROM information_schema.columns WHERE table_name = ?",
            params=[table],
            deadline=deadline,
        )
        columns = {row["column_name"] for row in rows}
        if _ID_COLUMN not in columns:
            raise _AttachmentUnreadableError("attachment table does not exist or has no id column")
        return table, columns

    def _read_access(
        self, *, table: str, columns: set[str], document_id: str, deadline: CallDeadline
    ) -> dict[str, Any] | None:
        """Select only the revision and users of one row; no chunk column is part of this query."""
        hash_column = self._column_or_null(columns=columns, name=_HASH_COLUMN)
        users_column = self._column_or_null(columns=columns, name=_USERS_COLUMN)
        rows = self._query(
            query=(
                f"SELECT {hash_column} AS doc_id_hash, {users_column} AS allowed_users "  # nosec B608
                f'FROM "{table}" WHERE "id" = ? LIMIT 2'
            ),
            params=[document_id],
            deadline=deadline,
        )
        return self._single_row(rows=rows)

    def _read_access_and_chunks(
        self, *, table: str, columns: set[str], document_id: str, deadline: CallDeadline
    ) -> dict[str, Any] | None:
        """Select the revision, users and chunk column of one row together, so they describe the same row."""
        hash_column = self._column_or_null(columns=columns, name=_HASH_COLUMN)
        users_column = self._column_or_null(columns=columns, name=_USERS_COLUMN)
        chunks_column = self._column_or_null(columns=columns, name=_CHUNKS_COLUMN)
        rows = self._query(
            query=(
                f"SELECT {hash_column} AS doc_id_hash, {users_column} AS allowed_users, "  # nosec B608
                f'{chunks_column} AS chunked_content FROM "{table}" WHERE "id" = ? LIMIT 2'
            ),
            params=[document_id],
            deadline=deadline,
        )
        return self._single_row(rows=rows)

    def _query(self, *, query: str, params: list[Any], deadline: CallDeadline) -> list[dict[str, Any]]:
        """Run one read query; the deadline must hold before it starts and after its rows arrive."""
        if deadline.expired():
            raise _AttachmentUnreadableError("deadline reached")
        try:
            rows = self._storage.execute_query(query=query, params=params).to_pylist()
        except DocpipeException as error:
            raise _AttachmentUnreadableError("storage query failed") from error
        if deadline.expired():
            raise _AttachmentUnreadableError("deadline reached")
        return rows

    @staticmethod
    def _column_or_null(*, columns: Iterable[str], name: str) -> str:
        """Quote a column that exists, or select NULL so older tables without it read as missing data."""
        return f'"{name}"' if name in columns else "NULL"

    @staticmethod
    def _single_row(*, rows: list[dict[str, Any]]) -> dict[str, Any] | None:
        """Return the only row, None when there is none; two rows for one ID cannot be told apart."""
        if len(rows) > 1:
            raise _AttachmentUnreadableError("document has more than one attachment row")
        return rows[0] if rows else None

    @staticmethod
    def _revision(*, doc_hash: Any) -> str | None:
        """Build ``content:<doc_id_hash>`` from the raw hash, matching the revision stored in graph rows."""
        if isinstance(doc_hash, str) and doc_hash.strip():
            return f"{CONTENT_REVISION_PREFIX}{doc_hash}"
        return None

    @staticmethod
    def _members(*, rows: list[dict[str, Any]]) -> dict[str, MemberDocument]:
        """Map IDs to member data; an ID that appears twice has no provable revision and no users."""
        members: dict[str, MemberDocument] = {}
        repeated: set[str] = set()
        for row in rows:
            document_id = row["id"]
            if document_id is None:
                continue
            if document_id in members:
                repeated.add(document_id)
            members[document_id] = MemberDocument(
                revision=DuckDBSourceReader._revision(doc_hash=row["doc_id_hash"]),
                allowed_users=DuckDBSourceReader._users(value=row["allowed_users"]),
            )
        return {key: MemberDocument(revision=None) if key in repeated else value for key, value in members.items()}

    @staticmethod
    def _users(*, value: Any) -> tuple[str, ...] | None:
        """Parse a stored ``allowed_users`` value; anything but a list of strings is malformed."""
        users = DuckDBSourceReader._json_value(value=value)
        if users is None:
            return None
        if not isinstance(users, list) or not all(isinstance(user, str) for user in users):
            raise ValueError("allowed_users is not a list of strings")
        return tuple(users)

    @staticmethod
    def _source_row(*, row: dict[str, Any]) -> SourceRow:
        """Convert one selected row into its revision and ``allowed_users`` tuple."""
        return SourceRow(
            revision=DuckDBSourceReader._revision(doc_hash=row[_HASH_COLUMN]),
            allowed_users=DuckDBSourceReader._users(value=row[_USERS_COLUMN]),
        )

    @staticmethod
    def _json_value(*, value: Any) -> Any:
        """The table storage keeps list and struct columns as JSON text; other stores may return objects."""
        return json.loads(value) if isinstance(value, str) else value

    @staticmethod
    def _chunks(*, value: Any, deadline: CallDeadline) -> Iterator[Any]:
        """Iterate the stored chunks, inline or from the chunk file the row points to."""
        parsed = DuckDBSourceReader._json_value(value=value)
        if isinstance(parsed, dict):
            path = parsed.get(DocpipeConstants.CHUNKS_MEMMAP_FILE)
            if not isinstance(path, str) or not path:
                raise ValueError("chunk reference has no file path")
            return DuckDBSourceReader._file_chunks(path=path, deadline=deadline)
        if isinstance(parsed, list):
            return iter(parsed)
        raise ValueError("row has no chunks")

    @staticmethod
    def _file_chunks(*, path: str, deadline: CallDeadline) -> Iterator[Any]:
        """Yield the chunks of a chunk file, stopping at the deadline instead of finishing the file."""
        if deadline.expired():
            raise _AttachmentUnreadableError("deadline reached")
        for serialized in yield_chunks_from_file(path):
            if deadline.expired():
                raise _AttachmentUnreadableError("deadline reached")
            yield json.loads(serialized)

    @staticmethod
    def _chunk_text(*, chunks: Iterator[Any], sequence: int) -> str | None:
        """Return the text of the chunk with ``sequence``; every chunk must be well-formed like the writer's."""
        seen: set[int] = set()
        found: str | None = None
        for chunk in chunks:
            if not isinstance(chunk, dict):
                raise ValueError("chunk is not an object")
            number = chunk.get(OperatorConstants.Columns.CHUNK_SEQUENCE_NUMBER)
            text = chunk.get(OperatorConstants.Columns.CHUNK)
            if isinstance(number, bool) or not isinstance(number, int) or not isinstance(text, str):
                raise ValueError("chunk has no text or integer sequence number")
            if number in seen:
                raise ValueError("chunk sequence is not unique")
            seen.add(number)
            if number == sequence:
                found = text
        return found
