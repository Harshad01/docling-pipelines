"""Unit tests for DuckDBSourceReader against a real DuckDB file and a recording storage wrapper."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from docpipe.core.assets.common.domain.models.attachment_ref import AttachmentRef
from docpipe.core.assets.common.domain.ports.attachment_repository import AttachmentRepository
from docpipe.core.assets.document_sets.adapters.duckdb.source_reader import DuckDBSourceReader
from docpipe.core.operators.graph.domain.ports.library_membership import (
    MembershipLimitExceededError,
    MembershipUnavailableError,
)
from docpipe.core.operators.graph.domain.ports.source_chunk_read import SourceReadError, SourceRow
from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.storage import StorageFactory
from docpipe.storage.exceptions import StorageException
from docpipe.utils.core.memmap_file_utils import write_chunks_to_file

SET_ID = "set-1"
TABLE = "docs_one"


class _Attachments(AttachmentRepository):
    def __init__(self, *, refs: dict[str, AttachmentRef]) -> None:
        self._refs = refs

    def save(self, *, asset_id: str, data: AttachmentRef) -> None:
        self._refs[asset_id] = data

    def get(self, *, asset_id: str) -> AttachmentRef | None:
        return self._refs.get(asset_id)

    def delete(self, *, asset_id: str) -> bool:
        return self._refs.pop(asset_id, None) is not None

    def exists(self, *, asset_id: str) -> bool:
        return asset_id in self._refs


class _RecordingStorage:
    """Delegates to the real storage and keeps every SQL text it was asked to run."""

    def __init__(self, *, inner: Any) -> None:
        self._inner = inner
        self.queries: list[str] = []

    def execute_query(self, *, query: str, params: list[Any] | None = None) -> pa.Table:
        self.queries.append(query)
        return self._inner.execute_query(query=query, params=params)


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
    attachments = _Attachments(refs={SET_ID: _ref()} if refs is None else refs)
    return DuckDBSourceReader(table_storage=storage, attachment_repository=attachments)


def _deadline(*, remaining: float | None = None) -> CallDeadline:
    return CallDeadline.start(remaining_seconds=remaining)


class TestListRevisions:
    def test_revisions_are_built_from_the_raw_hash(self, storage: Any) -> None:
        _store(
            storage=storage,
            rows=[
                _row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("x")),
                _row(doc_id="b", doc_hash="h2", users=None, chunks=_inline("y")),
            ],
        )

        revisions = _reader(storage=storage).list_revisions(set_id=SET_ID, max_documents=10, deadline=_deadline())

        assert revisions == {"a": "content:h1", "b": "content:h2"}

    def test_missing_or_blank_hash_gives_no_revision(self, storage: Any) -> None:
        _store(
            storage=storage,
            rows=[
                _row(doc_id="a", doc_hash=None, users=None, chunks=_inline("x")),
                _row(doc_id="b", doc_hash="  ", users=None, chunks=_inline("y")),
            ],
        )

        revisions = _reader(storage=storage).list_revisions(set_id=SET_ID, max_documents=10, deadline=_deadline())

        assert revisions == {"a": None, "b": None}

    def test_table_without_hash_column_gives_no_revisions(self, storage: Any) -> None:
        _store(storage=storage, rows=[{"id": "a", "content": "x"}])

        revisions = _reader(storage=storage).list_revisions(set_id=SET_ID, max_documents=10, deadline=_deadline())

        assert revisions == {"a": None}

    def test_duplicate_ids_give_no_revision(self) -> None:
        rows = [{"id": "a", "doc_id_hash": "h1"}, {"id": "a", "doc_id_hash": "h2"}, {"id": "b", "doc_id_hash": "h3"}]
        canned = _CannedStorage(rows=rows, columns=["id", "doc_id_hash"])

        revisions = _reader(storage=canned).list_revisions(set_id=SET_ID, max_documents=10, deadline=_deadline())

        assert revisions == {"a": None, "b": "content:h3"}

    def test_membership_never_reads_content_or_access_columns(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=["u"], chunks=_inline("secret"))])
        recording = _RecordingStorage(inner=storage)

        _reader(storage=recording).list_revisions(set_id=SET_ID, max_documents=10, deadline=_deadline())

        sql = " ".join(recording.queries).lower()
        assert "chunked_content" not in sql
        assert "allowed_users" not in sql
        assert "select *" not in sql

    def test_more_documents_than_the_budget_raises_the_limit_error(self, storage: Any) -> None:
        rows = [_row(doc_id=f"d{n}", doc_hash=f"h{n}", users=None, chunks=_inline("x")) for n in range(3)]
        _store(storage=storage, rows=rows)

        with pytest.raises(MembershipLimitExceededError):
            _reader(storage=storage).list_revisions(set_id=SET_ID, max_documents=2, deadline=_deadline())

    def test_exactly_the_budget_is_complete(self, storage: Any) -> None:
        rows = [_row(doc_id=f"d{n}", doc_hash=f"h{n}", users=None, chunks=_inline("x")) for n in range(2)]
        _store(storage=storage, rows=rows)

        revisions = _reader(storage=storage).list_revisions(set_id=SET_ID, max_documents=2, deadline=_deadline())

        assert len(revisions) == 2

    def test_missing_attachment_is_unavailable(self, storage: Any) -> None:
        reader = _reader(storage=storage, refs={})

        with pytest.raises(MembershipUnavailableError):
            reader.list_revisions(set_id=SET_ID, max_documents=10, deadline=_deadline())

    def test_missing_table_is_unavailable(self, storage: Any) -> None:
        with pytest.raises(MembershipUnavailableError):
            _reader(storage=storage).list_revisions(set_id=SET_ID, max_documents=10, deadline=_deadline())

    def test_expired_deadline_is_unavailable_without_querying(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("x"))])
        recording = _RecordingStorage(inner=storage)

        with pytest.raises(MembershipUnavailableError):
            _reader(storage=recording).list_revisions(set_id=SET_ID, max_documents=10, deadline=_deadline(remaining=0))

        assert recording.queries == []

    def test_unsafe_table_name_is_rejected_before_any_query(self, storage: Any) -> None:
        recording = _RecordingStorage(inner=storage)
        reader = _reader(storage=recording, refs={SET_ID: _ref(table='docs"; DROP TABLE x; --')})

        with pytest.raises(MembershipUnavailableError):
            reader.list_revisions(set_id=SET_ID, max_documents=10, deadline=_deadline())

        assert recording.queries == []

    def test_storage_failure_is_unavailable(self) -> None:
        class _Broken:
            def execute_query(self, *, query: str, params: list[Any] | None = None) -> pa.Table:
                raise StorageException(message="boom")

        with pytest.raises(MembershipUnavailableError):
            _reader(storage=_Broken()).list_revisions(set_id=SET_ID, max_documents=10, deadline=_deadline())


class TestReadSourceRow:
    def test_returns_revision_and_current_allowed_users(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=["u1", "u2"], chunks=_inline("x"))])

        row = _reader(storage=storage).read_source_row(set_id=SET_ID, document_id="a", deadline=_deadline())

        assert row == SourceRow(revision="content:h1", allowed_users=("u1", "u2"))

    def test_null_users_stay_null(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("x"))])

        row = _reader(storage=storage).read_source_row(set_id=SET_ID, document_id="a", deadline=_deadline())

        assert row == SourceRow(revision="content:h1", allowed_users=None)

    def test_table_without_access_column_has_null_users(self, storage: Any) -> None:
        _store(storage=storage, rows=[{"id": "a", "doc_id_hash": "h1"}])

        row = _reader(storage=storage).read_source_row(set_id=SET_ID, document_id="a", deadline=_deadline())

        assert row == SourceRow(revision="content:h1", allowed_users=None)

    def test_unknown_id_has_no_row(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("x"))])

        assert _reader(storage=storage).read_source_row(set_id=SET_ID, document_id="zz", deadline=_deadline()) is None

    def test_never_reads_chunk_content(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=["u"], chunks=_inline("secret"))])
        recording = _RecordingStorage(inner=storage)

        _reader(storage=recording).read_source_row(set_id=SET_ID, document_id="a", deadline=_deadline())

        assert "chunked_content" not in " ".join(recording.queries).lower()

    def test_duplicate_rows_are_an_error(self) -> None:
        rows = [{"doc_id_hash": "h1", "allowed_users": None}, {"doc_id_hash": "h2", "allowed_users": None}]
        canned = _CannedStorage(rows=rows, columns=["id", "doc_id_hash", "allowed_users"])

        with pytest.raises(SourceReadError):
            _reader(storage=canned).read_source_row(set_id=SET_ID, document_id="a", deadline=_deadline())

    def test_missing_attachment_is_an_error(self, storage: Any) -> None:
        with pytest.raises(SourceReadError):
            _reader(storage=storage, refs={}).read_source_row(set_id=SET_ID, document_id="a", deadline=_deadline())


class TestReadChunkText:
    def test_reads_the_inline_chunk_at_its_sequence(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("zero", "one"))])

        text = _reader(storage=storage).read_chunk_text(
            set_id=SET_ID, document_id="a", chunk_sequence_number=1, deadline=_deadline()
        )

        assert text == "one"

    def test_reads_the_chunk_from_a_memmap_reference(self, storage: Any, tmp_path: Path) -> None:
        chunk_file = tmp_path / "a_chunks.bin"
        write_chunks_to_file(chunks_list=_inline("zero", "one"), filepath=str(chunk_file))
        _store(
            storage=storage,
            rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks={"chunks_memmap_file": str(chunk_file)})],
        )

        text = _reader(storage=storage).read_chunk_text(
            set_id=SET_ID, document_id="a", chunk_sequence_number=0, deadline=_deadline()
        )

        assert text == "zero"

    def test_missing_sequence_is_none(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("zero"))])

        text = _reader(storage=storage).read_chunk_text(
            set_id=SET_ID, document_id="a", chunk_sequence_number=5, deadline=_deadline()
        )

        assert text is None

    def test_duplicate_sequence_is_an_error(self, storage: Any) -> None:
        chunks = [{"chunk": "p", "chunk_sequence_number": 0}, {"chunk": "q", "chunk_sequence_number": 0}]
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=chunks)])

        with pytest.raises(SourceReadError):
            _reader(storage=storage).read_chunk_text(
                set_id=SET_ID, document_id="a", chunk_sequence_number=0, deadline=_deadline()
            )

    def test_missing_memmap_file_is_an_error(self, storage: Any, tmp_path: Path) -> None:
        reference = {"chunks_memmap_file": str(tmp_path / "gone.bin")}
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=reference)])

        with pytest.raises(SourceReadError):
            _reader(storage=storage).read_chunk_text(
                set_id=SET_ID, document_id="a", chunk_sequence_number=0, deadline=_deadline()
            )

    def test_unknown_document_is_an_error(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("zero"))])

        with pytest.raises(SourceReadError):
            _reader(storage=storage).read_chunk_text(
                set_id=SET_ID, document_id="zz", chunk_sequence_number=0, deadline=_deadline()
            )

    def test_unparseable_chunk_column_is_an_error(self) -> None:
        canned = _CannedStorage(rows=[{"chunked_content": "not json"}], columns=["id", "chunked_content"])

        with pytest.raises(SourceReadError):
            _reader(storage=canned).read_chunk_text(
                set_id=SET_ID, document_id="a", chunk_sequence_number=0, deadline=_deadline()
            )

    def test_reads_only_the_requested_document(self, storage: Any) -> None:
        rows = [
            _row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("a-text")),
            _row(doc_id="b", doc_hash="h2", users=None, chunks=_inline("b-text")),
        ]
        _store(storage=storage, rows=rows)
        recording = _RecordingStorage(inner=storage)

        _reader(storage=recording).read_chunk_text(
            set_id=SET_ID, document_id="a", chunk_sequence_number=0, deadline=_deadline()
        )

        chunk_queries = [query for query in recording.queries if "chunked_content" in query]
        assert len(chunk_queries) == 1
        assert '"id" = ?' in chunk_queries[0]

    def test_expired_deadline_is_an_error_without_querying(self, storage: Any) -> None:
        _store(storage=storage, rows=[_row(doc_id="a", doc_hash="h1", users=None, chunks=_inline("zero"))])
        recording = _RecordingStorage(inner=storage)

        with pytest.raises(SourceReadError):
            _reader(storage=recording).read_chunk_text(
                set_id=SET_ID, document_id="a", chunk_sequence_number=0, deadline=_deadline(remaining=0)
            )

        assert recording.queries == []
