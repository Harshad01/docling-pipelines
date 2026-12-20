# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Acceptance tests for exact vector hydration against an OpenSearch fixture.

The fixture index documents every mapped field and is served through a real ``OpenSearch`` client, so the
requests are asserted as they go over the wire. No live OpenSearch cluster is used.
"""

from __future__ import annotations

from typing import Any

import pytest
from opensearchpy import OpenSearch

from docpipe.core.assets.derivatives.domain.models.derivative import ColumnMapping, VectorStoreDerivative
from docpipe.core.operators.graph.domain.projection import ACL_PROTECTED, ACL_UNPROTECTED, SetGrant
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ReadEnvelope, SourceGrant
from docpipe.core.retrieval.adapters.opensearch.vector_chunk_reader import OpenSearchChunkReader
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
    VectorReadError,
)
from tests.unit.core.retrieval.adapters.opensearch.fake_cluster import FakeCluster, Index
from tests.unit.core.retrieval.application.fakes import (
    CALLER,
    LOCAL_PRINCIPAL,
    FakeDocument,
    FakeSourceStore,
    expire_now,
    make_grant,
)

INDEX = "chunks-index"
DOC = "doc-1"
REVISION = "content:h1"
FIELDS = ExactChunkFields(
    document_id="document_id",
    chunk_sequence_number="chunk_seq",
    revision="source_revision",
    set_scope="set_id",
    text="text",
)
MAPPING = {
    "document_id": "keyword",
    "chunk_seq": "long",
    "source_revision": "keyword",
    "set_id": "keyword",
    "text": "text",
    "allowed_users": "keyword",
}


def _row(
    *,
    document_id: str = DOC,
    sequence: int = 0,
    revision: str = REVISION,
    set_id: str = "open",
    text: str,
    allowed_users: str | list[str] | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "document_id": document_id,
        "chunk_seq": sequence,
        "source_revision": revision,
        "set_id": set_id,
        "text": text,
    }
    if allowed_users is not None:
        row["allowed_users"] = allowed_users
    return row


def _cluster(*rows: dict[str, Any], mapping: dict[str, str] | None = None) -> FakeCluster:
    cluster = FakeCluster()
    cluster.indices[INDEX] = Index(mapping=mapping or MAPPING, rows=list(rows))
    return cluster


def _request(
    *,
    document_id: str = DOC,
    sequence: int = 0,
    revision: str = REVISION,
    set_id: str = "open",
    acl: AclFilter | None = None,
) -> ExactChunkRequest:
    return ExactChunkRequest(
        index=INDEX,
        fields=FIELDS,
        document_id=document_id,
        chunk_sequence_number=sequence,
        source_revision=revision,
        set_id=set_id,
        acl=acl,
    )


def _read(*, cluster: FakeCluster, request: ExactChunkRequest, deadline: CallDeadline | None = None) -> str | None:
    reader = OpenSearchChunkReader(client=cluster.client())
    return reader.read_exact_chunk(request=request, deadline=deadline or CallDeadline.start())


class TestMappedFields:
    def test_the_read_is_one_filter_only_query_on_every_identity_field(self) -> None:
        cluster = _cluster(_row(text="zero"))

        _read(cluster=cluster, request=_request())

        (sent,) = cluster.requests
        assert (sent.method, sent.url) == ("POST", f"/{INDEX}/_search")
        assert sent.body["query"] == {
            "bool": {
                "filter": [
                    {"term": {"document_id": DOC}},
                    {"term": {"chunk_seq": 0}},
                    {"term": {"source_revision": REVISION}},
                    {"term": {"set_id": "open"}},
                ]
            }
        }
        assert sent.body["_source"] == ["document_id", "chunk_seq", "source_revision", "set_id", "text"]

    def test_the_read_carries_the_remaining_deadline_as_its_timeout(self) -> None:
        cluster = _cluster(_row(text="zero"))

        _read(cluster=cluster, request=_request())

        (sent,) = cluster.requests
        assert sent.timeout is not None
        assert 0 < sent.timeout <= 5
        assert sent.body["timeout"].endswith("ms")

    def test_the_chunk_is_found_by_identity_not_by_position_or_neighbours(self) -> None:
        cluster = _cluster(
            _row(sequence=1, text="one"),
            _row(sequence=0, text="zero"),
            _row(sequence=0, revision="content:h2", text="stale revision"),
            _row(sequence=0, set_id="other", text="other set"),
            _row(document_id="doc-2", sequence=0, text="other document"),
        )

        assert _read(cluster=cluster, request=_request(sequence=0)) == "zero"
        assert _read(cluster=cluster, request=_request(sequence=1)) == "one"

    @pytest.mark.parametrize(
        "request_kwargs",
        [
            {"document_id": "doc-3"},
            {"sequence": 2},
            {"revision": "content:h9"},
            {"set_id": "unknown-set"},
        ],
        ids=["document", "sequence", "revision", "set"],
    )
    def test_a_missing_identity_value_finds_nothing_and_never_falls_back_to_a_near_row(
        self, request_kwargs: dict[str, Any]
    ) -> None:
        cluster = _cluster(_row(text="zero"), _row(sequence=1, text="one"))

        assert _read(cluster=cluster, request=_request(**request_kwargs)) is None
        assert len(cluster.requests) == 1

    def test_a_field_missing_from_the_index_mapping_matches_nothing(self) -> None:
        mapping = {name: kind for name, kind in MAPPING.items() if name != "set_id"}
        cluster = _cluster(_row(text="zero"), mapping=mapping)

        assert _read(cluster=cluster, request=_request()) is None

    def test_a_row_without_text_gives_no_text(self) -> None:
        row = _row(text="zero")
        del row["text"]

        assert _read(cluster=_cluster(row), request=_request()) is None


class TestProtectedFiltering:
    ACL = AclFilter(field="allowed_users", user=CALLER)

    def test_the_acl_clause_is_inside_the_same_query(self) -> None:
        cluster = _cluster(_row(text="zero", allowed_users=[CALLER, "someone"]))

        text = _read(cluster=cluster, request=_request(acl=self.ACL))

        (sent,) = cluster.requests
        assert text == "zero"
        assert {"term": {"allowed_users": CALLER}} in sent.body["query"]["bool"]["filter"]

    @pytest.mark.parametrize(
        "allowed_users",
        [["someone-else"], [], None],
        ids=["other-user", "empty-list", "field-missing"],
    )
    def test_a_row_that_does_not_list_the_caller_is_never_returned(self, allowed_users: list[str] | None) -> None:
        cluster = _cluster(_row(text="zero", allowed_users=allowed_users))

        assert _read(cluster=cluster, request=_request(acl=self.ACL)) is None
        assert len(cluster.requests) == 1

    def test_an_unprotected_read_has_no_acl_clause(self) -> None:
        cluster = _cluster(_row(text="zero"))

        _read(cluster=cluster, request=_request(acl=None))

        filters = cluster.requests[0].body["query"]["bool"]["filter"]
        assert all("allowed_users" not in clause["term"] for clause in filters)

    def test_the_reader_declares_that_it_can_filter_by_acl(self) -> None:
        assert OpenSearchChunkReader.supports_acl_filter is True

    def test_the_acl_field_is_read_back_so_the_stored_value_can_be_checked(self) -> None:
        cluster = _cluster(_row(text="zero", allowed_users=[CALLER]))

        _read(cluster=cluster, request=_request(acl=self.ACL))

        assert cluster.requests[0].body["_source"][-1] == "allowed_users"

    @pytest.mark.parametrize(
        "stored",
        ["alice-admin", ["alice-admin"], ["alice-admin", "bob"], "alice bob"],
        ids=["text", "list-of-one", "list-of-two", "joined-words"],
    )
    def test_an_analyzed_acl_field_fails_instead_of_matching_a_near_user(self, stored: str | list[str]) -> None:
        cluster = _cluster(
            _row(text="zero", allowed_users=stored),
            mapping={**MAPPING, "allowed_users": "text"},
        )

        with pytest.raises(VectorReadError):
            _read(cluster=cluster, request=_request(acl=AclFilter(field="allowed_users", user="alice")))

    @pytest.mark.parametrize("stored", ["alice", ["alice"], ["bob", "alice"]], ids=["scalar", "list", "among-others"])
    def test_an_exact_acl_value_is_accepted(self, stored: str | list[str]) -> None:
        cluster = _cluster(_row(text="zero", allowed_users=stored))

        assert _read(cluster=cluster, request=_request(acl=AclFilter(field="allowed_users", user="alice"))) == "zero"


class TestFailClosed:
    def test_two_rows_for_one_identity_are_ambiguous(self) -> None:
        cluster = _cluster(_row(text="zero"), _row(text="zero again"))

        with pytest.raises(VectorReadError):
            _read(cluster=cluster, request=_request())

    @pytest.mark.parametrize(
        ("analyzed_field", "stored", "requested"),
        [
            ("document_id", {"document_id": "alpha-2"}, {"document_id": "alpha"}),
            ("source_revision", {"revision": "alpha-2"}, {"revision": "alpha"}),
            ("set_id", {"set_id": "alpha-2"}, {"set_id": "alpha"}),
        ],
        ids=["document", "revision", "set"],
    )
    def test_an_analyzed_identity_field_fails_instead_of_matching_a_near_row(
        self, analyzed_field: str, stored: dict[str, Any], requested: dict[str, Any]
    ) -> None:
        cluster = _cluster(_row(text="not alpha", **stored), mapping={**MAPPING, analyzed_field: "text"})

        with pytest.raises(VectorReadError):
            _read(cluster=cluster, request=_request(**requested))

    def test_an_unreachable_cluster_raises_without_driver_text(self) -> None:
        cluster = _cluster(_row(text="zero"))
        cluster.failure = "refused by host-with-password"

        with pytest.raises(VectorReadError) as raised:
            _read(cluster=cluster, request=_request())

        assert "password" not in str(raised.value)
        assert raised.value.__cause__ is None
        assert raised.value.__suppress_context__
        assert len(cluster.requests) == 1

    @pytest.mark.parametrize(
        "transport_options",
        [{"max_retries": 3}, {"retry_on_timeout": True}, {"retry_on_status": (502, 503, 504)}],
        ids=["max-retries", "retry-on-timeout", "retry-on-status"],
    )
    def test_a_client_that_retries_is_rejected_without_a_request(self, transport_options: dict[str, Any]) -> None:
        cluster = _cluster(_row(text="zero"))

        with pytest.raises(ValueError, match="retries"):
            OpenSearchChunkReader(client=cluster.client(**transport_options))

        assert cluster.requests == []

    def test_a_client_with_the_library_defaults_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="retries"):
            OpenSearchChunkReader(client=OpenSearch(hosts=[{"host": "fake-host", "port": 9200}]))

    def test_an_expired_deadline_sends_nothing(self) -> None:
        cluster = _cluster(_row(text="zero"))
        deadline = CallDeadline.start()
        expire_now(deadline=deadline)

        with pytest.raises(VectorReadError):
            _read(cluster=cluster, request=_request(), deadline=deadline)

        assert cluster.requests == []


class TestHydrationThroughOpenSearch:
    CHUNK = "chunk zero"
    IDENTITY = ChunkIdentityFields(chunk_sequence_number="chunk_seq", revision="source_revision", set_scope="set_id")

    def _hydrate(
        self,
        *,
        cluster: FakeCluster,
        grant: SetGrant,
        document: FakeDocument,
        sequence: int = 0,
        graph_text: str = CHUNK,
    ) -> ReadEnvelope[HydratedChunk]:
        source = FakeSourceStore()
        source.add(set_id=grant.set_id, document_id=DOC, document=document)
        binding = AttachmentChunkBinding(caller=CALLER, reader=source, reserved_principals=frozenset({LOCAL_PRINCIPAL}))
        hydration = VectorChunkHydration(
            caller=CALLER, binding=binding, readers={"opensearch": OpenSearchChunkReader(client=cluster.client())}
        )
        return hydration.hydrate(
            store=VectorStoreDerivative(
                provider="opensearch", path=INDEX, column_mapping=ColumnMapping(allowed_users="allowed_users")
            ),
            identity=self.IDENTITY,
            grant=grant,
            document_id=DOC,
            source_revision=REVISION,
            chunk_sequence_number=sequence,
            graph_text=graph_text,
            deadline=CallDeadline.start(),
        )

    def test_an_open_set_is_hydrated_from_its_own_exact_row(self) -> None:
        cluster = _cluster(_row(text=self.CHUNK), _row(set_id="other", text="other set text"))
        grant = make_grant(set_id="open", acl_state=ACL_UNPROTECTED, documents={DOC: REVISION})

        result = self._hydrate(cluster=cluster, grant=grant, document=FakeDocument("h1"))

        assert result.items == (
            HydratedChunk(grant=SourceGrant(set_id="open", document_id=DOC, source_revision=REVISION), text=self.CHUNK),
        )

    def test_a_protected_set_is_hydrated_only_through_the_acl_filtered_query(self) -> None:
        cluster = _cluster(
            _row(set_id="prot", text=self.CHUNK, allowed_users=[CALLER]),
        )
        grant = make_grant(set_id="prot", acl_state=ACL_PROTECTED, documents={DOC: REVISION})

        result = self._hydrate(cluster=cluster, grant=grant, document=FakeDocument("h1", users=(CALLER,)))

        assert [item.text for item in result.items] == [self.CHUNK]
        filters = cluster.requests[0].body["query"]["bool"]["filter"]
        assert {"term": {"allowed_users": CALLER}} in filters

    def test_a_protected_row_that_no_longer_lists_the_caller_is_not_hydrated(self) -> None:
        cluster = _cluster(_row(set_id="prot", text=self.CHUNK, allowed_users=["someone-else"]))
        grant = make_grant(set_id="prot", acl_state=ACL_PROTECTED, documents={DOC: REVISION})

        result = self._hydrate(cluster=cluster, grant=grant, document=FakeDocument("h1", users=(CALLER,)))

        assert result.items == ()
        assert result.reasons == ("source_unavailable",)

    def test_an_exactly_mapped_hit_without_an_attachment_chunk_is_not_hydrated_and_not_even_queried(self) -> None:
        cluster = _cluster(_row(sequence=1, text="chunk one"))
        grant = make_grant(set_id="open", acl_state=ACL_UNPROTECTED, documents={DOC: REVISION})

        result = self._hydrate(
            cluster=cluster,
            grant=grant,
            document=FakeDocument("h1", chunks=(self.CHUNK,)),
            sequence=1,
            graph_text="chunk one",
        )

        assert result.items == ()
        assert result.reasons == ("source_unavailable",)
        assert cluster.requests == []
