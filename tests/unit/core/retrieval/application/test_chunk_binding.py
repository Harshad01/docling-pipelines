# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the chunk binding proof of design decision 4."""

from __future__ import annotations

import pytest

from docpipe.core.operators.graph.domain.ports.graph_read import ChunkBindingVerifier, GraphChunk
from docpipe.core.operators.graph.domain.projection import ACL_PROTECTED, ACL_UNKNOWN, ACL_UNPROTECTED, SetGrant
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ChunkRef, SourceGrant
from docpipe.core.retrieval.application.chunk_binding import AttachmentChunkBinding
from tests.unit.core.retrieval.application.fakes import (
    CALLER,
    LOCAL_PRINCIPAL,
    FakeDocument,
    FakeSourceStore,
    expire_now,
    make_grant,
    make_scope,
)

DOC = "doc-1"
REVISION = "content:h1"
GRAPH_TEXT = "chunk zero"


def _binding(store: FakeSourceStore) -> AttachmentChunkBinding:
    return AttachmentChunkBinding(caller=CALLER, reader=store, reserved_principals=frozenset({LOCAL_PRINCIPAL}))


def _prove(
    *, store: FakeSourceStore, grant: SetGrant, graph_text: str | None = GRAPH_TEXT, sequence: int = 0, deadline=None
):
    return _binding(store).prove_chunk(
        grant=grant,
        document_id=DOC,
        source_revision=REVISION,
        chunk_sequence_number=sequence,
        graph_text=graph_text,
        deadline=deadline or CallDeadline.start(),
    )


def _store(**sets: FakeDocument) -> FakeSourceStore:
    store = FakeSourceStore()
    for set_id, document in sets.items():
        store.add(set_id=set_id, document_id=DOC, document=document)
    return store


def _open_grant(set_id: str = "open") -> SetGrant:
    return make_grant(set_id=set_id, acl_state=ACL_UNPROTECTED, documents={DOC: REVISION})


def _protected_grant(set_id: str = "prot") -> SetGrant:
    return make_grant(set_id=set_id, acl_state=ACL_PROTECTED, documents={DOC: REVISION})


class TestProveChunk:
    def test_binding_satisfies_the_adapter_verifier_protocol(self) -> None:
        verifier: ChunkBindingVerifier = _binding(FakeSourceStore())  # checked by mypy

        assert verifier is not None

    def test_sole_eligible_attachment_proves_its_own_grant(self) -> None:
        store = _store(open=FakeDocument("h1"))

        proved = _prove(store=store, grant=_open_grant())

        assert proved == (SourceGrant(set_id="open", document_id=DOC, source_revision=REVISION), GRAPH_TEXT)

    @pytest.mark.parametrize("graph_text", [None, ""])
    def test_graph_chunk_without_text_is_denied_without_reading_attachments(self, graph_text: str | None) -> None:
        store = _store(open=FakeDocument("h1"))

        assert _prove(store=store, grant=_open_grant(), graph_text=graph_text) is None
        assert store.reads == []
        assert store.chunk_reads == []

    def test_rechunked_attachment_under_an_unchanged_hash_is_denied(self) -> None:
        store = _store(open=FakeDocument("h1", chunks=("other text",)))

        assert _prove(store=store, grant=_open_grant()) is None

    def test_unmoved_chunk_of_a_rechunked_attachment_is_still_proved(self) -> None:
        store = _store(open=FakeDocument("h1", chunks=("moved", GRAPH_TEXT)))

        assert _prove(store=store, grant=_open_grant(), sequence=1) is not None
        assert _prove(store=store, grant=_open_grant(), sequence=0) is None

    def test_sequence_missing_from_the_attachment_is_denied(self) -> None:
        store = _store(open=FakeDocument("h1", chunks=(GRAPH_TEXT,)))

        assert _prove(store=store, grant=_open_grant(), sequence=4) is None

    @pytest.mark.parametrize("attachment_text", ["chunk  zero", "Chunk zero", "chunk zero ", ""])
    def test_text_must_match_exactly_without_normalization(self, attachment_text: str) -> None:
        store = _store(open=FakeDocument("h1", chunks=(attachment_text,)))

        assert _prove(store=store, grant=_open_grant()) is None

    def test_attachment_hash_that_changed_is_denied_and_its_text_not_read(self) -> None:
        store = _store(open=FakeDocument("h2"))

        assert _prove(store=store, grant=_open_grant()) is None
        assert store.chunk_reads == []

    def test_missing_attachment_hash_is_denied(self) -> None:
        store = _store(open=FakeDocument(None))

        assert _prove(store=store, grant=_open_grant()) is None

    def test_grant_with_another_revision_for_the_document_is_denied_without_reads(self) -> None:
        store = _store(open=FakeDocument("h1"))
        grant = make_grant(set_id="open", acl_state=ACL_UNPROTECTED, documents={DOC: "content:other"})

        assert _prove(store=store, grant=grant) is None
        assert store.reads == []

    def test_grant_without_the_document_is_denied_without_reads(self) -> None:
        store = _store(open=FakeDocument("h1"))

        assert _prove(store=store, grant=make_grant(set_id="open", acl_state=ACL_UNPROTECTED)) is None
        assert store.reads == []

    def test_unknown_acl_state_is_denied_without_reads(self) -> None:
        store = _store(unk=FakeDocument("h1"))

        assert (
            _prove(store=store, grant=make_grant(set_id="unk", acl_state=ACL_UNKNOWN, documents={DOC: REVISION}))
            is None
        )
        assert store.reads == []

    def test_attachment_row_that_vanished_is_denied(self) -> None:
        store = _store(open=FakeDocument("h1"))
        del store.sets["open"][DOC]

        assert _prove(store=store, grant=_open_grant()) is None

    def test_unreadable_row_is_denied(self) -> None:
        store = _store(open=FakeDocument("h1"))
        store.unreadable_rows.add(("open", DOC))

        assert _prove(store=store, grant=_open_grant()) is None
        assert store.chunk_reads == []

    def test_deadline_that_expires_during_the_read_denies_a_matching_chunk(self) -> None:
        store = _store(open=FakeDocument("h1"))
        deadline = CallDeadline.start()
        store.on_read = lambda: expire_now(deadline=deadline)

        assert _prove(store=store, grant=_open_grant(), deadline=deadline) is None
        assert store.chunk_reads == [("open", DOC, 0)]

    def test_expired_deadline_is_denied_without_reads(self) -> None:
        store = _store(open=FakeDocument("h1"))

        assert _prove(store=store, grant=_open_grant(), deadline=CallDeadline.start(remaining_seconds=0)) is None
        assert store.reads == []


class TestProtectedSets:
    def test_listed_caller_is_proved(self) -> None:
        store = _store(prot=FakeDocument("h1", users=("other-user", CALLER)))

        assert _prove(store=store, grant=_protected_grant()) is not None

    @pytest.mark.parametrize("users", [None, (), ("other-user",)])
    def test_missing_empty_or_other_users_deny_and_the_text_is_never_read(self, users: tuple[str, ...] | None) -> None:
        store = _store(prot=FakeDocument("h1", users=users))

        assert _prove(store=store, grant=_protected_grant()) is None
        assert store.chunk_reads == []

    def test_reserved_local_principal_is_denied_even_when_listed(self) -> None:
        store = _store(prot=FakeDocument("h1", users=(LOCAL_PRINCIPAL,)))
        binding = AttachmentChunkBinding(
            caller=LOCAL_PRINCIPAL, reader=store, reserved_principals=frozenset({LOCAL_PRINCIPAL})
        )

        proved = binding.prove_chunk(
            grant=_protected_grant(),
            document_id=DOC,
            source_revision=REVISION,
            chunk_sequence_number=0,
            graph_text=GRAPH_TEXT,
            deadline=CallDeadline.start(),
        )

        assert proved is None
        assert store.chunk_reads == []

    def test_unprotected_set_needs_no_user_check(self) -> None:
        store = _store(open=FakeDocument("h1", users=("other-user",)))

        assert _prove(store=store, grant=_open_grant()) is not None

    def test_revoked_caller_with_unchanged_text_and_hash_is_denied_on_the_next_proof(self) -> None:
        store = _store(prot=FakeDocument("h1", users=(CALLER,)))
        binding = _binding(store)
        arguments = {
            "grant": _protected_grant(),
            "document_id": DOC,
            "source_revision": REVISION,
            "chunk_sequence_number": 0,
            "graph_text": GRAPH_TEXT,
            "deadline": CallDeadline.start(),
        }
        assert binding.prove_chunk(**arguments) is not None

        store.sets["prot"][DOC] = FakeDocument("h1", users=("other-user",))

        assert binding.prove_chunk(**arguments) is None


def _granting(
    *,
    store: FakeSourceStore,
    grants: tuple[SetGrant, ...],
    graph_text: str | None = GRAPH_TEXT,
    document_id: str = DOC,
) -> tuple[SourceGrant, ...]:
    return _binding(store).granting_sets(
        scope=make_scope(*grants),
        document_id=document_id,
        source_revision=REVISION,
        chunk_sequence_number=0,
        graph_text=graph_text,
        deadline=CallDeadline.start(),
    )


class TestGrantingSets:
    @pytest.mark.parametrize("order", [("a", "b"), ("b", "a")])
    def test_same_id_and_hash_in_two_sets_grants_only_the_set_with_equal_text_in_either_order(
        self, order: tuple[str, str]
    ) -> None:
        store = _store(a=FakeDocument("h1"), b=FakeDocument("h1", chunks=("different",)))

        granted = _granting(store=store, grants=tuple(_open_grant(set_id) for set_id in order))

        assert [grant.set_id for grant in granted] == ["a"]

    def test_two_sets_with_equal_text_are_both_granting_sets(self) -> None:
        store = _store(a=FakeDocument("h1"), b=FakeDocument("h1"))

        granted = _granting(store=store, grants=(_open_grant("a"), _open_grant("b")))

        assert [grant.set_id for grant in granted] == ["a", "b"]

    def test_open_attachment_beside_a_denied_one_proves_alone_and_the_denied_text_is_never_read(self) -> None:
        store = _store(open=FakeDocument("h1"), prot=FakeDocument("h1", users=("other-user",)))

        granted = _granting(store=store, grants=(_protected_grant("prot"), _open_grant("open")))

        assert [grant.set_id for grant in granted] == ["open"]
        assert store.chunk_read_sets() == {"open"}

    def test_mixed_sets_grant_open_and_authorized_protected_but_not_denied_or_unknown(self) -> None:
        store = _store(
            open=FakeDocument("h1"),
            ok=FakeDocument("h1", users=(CALLER,)),
            denied=FakeDocument("h1", users=("other-user",)),
            unk=FakeDocument("h1"),
        )
        grants = (
            _open_grant("open"),
            _protected_grant("ok"),
            _protected_grant("denied"),
            make_grant(set_id="unk", acl_state=ACL_UNKNOWN, documents={DOC: REVISION}),
        )

        granted = _granting(store=store, grants=grants)

        assert [grant.set_id for grant in granted] == ["open", "ok"]
        assert store.chunk_read_sets() == {"open", "ok"}
        assert "unk" not in {set_id for set_id, _ in store.reads}

    def test_foreign_document_outside_every_allowlist_is_never_read(self) -> None:
        store = _store(open=FakeDocument("h1"))
        store.add(set_id="open", document_id="foreign-doc", document=FakeDocument("h9"))

        granted = _granting(store=store, grants=(_open_grant("open"),), document_id="foreign-doc")

        assert granted == ()
        assert store.reads == []

    def test_member_document_absent_from_the_graph_has_no_chunk_text_and_supplies_nothing(self) -> None:
        store = _store(open=FakeDocument("h1"))

        assert _granting(store=store, grants=(_open_grant("open"),), graph_text=None) == ()
        assert store.reads == []

    def test_set_holding_a_different_revision_of_the_same_id_grants_nothing(self) -> None:
        store = _store(a=FakeDocument("h1"), b=FakeDocument("h2"))
        grants = (_open_grant("a"), make_grant(set_id="b", acl_state=ACL_UNPROTECTED, documents={DOC: "content:h2"}))

        granted = _granting(store=store, grants=grants)

        assert [grant.set_id for grant in granted] == ["a"]
        assert ("b", DOC) not in store.reads


# (set ID, ACL state, {document ID: attachment row}) for the shared-namespace combinations.
_COMBINATION_SETS = {
    "open": (ACL_UNPROTECTED, {"x": FakeDocument("hx")}),
    "prot": (
        ACL_PROTECTED,
        {
            "y-authorized": FakeDocument("hy", users=(CALLER,)),
            "z-denied": FakeDocument("hz", users=("other-user",)),
            "q-empty": FakeDocument("hq", users=()),
        },
    ),
    "unk": (ACL_UNKNOWN, {"w": FakeDocument("hw")}),
}


def _granting_set_ids(*, set_ids: tuple[str, ...], document_id: str) -> list[str]:
    store = FakeSourceStore()
    grants = []
    for set_id in set_ids:
        acl_state, documents = _COMBINATION_SETS[set_id]
        for doc_id, document in documents.items():
            store.add(set_id=set_id, document_id=doc_id, document=document)
        grants.append(
            make_grant(
                set_id=set_id,
                acl_state=acl_state,
                documents={doc: f"content:{d.doc_hash}" for doc, d in documents.items()},
            )
        )
    revision = next(
        f"content:{documents[document_id].doc_hash}"
        for _, documents in _COMBINATION_SETS.values()
        if document_id in documents
    )
    granted = _binding(store).granting_sets(
        scope=make_scope(*grants),
        document_id=document_id,
        source_revision=revision,
        chunk_sequence_number=0,
        graph_text="chunk zero",
        deadline=CallDeadline.start(),
    )
    return [grant.set_id for grant in granted]


@pytest.mark.parametrize(
    ("set_ids", "expected"),
    [
        # Open plus protected with an authorized, a denied and an empty-ACL source.
        (("open", "prot"), {"x": ["open"], "y-authorized": ["prot"], "z-denied": [], "q-empty": []}),
        (("open", "unk"), {"x": ["open"], "w": []}),
        (("prot", "unk"), {"y-authorized": ["prot"], "z-denied": [], "q-empty": [], "w": []}),
    ],
)
def test_shared_namespace_combinations_let_each_set_decide_only_its_own_documents(
    set_ids: tuple[str, ...], expected: dict[str, list[str]]
) -> None:
    for document_id, granting in expected.items():
        assert _granting_set_ids(set_ids=set_ids, document_id=document_id) == granting


def _graph_chunk(
    *, document_id: str = DOC, sequence: int = 0, revision: str = REVISION, text: str | None = GRAPH_TEXT
) -> GraphChunk:
    ref = ChunkRef(document_id=document_id, chunk_sequence_number=sequence)
    return GraphChunk(ref=ref, source_revision=revision, text=text)


class TestProveChunks:
    def test_each_chunk_is_judged_alone(self) -> None:
        store = _store(prot=FakeDocument("h1", users=(CALLER,), chunks=("chunk zero", "chunk one")))
        store.add(set_id="prot", document_id="hidden", document=FakeDocument("h1", users=("someone-else",)))
        store.add(set_id="prot", document_id="broken", document=FakeDocument("h1", users=(CALLER,)))
        store.unreadable_rows.add(("prot", "broken"))
        grant = make_grant(
            set_id="prot", acl_state=ACL_PROTECTED, documents=dict.fromkeys((DOC, "hidden", "broken"), REVISION)
        )
        good = _graph_chunk()
        chunks = [
            good,
            _graph_chunk(sequence=1, text="another text"),
            _graph_chunk(sequence=2),
            _graph_chunk(document_id="hidden"),
            _graph_chunk(document_id="broken"),
            _graph_chunk(document_id="not-granted"),
        ]

        proved = _binding(store).prove_chunks(grant=grant, chunks=chunks, deadline=CallDeadline.start())

        source = SourceGrant(set_id="prot", document_id=DOC, source_revision=REVISION)
        assert proved == {good.ref: (source, GRAPH_TEXT)}
        assert "hidden" not in {document_id for _, document_id, _ in store.chunk_reads}

    @pytest.mark.parametrize(
        "acl_state,chunk",
        [
            (ACL_UNKNOWN, _graph_chunk()),
            (ACL_UNPROTECTED, _graph_chunk(revision="content:old")),
            (ACL_UNPROTECTED, _graph_chunk(text=None)),
            (ACL_UNPROTECTED, _graph_chunk(text="")),
        ],
    )
    def test_nothing_is_read_for_chunks_the_grant_cannot_prove(self, acl_state: str, chunk: GraphChunk) -> None:
        store = _store(open=FakeDocument("h1"))
        grant = make_grant(set_id="open", acl_state=acl_state, documents={DOC: REVISION})

        assert _binding(store).prove_chunks(grant=grant, chunks=[chunk], deadline=CallDeadline.start()) == {}
        assert store.reads == []

    def test_a_deadline_during_the_read_proves_nothing(self) -> None:
        store = _store(open=FakeDocument("h1"))
        deadline = CallDeadline.start()
        store.on_read = lambda: expire_now(deadline=deadline)

        assert _binding(store).prove_chunks(grant=_open_grant(), chunks=[_graph_chunk()], deadline=deadline) == {}
