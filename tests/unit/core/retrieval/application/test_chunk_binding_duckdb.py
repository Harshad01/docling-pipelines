# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The chunk proof against the real DuckDB reader: one attachment row decides access, revision and text."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from docpipe.core.assets.common.domain.models.attachment_ref import AttachmentRef
from docpipe.core.assets.derivatives.domain.models.derivative import (
    AclState,
    DocumentSetDerivative,
    GraphResolutionSpec,
    GraphStoreDerivative,
)
from docpipe.core.assets.derivatives.domain.ports.derivative_resolver import DerivativeResolverPort
from docpipe.core.assets.document_sets.adapters.duckdb.source_reader import DuckDBSourceReader
from docpipe.core.operators.graph.domain.projection import SetGrant
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, SourceGrant
from docpipe.core.retrieval.application.chunk_binding import AttachmentChunkBinding
from docpipe.core.retrieval.application.graph_scope_builder import GraphScopeBuilder
from docpipe.storage import StorageFactory
from tests.unit.core.retrieval.application.fakes import CALLER, LOCAL_PRINCIPAL, NAMESPACE, InMemoryAttachments

SET_ID = "set-1"
TABLE = "docs_one"
DOC = "doc-1"
TEXT = "chunk zero"
RESERVED = frozenset({LOCAL_PRINCIPAL})


class _Resolver(DerivativeResolverPort):
    def __init__(self, *, derivatives: list[DocumentSetDerivative]) -> None:
        self._derivatives = derivatives

    def get_for_document_set(self, *, document_set_id: str) -> DocumentSetDerivative:
        raise NotImplementedError

    def list_for_library(self, *, library_id: str) -> list[DocumentSetDerivative]:
        return self._derivatives


def _derivative(*, set_id: str, acl: AclState) -> DocumentSetDerivative:
    store = GraphStoreDerivative(
        backend="neo4j", namespace=NAMESPACE, resolution=GraphResolutionSpec(strategy="lexical", merge_above=0.9)
    )
    return DocumentSetDerivative(document_set_id=set_id, acl_state=acl, graph_stores=[store])


def _builder(*, reader: DuckDBSourceReader, derivatives: list[DocumentSetDerivative]) -> GraphScopeBuilder:
    return GraphScopeBuilder(
        resolver=_Resolver(derivatives=derivatives), membership=reader, reserved_principals=RESERVED
    )


def _protected_grant(*, reader: DuckDBSourceReader) -> SetGrant:
    """The grant the scope builder really issues for the protected set, as the proof will receive it."""
    builder = _builder(reader=reader, derivatives=[_derivative(set_id=SET_ID, acl=AclState.PROTECTED)])
    envelope = builder.build(library_id="library-1", caller=CALLER, deadline=CallDeadline.start())
    return envelope.items[0].scope.grants[0]


@pytest.fixture
def storage(tmp_path: Path) -> Any:
    storage = StorageFactory.create_table_storage(storage_type="duckdb", database_path=str(tmp_path / "sets.duckdb"))
    storage.create_table(table_name=TABLE, schema=_table(doc_hash="h1", users=[CALLER]).schema)
    return storage


@pytest.fixture
def reader(storage: Any) -> DuckDBSourceReader:
    ref = AttachmentRef(backend_type="duckdb", name=TABLE, details={"table_name": TABLE})
    return DuckDBSourceReader(table_storage=storage, attachment_repository=InMemoryAttachments(refs={SET_ID: ref}))


def _table(*, doc_hash: str, users: list[str] | None, text: str = TEXT) -> pa.Table:
    return pa.table(
        {
            "id": [DOC],
            "doc_id_hash": [doc_hash],
            "allowed_users": pa.array([users], type=pa.list_(pa.string())),
            "chunked_content": [[{"chunk": text, "chunk_sequence_number": 0}]],
        }
    )


def _replace_row(*, storage: Any, doc_hash: str, users: list[str] | None) -> None:
    storage.upsert_data(table_name=TABLE, data=_table(doc_hash=doc_hash, users=users))


def _prove(
    *, reader: DuckDBSourceReader, grant: SetGrant, revision: str = "content:h1"
) -> tuple[SourceGrant, str] | None:
    binding = AttachmentChunkBinding(caller=CALLER, reader=reader, reserved_principals=RESERVED)
    return binding.prove_chunk(
        grant=grant,
        document_id=DOC,
        source_revision=revision,
        chunk_sequence_number=0,
        graph_text=TEXT,
        deadline=CallDeadline.start(),
    )


def test_unchanged_row_is_proved(*, storage: Any, reader: DuckDBSourceReader) -> None:
    _replace_row(storage=storage, doc_hash="h1", users=[CALLER])
    grant = _protected_grant(reader=reader)

    proved = _prove(reader=reader, grant=grant)

    assert proved is not None
    assert proved[1] == TEXT


def test_row_replaced_with_another_revision_and_acl_but_the_same_text_is_denied(
    *, storage: Any, reader: DuckDBSourceReader
) -> None:
    _replace_row(storage=storage, doc_hash="h1", users=[CALLER])
    grant = _protected_grant(reader=reader)

    _replace_row(storage=storage, doc_hash="h2", users=["someone-else"])

    assert _prove(reader=reader, grant=grant) is None


def test_row_replaced_with_another_revision_that_still_lists_the_caller_is_denied(
    *, storage: Any, reader: DuckDBSourceReader
) -> None:
    _replace_row(storage=storage, doc_hash="h1", users=[CALLER])
    grant = _protected_grant(reader=reader)

    _replace_row(storage=storage, doc_hash="h2", users=[CALLER])

    assert _prove(reader=reader, grant=grant) is None


def test_acl_revoked_between_scope_build_and_proof_is_denied(*, storage: Any, reader: DuckDBSourceReader) -> None:
    _replace_row(storage=storage, doc_hash="h1", users=[CALLER])
    grant = _protected_grant(reader=reader)
    assert dict(grant.documents) == {DOC: "content:h1"}

    _replace_row(storage=storage, doc_hash="h1", users=["someone-else"])

    assert _prove(reader=reader, grant=grant) is None


def test_scope_for_a_caller_not_listed_holds_no_document(*, storage: Any, reader: DuckDBSourceReader) -> None:
    _replace_row(storage=storage, doc_hash="h1", users=["someone-else"])

    assert dict(_protected_grant(reader=reader).documents) == {}


def test_an_uncountable_unknown_acl_member_of_the_same_graph_makes_the_library_unavailable(
    *, storage: Any, reader: DuckDBSourceReader
) -> None:
    _replace_row(storage=storage, doc_hash="h1", users=[CALLER])
    derivatives = [
        _derivative(set_id=SET_ID, acl=AclState.PROTECTED),
        _derivative(set_id="set-without-attachment", acl=AclState.UNKNOWN),
    ]

    envelope = _builder(reader=reader, derivatives=derivatives).build(
        library_id="library-1", caller=CALLER, deadline=CallDeadline.start()
    )

    assert envelope.items == ()
    assert envelope.reasons == ("unavailable",)
