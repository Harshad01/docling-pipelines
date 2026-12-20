# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for exact source recovery and post-proof quote/span validation (tasks 3.1 and 3.3)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from docpipe.core.assets.common.domain.models.attachment_ref import AttachmentRef
from docpipe.core.assets.document_sets.adapters.duckdb.source_reader import DuckDBSourceReader
from docpipe.core.operators.graph.domain.ports.source_chunk_read import (
    ChunkEvidence,
    SourceChunkReadPort,
    SourceReadError,
    SourceRow,
)
from docpipe.core.operators.graph.domain.projection import ACL_PROTECTED, ACL_UNKNOWN, ACL_UNPROTECTED, SetGrant
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ChunkRef, SourceGrant
from docpipe.core.retrieval.application.source_recovery import SourceRecoveryService, normalize_whitespace_only
from docpipe.storage import StorageFactory
from tests.unit.core.retrieval.application.fakes import (
    CALLER,
    LOCAL_PRINCIPAL,
    FakeDocument,
    FakeSourceStore,
    InMemoryAttachments,
    expire_now,
    make_grant,
)

DOC = "doc-1"
REV = "content:h1"
TEXT = "Acme\u00a0Corp supplies  Northwind\nLimited."
QUOTE = "Acme Corp supplies Northwind Limited."
RESERVED = frozenset({LOCAL_PRINCIPAL})


def _service(*, reader: SourceChunkReadPort, caller: str = CALLER) -> SourceRecoveryService:
    return SourceRecoveryService(caller=caller, reader=reader, reserved_principals=RESERVED)


def _chunk(*, document_id: str = DOC, sequence: int = 0) -> ChunkRef:
    return ChunkRef(document_id=document_id, chunk_sequence_number=sequence)


def _open_grant(*, set_id: str = "open", documents: dict[str, str | None] | None = None) -> SetGrant:
    return make_grant(set_id=set_id, acl_state=ACL_UNPROTECTED, documents=documents or {DOC: REV})


def _protected_grant(*, set_id: str = "prot", documents: dict[str, str | None] | None = None) -> SetGrant:
    return make_grant(set_id=set_id, acl_state=ACL_PROTECTED, documents=documents or {DOC: REV})


class _LeakingReader(SourceChunkReadPort):
    def read_authorized_chunk(
        self,
        *,
        set_id: str,
        document_id: str,
        chunk_sequence_number: int,
        is_authorized: Callable[[SourceRow], bool],
        deadline: CallDeadline,
    ) -> str | None:
        raise SourceReadError("secret-text allowed_users=alice postgres://user:pass@host/db")

    def read_authorized_chunk_evidence(
        self,
        *,
        set_id: str,
        document_id: str,
        chunk_sequence_number: int,
        is_authorized: Callable[[SourceRow], bool],
        deadline: CallDeadline,
    ) -> ChunkEvidence | None:
        raise SourceReadError("secret-text allowed_users=alice postgres://user:pass@host/db")


class TestRecoverChunk:
    def test_recovers_exact_chunk_text_and_provenance(self) -> None:
        store = FakeSourceStore()
        store.add(
            set_id="open",
            document_id=DOC,
            document=FakeDocument(
                "h1",
                chunks=(TEXT,),
                pages=((2, 4),),
                document_name="contract.pdf",
                document_location="/docs/contract.pdf",
            ),
        )

        result = _service(reader=store).recover_chunk(
            grant=_open_grant(),
            chunk=_chunk(),
            source_revision=REV,
            graph_text=TEXT,
            deadline=CallDeadline.start(),
        )

        assert result.reason is None
        assert result.value is not None
        assert result.value.grant == SourceGrant(set_id="open", document_id=DOC, source_revision=REV)
        assert result.value.chunk_sequence_number == 0
        assert result.value.text == TEXT
        assert result.value.pages == (2, 4)
        assert result.value.document_name == "contract.pdf"
        assert result.value.document_location == "/docs/contract.pdf"

    def test_missing_native_pages_and_metadata_stay_none(self) -> None:
        store = FakeSourceStore()
        store.add(set_id="open", document_id=DOC, document=FakeDocument("h1", chunks=(TEXT,)))

        result = _service(reader=store).recover_chunk(
            grant=_open_grant(),
            chunk=_chunk(),
            source_revision=REV,
            graph_text=TEXT,
            deadline=CallDeadline.start(),
        )

        assert result.reason is None
        assert result.value is not None
        assert result.value.pages is None
        assert result.value.document_name is None
        assert result.value.document_location is None

    @pytest.mark.parametrize("graph_text", [None, ""])
    def test_missing_or_empty_graph_text_returns_source_unavailable_without_reading(
        self, graph_text: str | None
    ) -> None:
        store = FakeSourceStore()
        store.add(set_id="open", document_id=DOC, document=FakeDocument("h1", chunks=(TEXT,)))

        result = _service(reader=store).recover_chunk(
            grant=_open_grant(),
            chunk=_chunk(),
            source_revision=REV,
            graph_text=graph_text,
            deadline=CallDeadline.start(),
        )

        assert result.value is None
        assert result.reason == "source_unavailable"
        assert store.reads == []

    def test_missing_attachment_chunk_returns_source_unavailable(self) -> None:
        store = FakeSourceStore()
        store.add(set_id="open", document_id=DOC, document=FakeDocument("h1", chunks=(TEXT,)))

        result = _service(reader=store).recover_chunk(
            grant=_open_grant(),
            chunk=_chunk(sequence=3),
            source_revision=REV,
            graph_text=TEXT,
            deadline=CallDeadline.start(),
        )

        assert result.value is None
        assert result.reason == "source_unavailable"

    @pytest.mark.parametrize("users", [None, (), ("other-user",)])
    def test_denied_source_returns_source_unavailable_without_reading_chunk(
        self, users: tuple[str, ...] | None
    ) -> None:
        store = FakeSourceStore()
        store.add(set_id="prot", document_id=DOC, document=FakeDocument("h1", users=users, chunks=(TEXT,)))

        result = _service(reader=store).recover_chunk(
            grant=_protected_grant(),
            chunk=_chunk(),
            source_revision=REV,
            graph_text=TEXT,
            deadline=CallDeadline.start(),
        )

        assert result.value is None
        assert result.reason == "source_unavailable"
        assert store.chunk_reads == []

    def test_reserved_principal_is_denied(self) -> None:
        store = FakeSourceStore()
        store.add(set_id="prot", document_id=DOC, document=FakeDocument("h1", users=(LOCAL_PRINCIPAL,), chunks=(TEXT,)))

        result = _service(reader=store, caller=LOCAL_PRINCIPAL).recover_chunk(
            grant=_protected_grant(),
            chunk=_chunk(),
            source_revision=REV,
            graph_text=TEXT,
            deadline=CallDeadline.start(),
        )

        assert result.value is None
        assert result.reason == "source_unavailable"
        assert store.chunk_reads == []

    def test_reader_error_is_sanitized_to_source_unavailable(self) -> None:
        result = _service(reader=_LeakingReader()).recover_chunk(
            grant=_open_grant(),
            chunk=_chunk(),
            source_revision=REV,
            graph_text=TEXT,
            deadline=CallDeadline.start(),
        )

        assert result.value is None
        assert result.reason == "source_unavailable"

    def test_deadline_expiring_during_read_returns_source_unavailable(self) -> None:
        store = FakeSourceStore()
        store.add(set_id="open", document_id=DOC, document=FakeDocument("h1", chunks=(TEXT,)))
        deadline = CallDeadline.start()
        store.on_read = lambda: expire_now(deadline=deadline)

        result = _service(reader=store).recover_chunk(
            grant=_open_grant(),
            chunk=_chunk(),
            source_revision=REV,
            graph_text=TEXT,
            deadline=deadline,
        )

        assert result.value is None
        assert result.reason == "source_unavailable"


class TestRecoverEvidenceQuoteValidation:
    def test_whitespace_only_normalization_handles_unicode_spaces_and_preserves_case(self) -> None:
        assert normalize_whitespace_only(text="Acme\u00a0\u2003Corp\n\tLtd.") == "Acme Corp Ltd."
        assert normalize_whitespace_only(text="Acme") != normalize_whitespace_only(text="acme")

    def test_matching_quote_with_unicode_whitespace_variation_preserves_original_fields(self) -> None:
        store = FakeSourceStore()
        store.add(
            set_id="open",
            document_id=DOC,
            document=FakeDocument("h1", chunks=(TEXT,), pages=((5,),), document_name="doc.pdf"),
        )

        result = _service(reader=store).recover_evidence(
            grant=_open_grant(),
            chunk=_chunk(),
            source_revision=REV,
            graph_text=TEXT,
            quote=QUOTE,
            quote_start=0,
            quote_end=len(TEXT),
            deadline=CallDeadline.start(),
        )

        assert result.reason is None
        assert result.value is not None
        assert result.value.quote == QUOTE
        assert result.value.quote_start == 0
        assert result.value.quote_end == len(TEXT)
        assert result.value.source_text == TEXT
        assert result.value.pages == (5,)
        assert result.value.document_name == "doc.pdf"

    def test_case_mismatch_is_rejected(self) -> None:
        store = FakeSourceStore()
        store.add(set_id="open", document_id=DOC, document=FakeDocument("h1", chunks=(TEXT,)))

        result = _service(reader=store).recover_evidence(
            grant=_open_grant(),
            chunk=_chunk(),
            source_revision=REV,
            graph_text=TEXT,
            quote=QUOTE.lower(),
            quote_start=0,
            quote_end=len(TEXT),
            deadline=CallDeadline.start(),
        )

        assert result.value is None
        assert result.reason == "source_unavailable"

    @pytest.mark.parametrize(
        ("quote", "start", "end"),
        [
            (QUOTE, 1, len(TEXT)),  # shifted start
            (QUOTE, 0, len(TEXT) - 2),  # shifted end
            (QUOTE, 0, len(TEXT) + 1),  # past end
            (QUOTE, -1, len(TEXT)),  # negative start
            (QUOTE, 5, 5),  # empty span
            (QUOTE, 10, 5),  # inverted span
            (QUOTE, 0, None),  # only start set
            (QUOTE, None, len(TEXT)),  # only end set
            (QUOTE, True, len(TEXT)),  # bool start
            (QUOTE, 0, True),  # bool end
            ("   \u00a0", 0, 4),  # blank quote
        ],
    )
    def test_stale_or_invalid_offsets_and_quotes_return_source_unavailable(
        self, quote: str, start: Any, end: Any
    ) -> None:
        store = FakeSourceStore()
        store.add(set_id="open", document_id=DOC, document=FakeDocument("h1", chunks=(TEXT,)))

        result = _service(reader=store).recover_evidence(
            grant=_open_grant(),
            chunk=_chunk(),
            source_revision=REV,
            graph_text=TEXT,
            quote=quote,
            quote_start=start,
            quote_end=end,
            deadline=CallDeadline.start(),
        )

        assert result.value is None
        assert result.reason == "source_unavailable"

    def test_both_offsets_null_accepts_only_present_normalized_quote(self) -> None:
        store = FakeSourceStore()
        store.add(set_id="open", document_id=DOC, document=FakeDocument("h1", chunks=(TEXT,)))
        service = _service(reader=store)

        present = service.recover_evidence(
            grant=_open_grant(),
            chunk=_chunk(),
            source_revision=REV,
            graph_text=TEXT,
            quote="supplies Northwind",
            quote_start=None,
            quote_end=None,
            deadline=CallDeadline.start(),
        )
        absent = service.recover_evidence(
            grant=_open_grant(),
            chunk=_chunk(),
            source_revision=REV,
            graph_text=TEXT,
            quote="supplies Contoso",
            quote_start=None,
            quote_end=None,
            deadline=CallDeadline.start(),
        )

        assert present.reason is None and present.value is not None
        assert present.value.quote_start is None and present.value.quote_end is None
        assert absent.value is None and absent.reason == "source_unavailable"

    def test_matching_quote_with_unproved_revision_is_omitted_without_validating_quote(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        store = FakeSourceStore()
        # Attachment moved to h2, while the grant and graph still reference h1.
        store.add(set_id="open", document_id=DOC, document=FakeDocument("h2", chunks=(TEXT,)))
        checked = False

        def fail_if_called(**kwargs: Any) -> bool:
            nonlocal checked
            checked = True
            return True

        monkeypatch.setattr(SourceRecoveryService, "_quote_matches_chunk", staticmethod(fail_if_called))

        result = _service(reader=store).recover_evidence(
            grant=_open_grant(),
            chunk=_chunk(),
            source_revision=REV,
            graph_text=TEXT,
            quote=QUOTE,
            quote_start=0,
            quote_end=len(TEXT),
            deadline=CallDeadline.start(),
        )

        assert result.value is None
        assert result.reason == "source_unavailable"
        assert checked is False
        assert store.chunk_reads == []

    def test_matching_quote_under_unknown_acl_state_is_omitted(self) -> None:
        store = FakeSourceStore()
        store.add(set_id="unk", document_id=DOC, document=FakeDocument("h1", chunks=(TEXT,)))

        result = _service(reader=store).recover_evidence(
            grant=make_grant(set_id="unk", acl_state=ACL_UNKNOWN, documents={DOC: REV}),
            chunk=_chunk(),
            source_revision=REV,
            graph_text=TEXT,
            quote=QUOTE,
            quote_start=0,
            quote_end=len(TEXT),
            deadline=CallDeadline.start(),
        )

        assert result.value is None
        assert result.reason == "source_unavailable"
        assert store.reads == []


class TestSourceRecoveryDuckDB:
    @staticmethod
    def _build_reader(*, tmp_path: Path, tables: dict[str, pa.Table]) -> DuckDBSourceReader:
        storage = StorageFactory.create_table_storage(
            storage_type="duckdb", database_path=str(tmp_path / "sets.duckdb")
        )
        refs: dict[str, AttachmentRef] = {}
        for set_id, table in tables.items():
            table_name = f"tbl_{set_id}"
            storage.create_table(table_name=table_name, schema=table.schema)
            storage.upsert_data(table_name=table_name, data=table)
            refs[set_id] = AttachmentRef(backend_type="duckdb", name=table_name, details={"table_name": table_name})
        return DuckDBSourceReader(table_storage=storage, attachment_repository=InMemoryAttachments(refs=refs))

    @staticmethod
    def _row_table(
        *,
        doc_hash: str,
        users: list[str] | None,
        text: str,
        page_no: int | None = 1,
        name: str | None = "file.pdf",
        path: str | None = "/docs/file.pdf",
    ) -> pa.Table:
        structure = None if page_no is None else {"pages": [{"page_no": page_no}]}
        return pa.table(
            {
                "id": [DOC],
                "doc_id_hash": [doc_hash],
                "allowed_users": pa.array([users], type=pa.list_(pa.string())),
                "name": pa.array([name], type=pa.string()),
                "path": pa.array([path], type=pa.string()),
                "chunked_content": [[{"chunk": text, "chunk_sequence_number": 0, "structure": structure}]],
            }
        )

    @pytest.mark.parametrize("write_order", [("open", "prot"), ("prot", "open")])
    def test_same_id_open_and_protected_revisions_in_both_write_orders_denied_protected(
        self, *, tmp_path: Path, write_order: tuple[str, str]
    ) -> None:
        shared_quote = "Acme supplies Northwind."
        open_table = self._row_table(doc_hash="h-open", users=None, text=shared_quote, page_no=1, name="open.pdf")
        prot_table = self._row_table(
            doc_hash="h-prot", users=["someone-else"], text=shared_quote, page_no=2, name="prot.pdf"
        )
        available = {"open": open_table, "prot": prot_table}
        tables = {set_id: available[set_id] for set_id in write_order}
        service = _service(reader=self._build_reader(tmp_path=tmp_path, tables=tables))

        open_grant = _open_grant(set_id="open", documents={DOC: "content:h-open"})
        prot_grant = _protected_grant(set_id="prot", documents={DOC: "content:h-prot"})

        open_result = service.recover_evidence(
            grant=open_grant,
            chunk=_chunk(),
            source_revision="content:h-open",
            graph_text=shared_quote,
            quote=shared_quote,
            quote_start=0,
            quote_end=len(shared_quote),
            deadline=CallDeadline.start(),
        )
        prot_result = service.recover_evidence(
            grant=prot_grant,
            chunk=_chunk(),
            source_revision="content:h-prot",
            graph_text=shared_quote,
            quote=shared_quote,
            quote_start=0,
            quote_end=len(shared_quote),
            deadline=CallDeadline.start(),
        )
        cross_revision = service.recover_evidence(
            grant=open_grant,
            chunk=_chunk(),
            source_revision="content:h-prot",
            graph_text=shared_quote,
            quote=shared_quote,
            quote_start=0,
            quote_end=len(shared_quote),
            deadline=CallDeadline.start(),
        )

        assert open_result.reason is None and open_result.value is not None
        assert open_result.value.grant.set_id == "open"
        assert open_result.value.pages == (1,)
        assert open_result.value.document_name == "open.pdf"
        assert prot_result.value is None and prot_result.reason == "source_unavailable"
        assert cross_revision.value is None and cross_revision.reason == "source_unavailable"

    @pytest.mark.parametrize("write_order", [("open", "prot"), ("prot", "open")])
    def test_same_id_open_and_authorized_protected_revisions_stay_bound_to_their_own_set(
        self, *, tmp_path: Path, write_order: tuple[str, str]
    ) -> None:
        shared_quote = "Acme supplies Northwind."
        open_table = self._row_table(doc_hash="h-open", users=None, text=shared_quote, page_no=1, name="open.pdf")
        prot_table = self._row_table(doc_hash="h-prot", users=[CALLER], text=shared_quote, page_no=3, name="prot.pdf")
        available = {"open": open_table, "prot": prot_table}
        tables = {set_id: available[set_id] for set_id in write_order}
        service = _service(reader=self._build_reader(tmp_path=tmp_path, tables=tables))

        open_grant = _open_grant(set_id="open", documents={DOC: "content:h-open"})
        prot_grant = _protected_grant(set_id="prot", documents={DOC: "content:h-prot"})

        open_ok = service.recover_evidence(
            grant=open_grant,
            chunk=_chunk(),
            source_revision="content:h-open",
            graph_text=shared_quote,
            quote=shared_quote,
            quote_start=0,
            quote_end=len(shared_quote),
            deadline=CallDeadline.start(),
        )
        prot_ok = service.recover_evidence(
            grant=prot_grant,
            chunk=_chunk(),
            source_revision="content:h-prot",
            graph_text=shared_quote,
            quote=shared_quote,
            quote_start=0,
            quote_end=len(shared_quote),
            deadline=CallDeadline.start(),
        )
        swapped = service.recover_evidence(
            grant=prot_grant,
            chunk=_chunk(),
            source_revision="content:h-open",
            graph_text=shared_quote,
            quote=shared_quote,
            quote_start=0,
            quote_end=len(shared_quote),
            deadline=CallDeadline.start(),
        )

        assert open_ok.reason is None and open_ok.value is not None and open_ok.value.pages == (1,)
        assert prot_ok.reason is None and prot_ok.value is not None and prot_ok.value.pages == (3,)
        assert swapped.value is None and swapped.reason == "source_unavailable"

    def test_failed_refresh_omits_broken_source_while_unrelated_open_document_remains_usable(
        self, *, tmp_path: Path
    ) -> None:
        shared_quote = "Acme supplies Northwind."
        open_table = self._row_table(doc_hash="h-open", users=None, text=shared_quote, page_no=2, name="open.pdf")
        broken_refresh_table = pa.table(
            {
                "id": [DOC],
                "doc_id_hash": ["h-broken"],
                "allowed_users": pa.array([None], type=pa.list_(pa.string())),
                "name": pa.array(["broken.pdf"], type=pa.string()),
                "path": pa.array(["/docs/broken.pdf"], type=pa.string()),
                "chunked_content": [{"chunks_memmap_file": str(tmp_path / "missing_after_refresh.bin")}],
            }
        )
        service = _service(
            reader=self._build_reader(tmp_path=tmp_path, tables={"open": open_table, "refresh": broken_refresh_table})
        )

        failed = service.recover_evidence(
            grant=_open_grant(set_id="refresh", documents={DOC: "content:h-broken"}),
            chunk=_chunk(),
            source_revision="content:h-broken",
            graph_text=shared_quote,
            quote=shared_quote,
            quote_start=0,
            quote_end=len(shared_quote),
            deadline=CallDeadline.start(),
        )
        open_ok = service.recover_evidence(
            grant=_open_grant(set_id="open", documents={DOC: "content:h-open"}),
            chunk=_chunk(),
            source_revision="content:h-open",
            graph_text=shared_quote,
            quote=shared_quote,
            quote_start=0,
            quote_end=len(shared_quote),
            deadline=CallDeadline.start(),
        )

        assert failed.value is None and failed.reason == "source_unavailable"
        assert open_ok.reason is None and open_ok.value is not None
        assert open_ok.value.document_name == "open.pdf"
