# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for DuckDBSourceReader against a real DuckDB file and a recording storage wrapper."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from docpipe.core.assets.common.domain.models.attachment_ref import AttachmentRef
from docpipe.core.assets.document_sets.adapters.duckdb import source_reader
from docpipe.core.assets.document_sets.adapters.duckdb.source_reader import DuckDBSourceReader
from docpipe.core.operators.graph.domain.ports.library_membership import (
    MemberDocument,
    MembershipLimitExceededError,
    MembershipUnavailableError,
)
from docpipe.core.operators.graph.domain.ports.source_chunk_read import SourceReadError, SourceRow
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ChunkRef
from docpipe.core.retrieval.domain.ports.source_card_read import DocumentCard
from docpipe.storage import StorageFactory
from docpipe.storage.exceptions import StorageException
from docpipe.utils.core.memmap_file_utils import write_chunks_to_file
from tests.unit.core.retrieval.application.fakes import InMemoryAttachments, expire_now

SET_ID = "set-1"
TABLE = "docs_one"


class _RecordingStorage:
    """Delegates to the real storage and keeps every SQL text and the column names it returned."""

    def __init__(self, *, inner: Any) -> None:
        self._inner = inner
        self.queries: list[str] = []
        self.returned_columns: list[str] = []

    def execute_query(self, *, query: str, params: list[Any] | None = None) -> pa.Table:
        self.queries.append(query)
        table = self._inner.execute_query(query=query, params=params)
        self.returned_columns.extend(table.column_names)
        return table


class _ChangingStorage:
    """Delegates to the real storage and runs ``change`` once, right after the first row-by-ID query returned."""

    def __init__(self, *, inner: Any, change: Callable[[], None]) -> None:
        self._inner = inner
        self._change = change
        self._changed = False

    def execute_query(self, *, query: str, params: list[Any] | None = None) -> pa.Table:
        table = self._inner.execute_query(query=query, params=params)
        if '"id" = ?' in query and not self._changed:
            self._changed = True
            self._change()
        return table


class _CountingAttachments(InMemoryAttachments):
    """Counts attachment lookups so tests can prove none was made."""

    def __init__(self, *, refs: dict[str, AttachmentRef]) -> None:
        super().__init__(refs=refs)
        self.lookups = 0

    def get(self, *, asset_id: str) -> AttachmentRef | None:
        self.lookups += 1
        return super().get(asset_id=asset_id)


class _CannedStorage:
    """Returns fixed tables so duplicate-ID rows, impossible under a primary key, can be exercised."""

    def __init__(self, *, rows: list[dict[str, Any]], columns: list[str]) -> None:
        self._rows = rows
        self._columns = columns

    def execute_query(self, *, query: str, params: list[Any] | None = None) -> pa.Table:
        if "information_schema" in query:
            return pa.table({"column_name": self._columns})
        return pa.Table.from_pylist(self._rows)


def _ref(*, table: str = TABLE) -> AttachmentRef:
    return AttachmentRef(backend_type="duckdb", name=table, details={"table_name": table})


def _inline(*texts: str) -> list[dict[str, Any]]:
    return [{"chunk": text, "chunk_sequence_number": index} for index, text in enumerate(texts)]


def _row(*, doc_id: str, doc_hash: str | None, users: list[str] | None, chunks: Any) -> dict[str, Any]:
    return {"id": doc_id, "doc_id_hash": doc_hash, "allowed_users": users, "chunked_content": chunks}


@pytest.fixture
def storage(tmp_path: Path) -> Any:
    return StorageFactory.create_table_storage(storage_type="duckdb", database_path=str(tmp_path / "sets.duckdb"))


def _store(*, storage: Any, rows: list[dict[str, Any]], schema: pa.Schema | None = None) -> None:
    table = pa.Table.from_pylist(rows, schema=schema)
    storage.create_table(table_name=TABLE, schema=table.schema)
    storage.upsert_data(table_name=TABLE, data=table)


def _reader(*, storage: Any, refs: dict[str, AttachmentRef] | None = None) -> DuckDBSourceReader:
    attachments = InMemoryAttachments(refs={SET_ID: _ref()} if refs is None else refs)
    return DuckDBSourceReader(table_storage=storage, attachment_repository=attachments)


def _deadline(*, remaining: float | None = None) -> CallDeadline:
    return CallDeadline.start(remaining_seconds=remaining)


def _list(*, reader: DuckDBSourceReader, users: bool = False, limit: int = 10, deadline: CallDeadline | None = None):
    return reader.list_revisions(
        set_id=SET_ID, max_documents=limit, include_allowed_users=users, deadline=deadline or _deadline()
    )


def _read(
    *,
    reader: DuckDBSourceReader,
    document_id: str = "a",
    sequence: int = 0,
    allow: Callable[[SourceRow], bool] = lambda row: True,
    deadline: CallDeadline | None = None,
) -> str | None:
    return reader.read_authorized_chunk(
        set_id=SET_ID,
        document_id=document_id,
        chunk_sequence_number=sequence,
        is_authorized=allow,
        deadline=deadline or _deadline(),
    )


class _ExpiringStorage:
    """Delegates to the real storage and expires the deadline once the nth query has returned its rows."""

    def __init__(self, *, inner: Any, deadline: CallDeadline, expire_after_query: int) -> None:
        self._inner = inner
        self._deadline = deadline
        self._expire_after = expire_after_query
        self._count = 0

    def execute_query(self, *, query: str, params: list[Any] | None = None) -> pa.Table:
        rows = self._inner.execute_query(query=query, params=params)
        self._count += 1
        if self._count == self._expire_after:
            expire_now(deadline=self._deadline)
        return rows


class TestListRevisions:
    def test_revisions_are_built_from_the_raw_hash(self, storage: Any) -> None:
        _store(
            storage=storage,
            rows=[
                _row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("x")),
                _row(doc_id="b", doc_hash="h2", users=None, chunks=_inline("y")),
            ],
        )

        revisions = _list(reader=_reader(storage=storage))

        assert {key: member.revision for key, member in revisions.items()} == {"a": "content:h1", "b": "content:h2"}

    def test_missing_or_blank_hash_gives_no_revision(self, storage: Any) -> None:
        _store(
            storage=storage,
            rows=[
                _row(doc_id="a", doc_hash=None, users=None, chunks=_inline("x")),
                _row(doc_id="b", doc_hash="  ", users=None, chunks=_inline("y")),
            ],
        )

        revisions = _list(reader=_reader(storage=storage))

        assert {key: member.revision for key, member in revisions.items()} == {"a": None, "b": None}

    def test_table_without_hash_column_gives_no_revisions(self, storage: Any) -> None:
        _store(storage=storage, rows=[{"id": "a", "content": "x"}])

        revisions = _list(reader=_reader(storage=storage))

        assert {key: member.revision for key, member in revisions.items()} == {"a": None}

    def test_duplicate_ids_give_no_revision(self) -> None:
        rows = [
            {"id": "a", "doc_id_hash": "h1", "allowed_users": None},
            {"id": "a", "doc_id_hash": "h2", "allowed_users": None},
            {"id": "b", "doc_id_hash": "h3", "allowed_users": None},
        ]
        canned = _CannedStorage(rows=rows, columns=["id", "doc_id_hash"])

        revisions = _list(reader=_reader(storage=canned))

        assert {key: member.revision for key, member in revisions.items()} == {"a": None, "b": "content:h3"}

    def test_membership_never_reads_content_and_reads_users_only_on_request(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=["u"], chunks=_inline("secret"))])
        recording = _RecordingStorage(inner=storage)

        without_users = _list(reader=_reader(storage=recording))
        with_users = _list(reader=_reader(storage=recording), users=True)

        assert [query for query in recording.queries if "chunked_content" in query.lower()] == []
        assert not any("select *" in query.lower() for query in recording.queries)
        assert 'allowed_users" AS allowed_users' in recording.queries[-1]
        assert without_users["a"].allowed_users is None
        assert with_users["a"] == MemberDocument(revision="content:h1", allowed_users=("u",))

    def test_duplicate_ids_have_neither_revision_nor_users(self) -> None:
        rows = [
            {"id": "a", "doc_id_hash": "h1", "allowed_users": ["u"]},
            {"id": "a", "doc_id_hash": "h2", "allowed_users": ["u"]},
        ]
        canned = _CannedStorage(rows=rows, columns=["id", "doc_id_hash", "allowed_users"])

        assert _list(reader=_reader(storage=canned), users=True) == {"a": MemberDocument(revision=None)}

    @pytest.mark.parametrize("users", [[1, 2], "not json", {"a": 1}])
    def test_malformed_users_make_the_inventory_unavailable(self, users: Any) -> None:
        canned = _CannedStorage(
            rows=[{"id": "a", "doc_id_hash": "h", "allowed_users": users}],
            columns=["id", "doc_id_hash", "allowed_users"],
        )

        with pytest.raises(MembershipUnavailableError):
            _list(reader=_reader(storage=canned), users=True)

    def test_deadline_that_expires_during_the_last_query_is_unavailable(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("x"))])
        deadline = _deadline()
        # Query 1 reads the table's columns; query 2 is the inventory itself.
        expiring = _ExpiringStorage(inner=storage, deadline=deadline, expire_after_query=2)

        with pytest.raises(MembershipUnavailableError):
            _list(reader=_reader(storage=expiring), deadline=deadline)

    def test_more_documents_than_the_budget_raises_the_limit_error(self, storage: Any) -> None:
        rows = [_row(doc_id=f"d{n}", doc_hash=f"h{n}", users=None, chunks=_inline("x")) for n in range(3)]
        _store(storage=storage, rows=rows)

        with pytest.raises(MembershipLimitExceededError):
            _list(reader=_reader(storage=storage), limit=2)

    def test_exactly_the_budget_is_complete(self, storage: Any) -> None:
        rows = [_row(doc_id=f"d{n}", doc_hash=f"h{n}", users=None, chunks=_inline("x")) for n in range(2)]
        _store(storage=storage, rows=rows)

        revisions = _list(reader=_reader(storage=storage), limit=2)

        assert len(revisions) == 2

    def test_count_documents_counts_rows_without_selecting_ids_or_content(self, storage: Any) -> None:
        rows = [_row(doc_id=f"d{n}", doc_hash=f"h{n}", users=None, chunks=_inline("x")) for n in range(3)]
        _store(storage=storage, rows=rows)
        recording = _RecordingStorage(inner=storage)

        count = _reader(storage=recording).count_documents(set_id=SET_ID, deadline=_deadline())

        assert count == 3
        sql = recording.queries[-1].lower()
        assert "count(*)" in sql
        assert "chunked_content" not in sql
        assert "doc_id_hash" not in sql

    def test_count_of_an_unreadable_set_is_unavailable(self, storage: Any) -> None:
        with pytest.raises(MembershipUnavailableError):
            _reader(storage=storage, refs={}).count_documents(set_id=SET_ID, deadline=_deadline())

    def test_missing_attachment_is_unavailable(self, storage: Any) -> None:
        reader = _reader(storage=storage, refs={})

        with pytest.raises(MembershipUnavailableError):
            _list(reader=reader)

    def test_missing_table_is_unavailable(self, storage: Any) -> None:
        with pytest.raises(MembershipUnavailableError):
            _list(reader=_reader(storage=storage))

    def test_expired_deadline_is_unavailable_without_querying(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("x"))])
        recording = _RecordingStorage(inner=storage)

        with pytest.raises(MembershipUnavailableError):
            _list(reader=_reader(storage=recording), deadline=_deadline(remaining=0))

        assert recording.queries == []

    def test_expired_deadline_does_not_look_up_the_attachment_for_a_list_or_a_count(self, storage: Any) -> None:
        attachments = _CountingAttachments(refs={SET_ID: _ref()})
        reader = DuckDBSourceReader(table_storage=storage, attachment_repository=attachments)

        with pytest.raises(MembershipUnavailableError):
            _list(reader=reader, deadline=_deadline(remaining=0))
        with pytest.raises(MembershipUnavailableError):
            reader.count_documents(set_id=SET_ID, deadline=_deadline(remaining=0))

        assert attachments.lookups == 0

    def test_unsafe_table_name_is_rejected_before_any_query(self, storage: Any) -> None:
        recording = _RecordingStorage(inner=storage)
        reader = _reader(storage=recording, refs={SET_ID: _ref(table='docs"; DROP TABLE x; --')})

        with pytest.raises(MembershipUnavailableError):
            _list(reader=reader)

        assert recording.queries == []

    def test_storage_failure_is_unavailable(self) -> None:
        class _Broken:
            def execute_query(self, *, query: str, params: list[Any] | None = None) -> pa.Table:
                raise StorageException(message="boom")

        with pytest.raises(MembershipUnavailableError):
            _list(reader=_reader(storage=_Broken()))


class TestReadAuthorizedChunk:
    def test_reads_the_inline_chunk_at_its_sequence(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("zero", "one"))])

        assert _read(reader=_reader(storage=storage), sequence=1) == "one"

    def test_reads_the_chunk_from_a_memmap_reference(self, *, storage: Any, tmp_path: Path) -> None:
        chunk_file = tmp_path / "a_chunks.bin"
        write_chunks_to_file(chunks_list=_inline("zero", "one"), filepath=str(chunk_file))
        reference = {"chunks_memmap_file": str(chunk_file)}
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=reference)])

        assert _read(reader=_reader(storage=storage)) == "zero"

    def test_the_guard_sees_the_revision_and_current_users_before_and_with_the_chunks(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=["u1", "u2"], chunks=_inline("x"))])
        seen: list[SourceRow] = []

        def allow(row: SourceRow) -> bool:
            seen.append(row)
            return True

        _read(reader=_reader(storage=storage), allow=allow)

        row = SourceRow(revision="content:h1", allowed_users=("u1", "u2"))
        assert seen == [row, row]

    def test_a_refused_row_returns_nothing_and_its_chunk_file_is_never_opened(
        self, *, storage: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        reference = {"chunks_memmap_file": str(tmp_path / "secret.bin")}
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=reference)])
        opened: list[str] = []

        def record_open(path: str) -> Iterator[str]:
            opened.append(path)
            return iter(())

        monkeypatch.setattr(source_reader, "yield_chunks_from_file", record_open)

        assert _read(reader=_reader(storage=storage), allow=lambda row: False) is None
        assert opened == []

    def test_the_access_query_comes_first_and_the_chunk_query_repeats_it_for_the_same_id(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("zero"))])
        recording = _RecordingStorage(inner=storage)

        _read(reader=_reader(storage=recording))

        access_query, chunk_query = [query for query in recording.queries if '"id" = ?' in query]
        assert "chunked_content" not in access_query
        assert all(column in chunk_query for column in ("doc_id_hash", "allowed_users", "chunked_content"))

    def test_a_refused_inline_row_never_returns_its_chunk_column_from_storage(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=["u"], chunks=_inline("secret"))])
        recording = _RecordingStorage(inner=storage)

        assert _read(reader=_reader(storage=recording), allow=lambda row: False) is None

        assert "chunked_content" not in recording.returned_columns

    def test_an_accepted_row_returns_its_chunk_column_only_after_the_guard_ran(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=["u"], chunks=_inline("zero"))])
        recording = _RecordingStorage(inner=storage)
        columns_at_guard: list[list[str]] = []

        def allow(row: SourceRow) -> bool:
            columns_at_guard.append(list(recording.returned_columns))
            return True

        assert _read(reader=_reader(storage=recording), allow=allow) == "zero"
        assert "chunked_content" not in columns_at_guard[0]

    def test_a_row_replaced_after_the_access_check_is_refused_and_its_text_discarded(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=["u"], chunks=_inline("secret"))])

        def revoke() -> None:
            replaced = pa.Table.from_pylist([_row(doc_id="a", doc_hash="h1", users=["x"], chunks=_inline("secret"))])
            storage.upsert_data(table_name=TABLE, data=replaced)

        changing = _ChangingStorage(inner=storage, change=revoke)

        result = _read(reader=_reader(storage=changing), allow=lambda row: row.allowed_users == ("u",))

        assert result is None

    def test_unknown_id_has_no_row(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("zero"))])

        assert _read(reader=_reader(storage=storage), document_id="zz") is None

    def test_missing_sequence_is_none(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("zero"))])

        assert _read(reader=_reader(storage=storage), sequence=5) is None

    def test_duplicate_rows_are_an_error(self) -> None:
        rows: list[dict[str, Any]] = [{"doc_id_hash": "h1", "allowed_users": None, "chunked_content": []}] * 2
        canned = _CannedStorage(rows=rows, columns=["id", "doc_id_hash", "allowed_users", "chunked_content"])

        with pytest.raises(SourceReadError):
            _read(reader=_reader(storage=canned))

    def test_missing_attachment_is_an_error(self, storage: Any) -> None:
        with pytest.raises(SourceReadError):
            _read(reader=_reader(storage=storage, refs={}))

    def test_missing_memmap_file_is_an_error(self, *, storage: Any, tmp_path: Path) -> None:
        reference = {"chunks_memmap_file": str(tmp_path / "gone.bin")}
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=reference)])

        with pytest.raises(SourceReadError):
            _read(reader=_reader(storage=storage))

    def test_reads_only_the_requested_document(self, storage: Any) -> None:
        rows = [
            _row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("a-text")),
            _row(doc_id="b", doc_hash="h2", users=None, chunks=_inline("b-text")),
        ]
        _store(storage=storage, rows=rows)
        recording = _RecordingStorage(inner=storage)

        _read(reader=_reader(storage=recording))

        chunk_queries = [query for query in recording.queries if "chunked_content" in query]
        assert len(chunk_queries) == 1
        assert '"id" = ?' in chunk_queries[0]

    def test_expired_deadline_is_an_error_without_querying(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("zero"))])
        recording = _RecordingStorage(inner=storage)

        with pytest.raises(SourceReadError):
            _read(reader=_reader(storage=recording), deadline=_deadline(remaining=0))

        assert recording.queries == []

    def test_expired_deadline_does_not_even_look_up_the_attachment(self, storage: Any) -> None:
        attachments = _CountingAttachments(refs={SET_ID: _ref()})
        reader = DuckDBSourceReader(table_storage=storage, attachment_repository=attachments)

        with pytest.raises(SourceReadError):
            _read(reader=reader, deadline=_deadline(remaining=0))

        assert attachments.lookups == 0

    def test_deadline_that_expires_during_the_row_query_is_an_error(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("zero"))])
        deadline = _deadline()
        # Query 1 reads the table's columns; query 2 is the row read that holds the text.
        expiring = _ExpiringStorage(inner=storage, deadline=deadline, expire_after_query=2)

        with pytest.raises(SourceReadError):
            _read(reader=_reader(storage=expiring), deadline=deadline)

    def test_deadline_that_expires_while_the_chunk_file_is_read_is_an_error(
        self, *, storage: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        reference = {"chunks_memmap_file": str(tmp_path / "a_chunks.bin")}
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=reference)])
        deadline = _deadline()

        def slow_file(path: str):
            expire_now(deadline=deadline)
            yield json.dumps({"chunk": "zero", "chunk_sequence_number": 0})

        monkeypatch.setattr(source_reader, "yield_chunks_from_file", slow_file)

        with pytest.raises(SourceReadError):
            _read(reader=_reader(storage=storage), deadline=deadline)


class TestMalformedStoredChunks:
    """Stored values with valid syntax but the wrong shape fail like the graph writer's checks, never as TypeError."""

    @staticmethod
    def _read_stored(*, chunks: Any, users: list[str] | None = None) -> str | None:
        row = _row(doc_id="a", doc_hash="h1", users=users, chunks=chunks)
        canned = _CannedStorage(rows=[row], columns=["id", "doc_id_hash", "allowed_users", "chunked_content"])
        return _read(reader=_reader(storage=canned))

    @pytest.mark.parametrize("path", [7, True, ["x"], {"nested": "x"}, "", None])
    def test_chunk_file_reference_must_be_a_non_empty_string(self, path: Any) -> None:
        with pytest.raises(SourceReadError):
            self._read_stored(chunks={"chunks_memmap_file": path})

    @pytest.mark.parametrize("sequence", [True, False, 0.0, 1.0, "0", None])
    def test_sequence_number_must_be_a_real_integer(self, sequence: Any) -> None:
        with pytest.raises(SourceReadError):
            self._read_stored(chunks=[{"chunk": "zero", "chunk_sequence_number": sequence}])

    @pytest.mark.parametrize(
        "chunks",
        [[{"chunk": 5, "chunk_sequence_number": 0}], [{"chunk_sequence_number": 0}], ["plain"], [None], "text", 3],
    )
    def test_every_chunk_needs_text_and_an_object_shape(self, chunks: Any) -> None:
        with pytest.raises(SourceReadError):
            self._read_stored(chunks=chunks)

    def test_a_duplicate_sequence_anywhere_is_an_error(self) -> None:
        chunks = [{"chunk": "p", "chunk_sequence_number": 1}, {"chunk": "q", "chunk_sequence_number": 1}]

        with pytest.raises(SourceReadError):
            self._read_stored(chunks=chunks)

    def test_unparseable_chunk_column_is_an_error(self) -> None:
        with pytest.raises(SourceReadError):
            self._read_stored(chunks="not json")

    @pytest.mark.parametrize("users", [[1], [None], "not json"])
    def test_users_must_be_a_list_of_strings(self, users: Any) -> None:
        with pytest.raises(SourceReadError):
            self._read_stored(chunks=_inline("zero"), users=users)


def _read_evidence(
    *,
    reader: DuckDBSourceReader,
    document_id: str = "a",
    sequence: int = 0,
    allow: Callable[[SourceRow], bool] = lambda row: True,
    deadline: CallDeadline | None = None,
):
    return reader.read_authorized_chunk_evidence(
        set_id=SET_ID,
        document_id=document_id,
        chunk_sequence_number=sequence,
        is_authorized=allow,
        deadline=deadline or _deadline(),
    )


class TestReadAuthorizedChunkEvidence:
    def test_reads_inline_text_native_pages_and_nullable_metadata(self, storage: Any) -> None:
        row = {
            "id": "a",
            "doc_id_hash": "h1",
            "allowed_users": ["u"],
            "name": "contract.pdf",
            "path": "/docs/contract.pdf",
            "chunked_content": [
                {
                    "chunk": "zero",
                    "chunk_sequence_number": 0,
                    "structure": {"pages": [{"page_no": 3}, {"page_no": 1}, {"page_no": 3}]},
                }
            ],
        }
        _store(storage=storage, rows=[row])

        evidence = _read_evidence(reader=_reader(storage=storage))

        assert evidence is not None
        assert evidence.text == "zero"
        assert evidence.pages == (3, 1)
        assert evidence.document_name == "contract.pdf"
        assert evidence.document_location == "/docs/contract.pdf"

    def test_reads_memmap_chunk_with_native_pages(self, *, storage: Any, tmp_path: Path) -> None:
        chunk_file = tmp_path / "a_evidence.bin"
        chunks = [
            {"chunk": "zero", "chunk_sequence_number": 0, "structure": {"pages": [{"page_no": 2}]}},
            {"chunk": "one", "chunk_sequence_number": 1, "structure": {"pages": []}},
        ]
        write_chunks_to_file(chunks_list=chunks, filepath=str(chunk_file))
        row = {
            "id": "a",
            "doc_id_hash": "h1",
            "allowed_users": None,
            "name": "report.pdf",
            "path": "/docs/report.pdf",
            "chunked_content": {"chunks_memmap_file": str(chunk_file)},
        }
        _store(storage=storage, rows=[row])

        first = _read_evidence(reader=_reader(storage=storage), sequence=0)
        second = _read_evidence(reader=_reader(storage=storage), sequence=1)

        assert first is not None and first.pages == (2,)
        assert second is not None and second.pages is None

    def test_missing_or_blank_name_and_path_yield_none_without_source_id_fallback(self, storage: Any) -> None:
        missing_row = {
            "id": "a",
            "doc_id_hash": "h1",
            "allowed_users": None,
            "name": None,
            "path": None,
            "source_id": "should-not-be-used",
            "chunked_content": _inline("zero"),
        }
        blank_row = {
            "id": "b",
            "doc_id_hash": "h2",
            "allowed_users": None,
            "name": "   ",
            "path": "",
            "source_id": "also-not-used",
            "chunked_content": _inline("one"),
        }
        canned = _CannedStorage(
            rows=[missing_row], columns=["id", "doc_id_hash", "allowed_users", "source_id", "chunked_content"]
        )
        missing = _read_evidence(reader=_reader(storage=canned), document_id="a")
        blank_canned = _CannedStorage(
            rows=[blank_row],
            columns=["id", "doc_id_hash", "allowed_users", "name", "path", "source_id", "chunked_content"],
        )
        blank = _read_evidence(reader=_reader(storage=blank_canned), document_id="b")

        assert missing is not None
        assert missing.document_name is None
        assert missing.document_location is None
        assert blank is not None
        assert blank.document_name is None
        assert blank.document_location is None

    @pytest.mark.parametrize(
        "structure",
        [
            None,
            "{not-json",
            [],
            {"pages": None},
            {"pages": []},
            {"pages": "not-json"},
            {"pages": "[]"},
            {"pages": [1]},
            {"pages": [{}]},
            {"pages": [{"page_no": -1}]},
            {"pages": [{"page_no": 0}]},
            {"pages": [{"page_no": 2**31}]},
            json.dumps({"pages": [{"page_no": 10**30}]}),
            {"pages": [{"page_no": True}]},
            {"pages": [{"page_no": 1.0}]},
            {"pages": [{"page_no": "1"}]},
            json.dumps({"pages": [{"page_no": 1}, {"page_no": "bad"}]}),
            {"elements": [{"provenance": [{"page_no": 4}]}]},
        ],
    )
    def test_missing_or_malformed_native_pages_yield_none_without_error(self, structure: Any) -> None:
        chunk = {"chunk": "zero", "chunk_sequence_number": 0, "structure": structure}
        row = {**_row(doc_id="a", doc_hash="h1", users=None, chunks=[chunk]), "name": None, "path": None}
        canned = _CannedStorage(rows=[row], columns=["id", "doc_id_hash", "allowed_users", "chunked_content"])

        evidence = _read_evidence(reader=_reader(storage=canned))

        assert evidence is not None
        assert evidence.text == "zero"
        assert evidence.pages is None

    def test_refused_row_never_returns_chunks_or_metadata(self, storage: Any) -> None:
        row = {
            "id": "a",
            "doc_id_hash": "h1",
            "allowed_users": ["u"],
            "name": "secret.pdf",
            "path": "/secret/path",
            "chunked_content": _inline("secret"),
        }
        _store(storage=storage, rows=[row])
        recording = _RecordingStorage(inner=storage)

        assert _read_evidence(reader=_reader(storage=recording), allow=lambda r: False) is None
        assert "chunked_content" not in recording.returned_columns
        assert "name" not in recording.returned_columns
        assert "path" not in recording.returned_columns

    def test_row_replaced_after_access_check_returns_none(self, storage: Any) -> None:
        row = {
            "id": "a",
            "doc_id_hash": "h1",
            "allowed_users": ["u"],
            "name": "secret.pdf",
            "path": "/secret/path",
            "chunked_content": _inline("secret"),
        }
        _store(storage=storage, rows=[row])

        def revoke() -> None:
            updated = {**row, "allowed_users": ["other"]}
            storage.upsert_data(table_name=TABLE, data=pa.Table.from_pylist([updated]))

        changing = _ChangingStorage(inner=storage, change=revoke)

        assert _read_evidence(reader=_reader(storage=changing), allow=lambda r: r.allowed_users == ("u",)) is None

    def test_missing_sequence_returns_none(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("zero"))])

        assert _read_evidence(reader=_reader(storage=storage), sequence=3) is None

    def test_expired_deadline_raises_without_querying(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("zero"))])
        recording = _RecordingStorage(inner=storage)

        with pytest.raises(SourceReadError):
            _read_evidence(reader=_reader(storage=recording), deadline=_deadline(remaining=0))

        assert recording.queries == []


def _read_chunks(
    *,
    reader: DuckDBSourceReader,
    chunks: list[tuple[str, int]],
    allow: Callable[[str, SourceRow], bool] = lambda document_id, row: True,
    deadline: CallDeadline | None = None,
) -> dict[tuple[str, int], str]:
    """The text of every chunk that one batch read returns."""
    found = reader.read_authorized_chunks(
        set_id=SET_ID,
        chunks=[ChunkRef(document_id=document_id, chunk_sequence_number=number) for document_id, number in chunks],
        is_authorized=allow,
        deadline=deadline or _deadline(),
    )
    return {(ref.document_id, ref.chunk_sequence_number): evidence.text for ref, evidence in found.items()}


class TestReadAuthorizedChunks:
    def test_the_number_of_queries_does_not_grow_with_the_chunks(self, storage):
        ids = [f"d{index}" for index in range(30)]
        rows = [_row(doc_id=key, doc_hash="h", users=None, chunks=_inline(f"{key} zero", f"{key} one")) for key in ids]
        _store(storage=storage, rows=rows)
        few, many = _RecordingStorage(inner=storage), _RecordingStorage(inner=storage)

        _read_chunks(reader=_reader(storage=few), chunks=[("d0", 0)])
        found = _read_chunks(reader=_reader(storage=many), chunks=[(key, number) for key in ids for number in (0, 1)])

        assert found == {(key, number): f"{key} {word}" for key in ids for number, word in enumerate(("zero", "one"))}
        assert len(many.queries) == len(few.queries)

    def test_more_documents_than_one_batch_are_all_read(self, storage, monkeypatch):
        monkeypatch.setattr(source_reader, "_READ_BATCH", 2)
        ids = [f"d{index}" for index in range(5)]
        _store(storage=storage, rows=[_row(doc_id=key, doc_hash="h", users=None, chunks=_inline(key)) for key in ids])

        found = _read_chunks(reader=_reader(storage=storage), chunks=[(key, 0) for key in ids])

        assert found == {(key, 0): key for key in ids}

    def test_the_evidence_equals_a_single_read(self, storage):
        chunk = _inline("zero")[0] | {"structure": {"pages": [{"page_no": 2}]}}
        row = _row(doc_id="a", doc_hash="h1", users=None, chunks=[chunk]) | {"name": "a.pdf", "path": "/a.pdf"}
        _store(storage=storage, rows=[row])
        reader = _reader(storage=storage)

        found = reader.read_authorized_chunks(
            set_id=SET_ID,
            chunks=[ChunkRef(document_id="a", chunk_sequence_number=0)],
            is_authorized=lambda document_id, row: True,
            deadline=_deadline(),
        )

        assert list(found.values()) == [_read_evidence(reader=reader)]
        assert next(iter(found.values())).pages == (2,)

    def test_content_of_a_refused_document_is_never_selected(self, storage):
        rows = [
            _row(doc_id="mine", doc_hash="h", users=["alice"], chunks=_inline("open")),
            _row(doc_id="theirs", doc_hash="h", users=["bob"], chunks=_inline("secret")),
        ]
        _store(storage=storage, rows=rows)
        params: list[Any] = []

        class _Spy(_RecordingStorage):
            def execute_query(self, *, query: str, params: list[Any] | None = None, seen=params) -> pa.Table:
                if "chunked_content" in query:
                    seen.extend(params or [])
                return super().execute_query(query=query, params=params)

        found = _read_chunks(
            reader=_reader(storage=_Spy(inner=storage)),
            chunks=[("mine", 0), ("theirs", 0)],
            allow=lambda document_id, row: row.allowed_users == ("alice",),
        )

        assert found == {("mine", 0): "open"}
        assert params == ["mine"]

    def test_a_document_that_changes_between_the_two_reads_is_refused(self, storage):
        rows = [_row(doc_id=key, doc_hash="h", users=None, chunks=_inline(key)) for key in ("a", "b")]
        _store(storage=storage, rows=rows)
        checks: list[str] = []

        def allow(document_id: str, row: SourceRow) -> bool:
            checks.append(document_id)
            return checks.count("a") < 2 or document_id != "a"

        assert _read_chunks(reader=_reader(storage=storage), chunks=[("a", 0), ("b", 0)], allow=allow) == {
            ("b", 0): "b"
        }

    def test_a_bad_document_does_not_stop_the_others(self, tmp_path):
        rows = [
            _row(doc_id="good", doc_hash="h", users=None, chunks=_inline("good")),
            _row(doc_id="malformed", doc_hash="h", users=None, chunks="not json"),
            _row(doc_id="no-file", doc_hash="h", users=None, chunks={"chunks_memmap_file": str(tmp_path / "gone")}),
            _row(doc_id="bad-users", doc_hash="h", users="{", chunks=_inline("x")),  # type: ignore[arg-type]
            _row(doc_id="twice", doc_hash="h", users=None, chunks=_inline("x")),
            _row(doc_id="twice", doc_hash="h", users=None, chunks=_inline("x")),
        ]
        # The table storage keeps chunk lists as JSON text.
        rows = [
            row | {"name": None, "path": None}
            if isinstance(row["chunked_content"], str)
            else row | {"name": None, "path": None, "chunked_content": json.dumps(row["chunked_content"])}
            for row in rows
        ]
        canned = _CannedStorage(rows=rows, columns=["id", "doc_id_hash", "allowed_users", "chunked_content"])
        ids = ("good", "malformed", "no-file", "bad-users", "twice", "missing")

        found = _read_chunks(reader=_reader(storage=canned), chunks=[(key, 0) for key in ids] + [("good", 7)])

        assert found == {("good", 0): "good"}

    @pytest.mark.parametrize("query", [1, 2, 3])
    def test_a_deadline_during_any_query_returns_nothing(self, storage, query):
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("zero"))])
        deadline = _deadline()
        expiring = _ExpiringStorage(inner=storage, deadline=deadline, expire_after_query=query)

        with pytest.raises(SourceReadError):
            _read_chunks(reader=_reader(storage=expiring), chunks=[("a", 0)], deadline=deadline)


def _table_chunk(*, tables: list[dict[str, Any]], sequence: int = 0) -> dict[str, Any]:
    return {"chunk": "text", "chunk_sequence_number": sequence, "structure": {"tables": tables}}


def _iter_tables(
    *,
    reader: DuckDBSourceReader,
    ids: list[str],
    allow: Callable[[str, SourceRow], bool] = lambda document_id, row: True,
    deadline: CallDeadline | None = None,
) -> dict[str, list[str] | None]:
    """The table refs per document, or None for a document that cannot be read."""
    entries = reader.iter_tables(set_id=SET_ID, document_ids=ids, is_authorized=allow, deadline=deadline or _deadline())
    return {
        entry.document_id: None if entry.tables is None else [table["ref"] for table in entry.tables]
        for entry in entries
    }


class TestIterTables:
    def test_tables_of_all_chunks_are_returned_in_the_requested_order(self, storage):
        first = [_table_chunk(tables=[{"ref": "a1"}]), _table_chunk(tables=[{"ref": "a2"}], sequence=1)]
        _store(
            storage=storage,
            rows=[
                _row(doc_id="a", doc_hash="h1", users=None, chunks=first),
                _row(doc_id="b", doc_hash="h2", users=None, chunks=[_table_chunk(tables=[{"ref": "b1"}])]),
            ],
        )

        assert _iter_tables(reader=_reader(storage=storage), ids=["b", "a"]) == {"b": ["b1"], "a": ["a1", "a2"]}

    def test_chunks_stored_in_a_file_are_read(self, tmp_path):
        path = str(tmp_path / "chunks.bin")
        write_chunks_to_file(chunks_list=[_table_chunk(tables=[{"ref": "a1"}])], filepath=path)
        canned = _CannedStorage(
            rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks={"chunks_memmap_file": path}) | {"name": None}],
            columns=["id", "doc_id_hash", "allowed_users", "chunked_content"],
        )

        assert _iter_tables(reader=_reader(storage=canned), ids=["a"]) == {"a": ["a1"]}

    def test_more_documents_than_one_batch_are_all_read(self, storage, monkeypatch):
        monkeypatch.setattr(source_reader, "_READ_BATCH", 2)
        ids = [f"d{index}" for index in range(5)]
        rows = [_row(doc_id=key, doc_hash="h", users=None, chunks=[_table_chunk(tables=[{"ref": key}])]) for key in ids]
        _store(storage=storage, rows=rows)

        assert _iter_tables(reader=_reader(storage=storage), ids=ids) == {key: [key] for key in ids}

    def test_content_is_never_selected_for_a_refused_document(self, storage):
        _store(
            storage=storage,
            rows=[_row(doc_id="a", doc_hash="h1", users=["bob"], chunks=[_table_chunk(tables=[{"ref": "a1"}])])],
        )
        recording = _RecordingStorage(inner=storage)

        found = _iter_tables(reader=_reader(storage=recording), ids=["a"], allow=lambda document_id, row: False)

        assert found == {"a": None}
        assert "chunked_content" not in recording.returned_columns

    def test_a_row_that_changes_between_the_two_reads_is_refused(self, storage):
        chunks = [_table_chunk(tables=[{"ref": "a1"}])]
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=["alice"], chunks=chunks)])
        answers = iter([True, False])

        found = _iter_tables(reader=_reader(storage=storage), ids=["a"], allow=lambda document_id, row: next(answers))

        assert found == {"a": None}

    @pytest.mark.parametrize(
        "chunks",
        [
            pytest.param([{"chunk": "text", "structure": None}], id="no structure"),
            pytest.param([{"chunk": "text"}], id="no structure field"),
            pytest.param([{"chunk": "text", "structure": {"tables": False}}], id="tables is not a list"),
            pytest.param([{"chunk": "text", "structure": {"tables": {}}}], id="tables is an object"),
            pytest.param(["text"], id="chunk is not an object"),
            pytest.param("not json", id="malformed json"),
            pytest.param(None, id="no chunks"),
        ],
    )
    def test_a_document_with_unusable_chunks_has_no_tables_and_does_not_stop_the_others(self, chunks):
        good = _row(doc_id="b", doc_hash="h2", users=None, chunks=[_table_chunk(tables=[{"ref": "b1"}])])
        bad = _row(doc_id="a", doc_hash="h1", users=None, chunks=chunks)
        # The table storage keeps chunk lists as JSON text.
        rows = [row | {"name": None, "chunked_content": json.dumps(row["chunked_content"])} for row in (bad, good)]
        canned = _CannedStorage(rows=rows, columns=["id", "doc_id_hash", "allowed_users", "chunked_content"])

        assert _iter_tables(reader=_reader(storage=canned), ids=["a", "b"]) == {"a": None, "b": ["b1"]}

    def test_a_malformed_access_list_a_repeated_id_and_a_missing_row_cannot_be_read(self):
        chunks = [_table_chunk(tables=[])]
        rows = [
            _row(doc_id="bad-users", doc_hash="h", users="{", chunks=chunks),  # type: ignore[arg-type]
            _row(doc_id="twice", doc_hash="h", users=None, chunks=chunks),
            _row(doc_id="twice", doc_hash="h", users=None, chunks=chunks),
        ]
        canned = _CannedStorage(rows=[row | {"name": None} for row in rows], columns=["id", "chunked_content"])

        found = _iter_tables(reader=_reader(storage=canned), ids=["bad-users", "twice", "missing"])

        assert found == {"bad-users": None, "twice": None, "missing": None}

    def test_a_table_without_a_chunk_column_reads_as_unusable(self, storage):
        _store(storage=storage, rows=[{"id": "a", "doc_id_hash": "h1"}])

        assert _iter_tables(reader=_reader(storage=storage), ids=["a"]) == {"a": None}

    def test_an_expired_deadline_and_a_missing_attachment_are_errors(self, storage):
        with pytest.raises(SourceReadError):
            _iter_tables(reader=_reader(storage=storage), ids=["a"], deadline=_deadline(remaining=0))
        with pytest.raises(SourceReadError):
            _iter_tables(reader=_reader(storage=storage, refs={}), ids=["a"])


CARD = {"kind": "Lease", "title": "Clinic lease", "summary": "A lease of rooms.", "party_entity_ids": ["p1"]}


def _read_cards(
    *,
    reader: DuckDBSourceReader,
    ids: list[str],
    allow: Callable[[str, SourceRow], bool] = lambda document_id, row: True,
    deadline: CallDeadline | None = None,
) -> list[DocumentCard | None]:
    return reader.read_cards(set_id=SET_ID, document_ids=ids, is_authorized=allow, deadline=deadline or _deadline())


def _card_row(document_id: str, *, card: Any = CARD, users: list[str] | None = None) -> dict[str, Any]:
    return {
        "id": document_id,
        "name": f"{document_id}.pdf",
        "doc_id_hash": "h1",
        "allowed_users": users,
        "kg_document_card": card,
    }


class TestReadCards:
    def test_cards_come_in_the_requested_order(self, storage):
        _store(storage=storage, rows=[_card_row("a"), _card_row("b"), _card_row("c", card=None)])

        assert _read_cards(reader=_reader(storage=storage), ids=["c", "b", "a"]) == [
            DocumentCard(document_id="c", document_name="c.pdf"),
            DocumentCard(
                document_id="b", document_name="b.pdf", kind="Lease", title="Clinic lease", summary="A lease of rooms."
            ),
            DocumentCard(
                document_id="a", document_name="a.pdf", kind="Lease", title="Clinic lease", summary="A lease of rooms."
            ),
        ]

    def test_a_table_without_a_card_column_gives_names_only(self, storage):
        _store(storage=storage, rows=[{"id": "a", "name": "a.pdf", "doc_id_hash": "h1"}])

        assert _read_cards(reader=_reader(storage=storage), ids=["a"]) == [
            DocumentCard(document_id="a", document_name="a.pdf")
        ]

    @pytest.mark.parametrize("card", ["not json", "[]", '"text"', '{"kind": 3, "title": " ", "summary": null}'])
    def test_a_malformed_card_reads_like_a_missing_one(self, card):
        rows = [_card_row("a", card=card), _card_row("b", card=json.dumps(CARD))]
        canned = _CannedStorage(rows=rows, columns=list(rows[0]))

        bad, good = _read_cards(reader=_reader(storage=canned), ids=["a", "b"])

        assert bad == DocumentCard(document_id="a", document_name="a.pdf")
        assert good is not None and good.kind == "Lease"

    def test_a_card_is_never_selected_for_a_refused_document(self, storage):
        _store(storage=storage, rows=[_card_row("a", users=["bob"])])
        recording = _RecordingStorage(inner=storage)

        found = _read_cards(reader=_reader(storage=recording), ids=["a"], allow=lambda document_id, row: False)

        assert found == [None]
        assert "kg_document_card" not in recording.returned_columns

    def test_a_revoked_or_replaced_row_between_the_two_reads_has_no_card(self, storage):
        _store(storage=storage, rows=[_card_row("a", users=["alice"])])
        answers = iter([True, False])

        found = _read_cards(reader=_reader(storage=storage), ids=["a"], allow=lambda document_id, row: next(answers))

        assert found == [None]

    def test_a_missing_and_a_repeated_row_are_unreadable(self):
        rows = [_card_row("twice", card=None), _card_row("twice", card=None)]
        canned = _CannedStorage(rows=rows, columns=list(rows[0]))

        assert _read_cards(reader=_reader(storage=canned), ids=["twice", "missing"]) == [None, None]

    def test_decoding_stops_at_the_deadline(self, monkeypatch):
        rows = [_card_row("a", card=json.dumps(CARD)), _card_row("b", card=json.dumps(CARD))]
        canned, deadline, decoded = _CannedStorage(rows=rows, columns=list(rows[0])), _deadline(), []

        def decode_slowly(*, document_id: str, row: dict[str, Any]) -> DocumentCard:
            decoded.append(document_id)
            expire_now(deadline=deadline)
            return DocumentCard(document_id=document_id)

        monkeypatch.setattr(DuckDBSourceReader, "_card", staticmethod(decode_slowly))

        with pytest.raises(SourceReadError):
            _read_cards(reader=_reader(storage=canned), ids=["a", "b"], deadline=deadline)
        assert decoded == ["a"]

    def test_an_expired_deadline_and_a_missing_attachment_are_errors(self, storage):
        with pytest.raises(SourceReadError):
            _read_cards(reader=_reader(storage=storage), ids=["a"], deadline=_deadline(remaining=0))
        with pytest.raises(SourceReadError):
            _read_cards(reader=_reader(storage=storage, refs={}), ids=["a"])
