# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for exact vector hydration: unmapped and unsupported targets are withheld, never approximated."""

from __future__ import annotations

from typing import ClassVar

import pytest

from docpipe.core.assets.derivatives.domain.models.derivative import ColumnMapping, VectorStoreDerivative
from docpipe.core.operators.graph.domain.projection import ACL_PROTECTED, ACL_UNKNOWN, ACL_UNPROTECTED, SetGrant
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ReadEnvelope, SourceGrant
from docpipe.core.retrieval.application.chunk_binding import AttachmentChunkBinding
from docpipe.core.retrieval.application.vector_hydration import (
    ChunkIdentityFields,
    HydratedChunk,
    VectorChunkHydration,
)
from docpipe.core.retrieval.domain.ports.vector_chunk_read import (
    AclFilter,
    ExactChunkFields,
    ExactChunkRequest,
    VectorChunkReadPort,
    VectorReadError,
)
from tests.unit.core.retrieval.application.fakes import (
    CALLER,
    LOCAL_PRINCIPAL,
    FakeDocument,
    FakeSourceStore,
    expire_now,
    make_grant,
)

DOC = "doc-1"
REVISION = "content:h1"
CHUNK_TEXT = "chunk zero"
INDEX = "chunks-index"

IDENTITY = ChunkIdentityFields(chunk_sequence_number="chunk_seq", revision="source_revision", set_scope="set_id")
EXACT_FIELDS = ExactChunkFields(
    document_id="document_id",
    chunk_sequence_number="chunk_seq",
    revision="source_revision",
    set_scope="set_id",
    text="text",
)


class FakeVectorReader(VectorChunkReadPort):
    """Returns a fixed answer and records every request, so tests can prove when the index was never read."""

    supports_acl_filter: ClassVar[bool] = True

    def __init__(
        self, *, text: str | None = CHUNK_TEXT, error: VectorReadError | None = None, expire_on_read: bool = False
    ) -> None:
        self.text = text
        self.error = error
        self.expire_on_read = expire_on_read
        self.requests: list[ExactChunkRequest] = []

    def read_exact_chunk(self, *, request: ExactChunkRequest, deadline: CallDeadline) -> str | None:
        self.requests.append(request)
        if self.expire_on_read:
            expire_now(deadline=deadline)
        if self.error is not None:
            raise self.error
        return self.text


class FakeUnfilteredReader(FakeVectorReader):
    """A store such as Milvus or Weaviate that cannot filter on allowed_users."""

    supports_acl_filter: ClassVar[bool] = False


def _store(*, provider: str = "opensearch", column_mapping: ColumnMapping | None = None) -> VectorStoreDerivative:
    return VectorStoreDerivative(
        provider=provider, path=INDEX, column_mapping=column_mapping or ColumnMapping(allowed_users="allowed_users")
    )


def _open_grant(set_id: str = "open") -> SetGrant:
    return make_grant(set_id=set_id, acl_state=ACL_UNPROTECTED, documents={DOC: REVISION})


def _protected_grant(set_id: str = "prot") -> SetGrant:
    return make_grant(set_id=set_id, acl_state=ACL_PROTECTED, documents={DOC: REVISION})


def _attachments(*, set_id: str, document: FakeDocument | None = None) -> FakeSourceStore:
    source = FakeSourceStore()
    source.add(set_id=set_id, document_id=DOC, document=document or FakeDocument("h1", users=(CALLER,)))
    return source


def _hydration(
    *, source: FakeSourceStore, readers: dict[str, VectorChunkReadPort], caller: str = CALLER
) -> VectorChunkHydration:
    binding = AttachmentChunkBinding(caller=caller, reader=source, reserved_principals=frozenset({LOCAL_PRINCIPAL}))
    return VectorChunkHydration(caller=caller, binding=binding, readers=readers)


def _hydrate(
    *,
    hydration: VectorChunkHydration,
    grant: SetGrant,
    store: VectorStoreDerivative | None = None,
    identity: ChunkIdentityFields = IDENTITY,
    graph_text: str | None = CHUNK_TEXT,
    sequence: int = 0,
) -> ReadEnvelope[HydratedChunk]:
    return hydration.hydrate(
        store=store or _store(),
        identity=identity,
        grant=grant,
        document_id=DOC,
        source_revision=REVISION,
        chunk_sequence_number=sequence,
        graph_text=graph_text,
        deadline=CallDeadline.start(),
    )


def _assert_withheld(result: ReadEnvelope[HydratedChunk], *, reason: str) -> None:
    assert result.items == ()
    assert result.incomplete is True
    assert result.reasons == (reason,)


class TestUnmappedIdentity:
    @pytest.mark.parametrize(
        "identity",
        [
            ChunkIdentityFields(),
            ChunkIdentityFields(revision="source_revision", set_scope="set_id"),
            ChunkIdentityFields(chunk_sequence_number="chunk_seq", set_scope="set_id"),
            ChunkIdentityFields(chunk_sequence_number="chunk_seq", revision="source_revision"),
            ChunkIdentityFields(chunk_sequence_number="  ", revision="source_revision", set_scope="set_id"),
            ChunkIdentityFields(chunk_sequence_number="chunk_seq", revision="", set_scope="set_id"),
        ],
        ids=["none", "no-sequence", "no-revision", "no-set-scope", "blank-sequence", "empty-revision"],
    )
    def test_any_undocumented_identity_field_withholds_without_reading_anything(
        self, identity: ChunkIdentityFields
    ) -> None:
        reader = FakeVectorReader()
        source = _attachments(set_id="open")

        result = _hydrate(
            hydration=_hydration(source=source, readers={"opensearch": reader}), grant=_open_grant(), identity=identity
        )

        _assert_withheld(result, reason="unavailable")
        assert reader.requests == []
        assert source.reads == []

    def test_the_document_key_is_not_a_chunk_key(self) -> None:
        store = _store(column_mapping=ColumnMapping(document_id="doc_key", text="body"))
        reader = FakeVectorReader()

        result = _hydrate(
            hydration=_hydration(source=_attachments(set_id="open"), readers={"opensearch": reader}),
            grant=_open_grant(),
            store=store,
            identity=ChunkIdentityFields(),
        )

        _assert_withheld(result, reason="unavailable")
        assert reader.requests == []

    @pytest.mark.parametrize(
        "identity",
        [
            ChunkIdentityFields(chunk_sequence_number="document_id", revision="source_revision", set_scope="set_id"),
            ChunkIdentityFields(chunk_sequence_number="chunk_seq", revision="chunk_seq", set_scope="set_id"),
            ChunkIdentityFields(chunk_sequence_number="chunk_seq", revision="source_revision", set_scope="text"),
        ],
        ids=["sequence-is-the-document-key", "revision-is-the-sequence", "set-scope-is-the-text"],
    )
    def test_two_identity_fields_sharing_one_index_field_cannot_prove_anything(
        self, identity: ChunkIdentityFields
    ) -> None:
        reader = FakeVectorReader()

        result = _hydrate(
            hydration=_hydration(source=_attachments(set_id="open"), readers={"opensearch": reader}),
            grant=_open_grant(),
            identity=identity,
        )

        _assert_withheld(result, reason="unavailable")
        assert reader.requests == []

    @pytest.mark.parametrize("acl_field", ["document_id", "chunk_seq", "source_revision", "set_id", "text", " text "])
    def test_an_acl_field_sharing_a_name_with_an_identity_field_cannot_prove_anything(self, acl_field: str) -> None:
        reader = FakeVectorReader()

        result = _hydrate(
            hydration=_hydration(source=_attachments(set_id="prot"), readers={"opensearch": reader}),
            grant=_protected_grant(),
            store=_store(column_mapping=ColumnMapping(allowed_users=acl_field)),
        )

        _assert_withheld(result, reason="unavailable")
        assert reader.requests == []

    def test_a_target_without_a_registered_reader_is_withheld(self) -> None:
        source = _attachments(set_id="open")

        result = _hydrate(
            hydration=_hydration(source=source, readers={}), grant=_open_grant(), store=_store(provider="milvus")
        )

        _assert_withheld(result, reason="unavailable")
        assert source.reads == []


class TestProtectedSets:
    def test_a_protected_set_without_an_acl_mapping_is_withheld_not_read_unfiltered(self) -> None:
        reader = FakeVectorReader()
        source = _attachments(set_id="prot")

        result = _hydrate(
            hydration=_hydration(source=source, readers={"opensearch": reader}),
            grant=_protected_grant(),
            store=_store(column_mapping=ColumnMapping()),
        )

        _assert_withheld(result, reason="unavailable")
        assert reader.requests == []

    @pytest.mark.parametrize("provider", ["milvus", "weaviate"])
    def test_protected_milvus_and_weaviate_are_withheld_even_with_an_acl_mapping(self, provider: str) -> None:
        reader = FakeUnfilteredReader()

        result = _hydrate(
            hydration=_hydration(source=_attachments(set_id="prot"), readers={provider: reader}),
            grant=_protected_grant(),
            store=_store(provider=provider),
        )

        _assert_withheld(result, reason="unavailable")
        assert reader.requests == []

    @pytest.mark.parametrize("provider", ["milvus", "weaviate"])
    def test_an_unprotected_set_does_not_need_an_acl_filter(self, provider: str) -> None:
        reader = FakeUnfilteredReader()

        result = _hydrate(
            hydration=_hydration(source=_attachments(set_id="open"), readers={provider: reader}),
            grant=_open_grant(),
            store=_store(provider=provider),
        )

        assert [item.text for item in result.items] == [CHUNK_TEXT]
        assert reader.requests[0].acl is None

    def test_a_protected_read_carries_the_mapped_acl_field_and_the_caller(self) -> None:
        reader = FakeVectorReader()

        result = _hydrate(
            hydration=_hydration(source=_attachments(set_id="prot"), readers={"opensearch": reader}),
            grant=_protected_grant(),
            store=_store(column_mapping=ColumnMapping(allowed_users="acl_users")),
        )

        assert result.incomplete is False
        assert reader.requests[0].acl == AclFilter(field="acl_users", user=CALLER)

    def test_a_caller_not_listed_on_the_attachment_never_reaches_the_index(self) -> None:
        reader = FakeVectorReader()
        source = _attachments(set_id="prot", document=FakeDocument("h1", users=("someone-else",)))

        result = _hydrate(hydration=_hydration(source=source, readers={"opensearch": reader}), grant=_protected_grant())

        _assert_withheld(result, reason="source_unavailable")
        assert reader.requests == []

    def test_the_reserved_principal_never_reaches_a_protected_index(self) -> None:
        reader = FakeVectorReader()
        source = _attachments(set_id="prot", document=FakeDocument("h1", users=(LOCAL_PRINCIPAL,)))

        result = _hydrate(
            hydration=_hydration(source=source, readers={"opensearch": reader}, caller=LOCAL_PRINCIPAL),
            grant=_protected_grant(),
        )

        _assert_withheld(result, reason="source_unavailable")
        assert reader.requests == []


class TestBindingComesFirst:
    def test_an_exactly_mapped_hit_whose_attachment_chunk_is_missing_is_not_hydrated(self) -> None:
        reader = FakeVectorReader(text="chunk one")
        source = _attachments(set_id="open", document=FakeDocument("h1", chunks=(CHUNK_TEXT,)))

        result = _hydrate(
            hydration=_hydration(source=source, readers={"opensearch": reader}),
            grant=_open_grant(),
            graph_text="chunk one",
            sequence=1,
        )

        _assert_withheld(result, reason="source_unavailable")
        assert reader.requests == []

    @pytest.mark.parametrize("graph_text", [None, ""])
    def test_a_vector_hit_never_stands_in_for_missing_graph_text(self, graph_text: str | None) -> None:
        reader = FakeVectorReader()

        result = _hydrate(
            hydration=_hydration(source=_attachments(set_id="open"), readers={"opensearch": reader}),
            grant=_open_grant(),
            graph_text=graph_text,
        )

        _assert_withheld(result, reason="source_unavailable")
        assert reader.requests == []

    def test_a_rechunked_attachment_is_not_hydrated(self) -> None:
        reader = FakeVectorReader()
        source = _attachments(set_id="open", document=FakeDocument("h1", chunks=("moved",)))

        result = _hydrate(hydration=_hydration(source=source, readers={"opensearch": reader}), grant=_open_grant())

        _assert_withheld(result, reason="source_unavailable")
        assert reader.requests == []

    def test_an_unknown_acl_state_contributes_nothing(self) -> None:
        reader = FakeVectorReader()
        grant = make_grant(set_id="unknown", acl_state=ACL_UNKNOWN, documents={DOC: REVISION})

        result = _hydrate(
            hydration=_hydration(source=_attachments(set_id="unknown"), readers={"opensearch": reader}), grant=grant
        )

        _assert_withheld(result, reason="source_unavailable")
        assert reader.requests == []


class TestIndexAnswer:
    def test_an_exact_hit_equal_to_the_attachment_chunk_is_hydrated_for_its_own_grant(self) -> None:
        reader = FakeVectorReader()

        result = _hydrate(
            hydration=_hydration(source=_attachments(set_id="open"), readers={"opensearch": reader}),
            grant=_open_grant(),
        )

        assert result.items == (
            HydratedChunk(grant=SourceGrant(set_id="open", document_id=DOC, source_revision=REVISION), text=CHUNK_TEXT),
        )
        assert result.incomplete is False
        assert reader.requests == [
            ExactChunkRequest(
                index=INDEX,
                fields=EXACT_FIELDS,
                document_id=DOC,
                chunk_sequence_number=0,
                source_revision=REVISION,
                set_id="open",
                acl=None,
            )
        ]

    def test_upstream_defaults_apply_to_the_document_key_and_text_only(self) -> None:
        reader = FakeVectorReader()
        store = _store(column_mapping=ColumnMapping(document_id=None, text=None))

        _hydrate(
            hydration=_hydration(source=_attachments(set_id="open"), readers={"opensearch": reader}),
            grant=_open_grant(),
            store=store,
        )

        fields = reader.requests[0].fields
        assert (fields.document_id, fields.text) == ("document_id", "text")

    def test_mapped_names_are_used_instead_of_the_defaults(self) -> None:
        reader = FakeVectorReader()
        store = _store(column_mapping=ColumnMapping(document_id="doc_key", text="body"))

        _hydrate(
            hydration=_hydration(source=_attachments(set_id="open"), readers={"opensearch": reader}),
            grant=_open_grant(),
            store=store,
        )

        fields = reader.requests[0].fields
        assert (fields.document_id, fields.text) == ("doc_key", "body")

    def test_mapped_names_are_trimmed_before_they_reach_the_reader(self) -> None:
        reader = FakeVectorReader()

        _hydrate(
            hydration=_hydration(source=_attachments(set_id="open"), readers={"opensearch": reader}),
            grant=_open_grant(),
            store=_store(column_mapping=ColumnMapping(document_id=" doc_key ", text="body\n")),
            identity=ChunkIdentityFields(
                chunk_sequence_number=" chunk_seq", revision="source_revision ", set_scope="set_id"
            ),
        )

        fields = reader.requests[0].fields
        assert (fields.document_id, fields.chunk_sequence_number, fields.revision, fields.text) == (
            "doc_key",
            "chunk_seq",
            "source_revision",
            "body",
        )

    @pytest.mark.parametrize("blank", ["", "   "], ids=["empty", "spaces"])
    @pytest.mark.parametrize("mapped", ["document_id", "text"])
    def test_a_blank_document_or_text_mapping_withholds_instead_of_using_the_default(
        self, mapped: str, blank: str
    ) -> None:
        reader = FakeVectorReader()

        result = _hydrate(
            hydration=_hydration(source=_attachments(set_id="open"), readers={"opensearch": reader}),
            grant=_open_grant(),
            store=_store(column_mapping=ColumnMapping(**{mapped: blank})),
        )

        _assert_withheld(result, reason="unavailable")
        assert reader.requests == []

    def test_no_matching_row_is_withheld_after_one_read_without_a_fallback(self) -> None:
        reader = FakeVectorReader(text=None)

        result = _hydrate(
            hydration=_hydration(source=_attachments(set_id="open"), readers={"opensearch": reader}),
            grant=_open_grant(),
        )

        _assert_withheld(result, reason="source_unavailable")
        assert len(reader.requests) == 1

    def test_a_hit_whose_text_differs_from_the_attachment_chunk_is_not_hydrated(self) -> None:
        reader = FakeVectorReader(text="a nearby chunk")

        result = _hydrate(
            hydration=_hydration(source=_attachments(set_id="open"), readers={"opensearch": reader}),
            grant=_open_grant(),
        )

        _assert_withheld(result, reason="source_unavailable")

    def test_an_index_failure_is_unavailable(self) -> None:
        reader = FakeVectorReader(error=VectorReadError("duplicate rows"))

        result = _hydrate(
            hydration=_hydration(source=_attachments(set_id="open"), readers={"opensearch": reader}),
            grant=_open_grant(),
        )

        _assert_withheld(result, reason="unavailable")

    def test_a_read_that_returns_after_the_deadline_reports_the_deadline(self) -> None:
        reader = FakeVectorReader(expire_on_read=True)

        result = _hydrate(
            hydration=_hydration(source=_attachments(set_id="open"), readers={"opensearch": reader}),
            grant=_open_grant(),
        )

        _assert_withheld(result, reason="deadline")

    def test_an_index_failure_at_the_deadline_reports_the_deadline(self) -> None:
        reader = FakeVectorReader(error=VectorReadError("timed out"), expire_on_read=True)

        result = _hydrate(
            hydration=_hydration(source=_attachments(set_id="open"), readers={"opensearch": reader}),
            grant=_open_grant(),
        )

        _assert_withheld(result, reason="deadline")
