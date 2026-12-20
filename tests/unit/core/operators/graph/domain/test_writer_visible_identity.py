# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from docpipe.core.operators.graph.adapters.file.adapter import FileGraphStore
from docpipe.core.operators.graph.application.context_scoring import ContextScorer
from docpipe.core.operators.graph.application.publisher import DocumentPublisher
from docpipe.core.operators.graph.domain.identity import LocalKey
from docpipe.core.operators.graph.domain.models import DocumentRows, StageTimers
from docpipe.core.operators.graph.domain.projection import ACL_PROTECTED, ACL_UNKNOWN, project_evidence
from docpipe.core.operators.graph.domain.read_contract import (
    RECORD_BUDGET_LIMIT,
    CallDeadline,
    EntityId,
    ReasonCode,
    RecordBudget,
    projected_entity_id,
)
from docpipe.core.operators.graph.domain.visible_identity import (
    IdentityMention,
    IdentityProjection,
    IdentitySupport,
    SupportEndpoint,
    project_visible_identity,
    support_read_stop,
)
from tests.unit.core.operators.graph.domain.boundary_fixtures import (
    DEFAULT_NAME_KEY,
    DEFAULT_NAMESPACE,
    MEMBER_A,
    MEMBER_B,
    MEMBER_C,
    abc_clique_pairs,
    abc_non_clique_pairs,
)
from tests.unit.core.operators.graph.domain.identity_fixtures import (
    CALLER,
    CLIQUE_THRESHOLD,
    FAILED_SCORING_CHUNK,
    IDENTITY_KEYWORDS,
    IDENTITY_ORDERS,
    NON_CLIQUE_THRESHOLD,
    identity_documents,
    identity_grants,
)
from tests.unit.operators.storage.graph_store.graph_documents import KeywordEmbedder

MEMBERS = (MEMBER_A, MEMBER_B, MEMBER_C)


@pytest.fixture
def writer_store(tmp_path: Path) -> Iterator[FileGraphStore]:
    with closing(FileGraphStore(storage_path=str(tmp_path / "graph.duckdb"), namespace=DEFAULT_NAMESPACE)) as store:
        yield store


def _publisher(*, store: FileGraphStore, threshold: float) -> DocumentPublisher:
    return DocumentPublisher(
        store=store,
        scorer=ContextScorer(embedder=KeywordEmbedder(list(IDENTITY_KEYWORDS)), merge_above=threshold),
    )


def _endpoint(*, row: dict[str, Any], side: str) -> SupportEndpoint:
    return SupportEndpoint(
        member=(row[f"document_{side}"], row[f"local_{side}"]),
        revision=row[f"revision_{side}"],
        chunk_sequence_number=row[f"chunk_{side}"],
    )


def _supports(rows: dict[str, DocumentRows]) -> tuple[IdentitySupport, ...]:
    # The writer store lists incident support under both endpoints.
    return tuple(
        IdentitySupport(left=_endpoint(row=pair, side="a"), right=_endpoint(row=pair, side="b"))
        for document_id in sorted(rows)
        for pair in rows[document_id].support
        if pair["document_a"] == document_id and pair["document_b"] in rows
    )


def _project_rows(
    *,
    rows: dict[str, DocumentRows],
    supports: tuple[IdentitySupport, ...] | None = None,
    failed_chunk: tuple[str, int] | None = None,
    incomplete_members: dict[LocalKey, ReasonCode] | None = None,
    name_key: str = DEFAULT_NAME_KEY,
) -> IdentityProjection:
    graph_texts = {
        (document_id, chunk["sequence"]): chunk["text"] for document_id, doc in rows.items() for chunk in doc.chunks
    }
    attachment_texts = graph_texts.copy()
    if failed_chunk is not None:
        attachment_texts[failed_chunk] = "Different attachment chunk text"

    def chunk_is_proved(endpoint: SupportEndpoint) -> bool:
        key = (endpoint.member[0], endpoint.chunk_sequence_number)
        return bool(graph_texts.get(key)) and graph_texts[key] == attachment_texts.get(key)

    return project_visible_identity(
        namespace=DEFAULT_NAMESPACE,
        name_key=name_key,
        mentions=(
            IdentityMention(
                member=(document_id, mention["local_id"]),
                quote_start=mention["quote_start"],
                quote_end=mention["quote_end"],
            )
            for document_id, doc in rows.items()
            for entity in doc.local_entities
            if entity["name_key"] == name_key
            for mention in doc.mentions
            if mention["local_id"] == entity["local_id"]
        ),
        scoped_revisions={document_id: doc.document["source_revision"] for document_id, doc in rows.items()},
        supports=_supports(rows) if supports is None else supports,
        chunk_is_proved=chunk_is_proved,
        incomplete_members=incomplete_members or {},
    )


def _id(member: LocalKey) -> EntityId:
    return projected_entity_id(namespace=DEFAULT_NAMESPACE, name_key=DEFAULT_NAME_KEY, members=(member,))


@pytest.mark.parametrize("order", IDENTITY_ORDERS)
@pytest.mark.parametrize("threshold", [NON_CLIQUE_THRESHOLD, CLIQUE_THRESHOLD])
def test_writer_support_groups_match_in_every_order_and_replay(
    *, writer_store: FileGraphStore, order: tuple[str, ...], threshold: float
) -> None:
    publisher = _publisher(store=writer_store, threshold=threshold)
    documents = {doc.document_id: doc for doc in identity_documents()}
    expected_pairs = abc_clique_pairs() if threshold == CLIQUE_THRESHOLD else abc_non_clique_pairs()
    expected_ids = {member: _id(MEMBER_A if threshold == CLIQUE_THRESHOLD else member) for member in MEMBERS}

    for _ in range(2):
        for document_id in order:
            publisher.publish(document=documents[document_id], timers=StageTimers())
        rows = writer_store.read_documents()
        pairs = _supports(rows)
        assert {(pair.left.member, pair.right.member) for pair in pairs} == set(expected_pairs)
        assert {(pair.left.chunk_sequence_number, pair.right.chunk_sequence_number) for pair in pairs} >= {
            (11, 23),
            (59, 47),
        }
        result = _project_rows(rows=rows)
        assert result.entity_ids == expected_ids
        assert not result.incomplete


@pytest.mark.parametrize("order", IDENTITY_ORDERS)
@pytest.mark.parametrize("bridge_state", ["deleted", "denied", "unknown", "revoked"])
def test_hidden_writer_bridge_matches_build_without_it(
    *, writer_store: FileGraphStore, tmp_path: Path, order: tuple[str, ...], bridge_state: str
) -> None:
    documents = {doc.document_id: doc for doc in identity_documents()}
    bridge = documents[MEMBER_B[0]]
    if bridge_state == "denied":
        documents[bridge.document_id] = replace(bridge, allowed_users=("other",))
    publisher = _publisher(store=writer_store, threshold=NON_CLIQUE_THRESHOLD)
    with closing(
        FileGraphStore(storage_path=str(tmp_path / "endpoints.duckdb"), namespace=DEFAULT_NAMESPACE)
    ) as baseline:
        baseline_publisher = _publisher(store=baseline, threshold=NON_CLIQUE_THRESHOLD)
        for _ in range(2):
            for document_id in order:
                publisher.publish(document=documents[document_id], timers=StageTimers())
                if document_id != bridge.document_id:
                    baseline_publisher.publish(document=documents[document_id], timers=StageTimers())
            if bridge_state == "deleted":
                assert publisher.delete(document_id=bridge.document_id)
            if bridge_state == "revoked":
                publisher.publish(document=replace(bridge, allowed_users=("other",)), timers=StageTimers())

            bridge_acl = ACL_UNKNOWN if bridge_state == "unknown" else ACL_PROTECTED
            grants = identity_grants(documents=tuple(documents.values()), bridge_acl=bridge_acl)
            stored = writer_store.read_documents()
            visible = project_evidence(stored=stored, caller=CALLER, grants=list(grants)).documents
            result = _project_rows(rows={document_id: stored[document_id] for document_id in visible})
            baseline_result = _project_rows(rows=baseline.read_documents())
            assert result == baseline_result
            assert result.entity_ids == {MEMBER_A: _id(MEMBER_A), MEMBER_C: _id(MEMBER_C)}


@pytest.mark.parametrize("order", IDENTITY_ORDERS)
@pytest.mark.parametrize("threshold", [NON_CLIQUE_THRESHOLD, CLIQUE_THRESHOLD])
def test_failed_scoring_chunk_rejects_its_writer_pair_only(
    *, writer_store: FileGraphStore, order: tuple[str, ...], threshold: float
) -> None:
    publisher = _publisher(store=writer_store, threshold=threshold)
    documents = {doc.document_id: doc for doc in identity_documents()}
    for document_id in order:
        publisher.publish(document=documents[document_id], timers=StageTimers())

    result = _project_rows(rows=writer_store.read_documents(), failed_chunk=FAILED_SCORING_CHUNK)

    c_id = _id(MEMBER_B if threshold == NON_CLIQUE_THRESHOLD else MEMBER_C)
    assert result.entity_ids == {MEMBER_A: _id(MEMBER_A), MEMBER_B: _id(MEMBER_B), MEMBER_C: c_id}
    assert result.reasons == ("source_unavailable",)
    assert not result.omitted


def test_writer_fact_is_withheld_when_its_role_support_exceeds_budget(*, writer_store: FileGraphStore) -> None:
    publisher = _publisher(store=writer_store, threshold=NON_CLIQUE_THRESHOLD)
    for document in identity_documents():
        publisher.publish(document=document, timers=StageTimers())
    rows = writer_store.read_documents()
    supports = _supports(rows)
    deadline = CallDeadline.start()
    budget = RecordBudget(used=RECORD_BUDGET_LIMIT - len(supports))
    assert budget.charge(rows=len(supports))
    complete = _project_rows(rows=rows, supports=supports)
    assert not complete.incomplete

    a_rows = rows[MEMBER_A[0]]
    assert a_rows.groundings and a_rows.facts[0]["disposition"] == "accepted"
    required = tuple((MEMBER_A[0], role["local_id"]) for role in a_rows.roles)
    vendor = _project_rows(rows=rows, name_key="vendor a")
    complete = replace(complete, entity_ids={**complete.entity_ids, **vendor.entity_ids})
    assert complete.resolve_required_entity_ids(entities=required) == (_id(MEMBER_A), vendor.entity_ids[required[1]])

    budget = RecordBudget(used=RECORD_BUDGET_LIMIT - 1)
    assert support_read_stop(budget=budget, deadline=deadline) is None
    assert budget.charge()
    stop = support_read_stop(budget=budget, deadline=deadline)
    assert stop == "candidate_limit"
    partial = _project_rows(rows=rows, supports=supports[:1], incomplete_members={MEMBER_B: stop, MEMBER_C: stop})
    partial = replace(partial, entity_ids={**partial.entity_ids, **vendor.entity_ids})
    assert partial.resolve_required_entity_ids(entities=required) is None
    assert partial.omitted == set(MEMBERS)
    assert partial.incomplete
    assert partial.reasons == ("candidate_limit",)
