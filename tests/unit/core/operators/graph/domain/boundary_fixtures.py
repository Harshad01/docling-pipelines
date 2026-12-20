# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Shared pure-data boundary fixtures from design decision 9 for graph read contract tests."""

from __future__ import annotations

from dataclasses import dataclass

from docpipe.core.operators.graph.domain.identity import LocalKey
from docpipe.core.operators.graph.domain.projection import ACL_PROTECTED, ACL_UNPROTECTED, SetGrant
from docpipe.core.operators.graph.domain.read_contract import (
    ChunkRef,
    EntityId,
    EvidenceEntry,
    FactRole,
    GraphFact,
    GraphId,
    ReadScope,
    group_visible_cliques,
)

DEFAULT_NAMESPACE = "library-ns"
DEFAULT_NAME_KEY = "acme"
DEFAULT_GRAPH_ID = GraphId("graph-1")
COLLISION_ATTRIBUTES_JSON = (
    '{"literals":{"time":["2024"],"rejected_roles":["x"],"value_checks":["v"],'
    '"conflicting_proposals":["c"],"diagnostics":["d"]},'
    '"time":"2024-01-01","diagnostics":{"rejected_roles":[],"value_checks":[],"conflicting_proposals":[]}}'
)

MEMBER_A: LocalKey = ("doc-a", "e")
MEMBER_B: LocalKey = ("doc-b", "e")
MEMBER_C: LocalKey = ("doc-c", "e")


class FakeChunkBindingVerifier:
    """In-memory ``ChunkBindingVerifier`` mapping ``(set_id, document_id, revision, seq)`` to exact text."""

    def __init__(self, *, chunks: dict[tuple[str, str, str, int], str]) -> None:
        self._chunks = chunks
        self.calls: list[tuple[str, str, str, int, str | None]] = []

    def prove_chunk(
        self,
        *,
        grant: SetGrant,
        document_id: str,
        source_revision: str,
        chunk_sequence_number: int,
        graph_text: str | None,
    ) -> str | None:
        self.calls.append((grant.set_id, document_id, source_revision, chunk_sequence_number, graph_text))
        if not graph_text:
            return None
        expected = self._chunks.get((grant.set_id, document_id, source_revision, chunk_sequence_number))
        if expected is None or expected != graph_text:
            return None
        return expected


@dataclass(frozen=True)
class SupportPairFixture:
    """One stored identity-support row with its two recorded scoring chunks."""

    left: LocalKey
    left_revision: str
    left_chunk: int
    left_text: str
    right: LocalKey
    right_revision: str
    right_chunk: int
    right_text: str


def make_evidence(
    *,
    document_id: str = "doc-a",
    chunk_sequence_number: int = 0,
    quote: str = "Acme supplies Northwind.",
    pages: tuple[int, ...] | None = None,
    source_text: str | None = None,
) -> EvidenceEntry:
    """Build a valid ``EvidenceEntry`` with defaults suited for unit fixtures."""
    text = quote if source_text is None else source_text
    return EvidenceEntry(
        document_id=document_id,
        chunk_sequence_number=chunk_sequence_number,
        quote=quote,
        quote_start=0,
        quote_end=len(quote),
        source_refs=(),
        pages=pages,
        source_text=text,
        document_name=None,
        document_location=None,
    )


def make_fact(
    *,
    fact_id: str,
    graph_id: GraphId = DEFAULT_GRAPH_ID,
    document_id: str = "doc-a",
    chunk_sequence_number: int = 0,
    roles: tuple[FactRole, ...] = (FactRole(role="supplier", entity_id="entity-supplier"),),
    anchor_kind: str = "entity",
    anchor_id: str = "entity-supplier",
    attributes_json: str = COLLISION_ATTRIBUTES_JSON,
    evidence: tuple[EvidenceEntry, ...] | None = None,
) -> GraphFact:
    """Build an accepted ``GraphFact`` with defaults matching the public ``graph_evidence`` shape."""
    entries = (
        (make_evidence(document_id=document_id, chunk_sequence_number=chunk_sequence_number),)
        if evidence is None
        else evidence
    )
    resolved_anchor_kind = "document" if anchor_kind == "document" else "entity"
    return GraphFact(
        graph_id=graph_id,
        fact_id=fact_id,
        document_id=document_id,
        statement="Acme supplies Northwind.",
        predicate="supplies",
        roles=roles,
        attributes_json=attributes_json,
        anchor_kind=resolved_anchor_kind,
        anchor_id=anchor_id,
        sources=("open_llm",),
        evidence=entries,
    )


def first_chunk_51_facts_fixture() -> tuple[ChunkRef, tuple[GraphFact, ...]]:
    """Seed chunk with 51 eligible facts (ascending IDs ``fact-00`` .. ``fact-50``)."""
    ref = ChunkRef(document_id="doc-a", chunk_sequence_number=0)
    facts = tuple(
        make_fact(fact_id=f"fact-{index:02d}", document_id="doc-a", chunk_sequence_number=0) for index in range(51)
    )
    return ref, facts


def abc_non_clique_pairs() -> tuple[tuple[LocalKey, LocalKey], ...]:
    """Direct support for (A, B) and (B, C) only, with no (A, C) edge."""
    return ((MEMBER_A, MEMBER_B), (MEMBER_B, MEMBER_C))


def abc_clique_pairs() -> tuple[tuple[LocalKey, LocalKey], ...]:
    """Direct support for every pair among A, B, and C."""
    return ((MEMBER_A, MEMBER_B), (MEMBER_B, MEMBER_C), (MEMBER_A, MEMBER_C))


def support_pair_with_failing_chunk_fixture() -> tuple[ReadScope, FakeChunkBindingVerifier, list[SupportPairFixture]]:
    """Two pairs linking (doc-a, e) and (doc-b, e): pair 1 fails chunk_b proof, pair 2 passes both."""
    rev_a = "content:rev-a"
    rev_b = "content:rev-b"
    grant_open = SetGrant(set_id="set-open", acl_state=ACL_UNPROTECTED, documents={"doc-a": rev_a})
    grant_protected = SetGrant(set_id="set-prot", acl_state=ACL_PROTECTED, documents={"doc-b": rev_b})
    scope = ReadScope(
        library_id="lib-1",
        caller="alice",
        namespace=DEFAULT_NAMESPACE,
        grants=(grant_open, grant_protected),
    )
    verifier = FakeChunkBindingVerifier(
        chunks={
            ("set-open", "doc-a", rev_a, 0): "chunk a0",
            ("set-prot", "doc-b", rev_b, 0): "chunk b0 attachment",
            ("set-open", "doc-a", rev_a, 1): "chunk a1",
            ("set-prot", "doc-b", rev_b, 1): "chunk b1",
        }
    )
    pairs = [
        SupportPairFixture(
            left=MEMBER_A,
            left_revision=rev_a,
            left_chunk=0,
            left_text="chunk a0",
            right=MEMBER_B,
            right_revision=rev_b,
            right_chunk=0,
            right_text="chunk b0 graph drift",
        ),
        SupportPairFixture(
            left=MEMBER_A,
            left_revision=rev_a,
            left_chunk=1,
            left_text="chunk a1",
            right=MEMBER_B,
            right_revision=rev_b,
            right_chunk=1,
            right_text="chunk b1",
        ),
    ]
    return scope, verifier, pairs


def resolve_support_pair_groups(
    *,
    scope: ReadScope,
    verifier: FakeChunkBindingVerifier,
    members: tuple[LocalKey, ...],
    pairs: list[SupportPairFixture],
) -> tuple[list[tuple[EntityId, tuple[LocalKey, ...]]], bool]:
    """Prove both scoring chunks per pair and group only via fully proved pairs."""
    usable_pairs: list[tuple[LocalKey, LocalKey]] = []
    saw_unproven = False
    for pair in pairs:
        left_ok = any(
            verifier.prove_chunk(
                grant=grant,
                document_id=pair.left[0],
                source_revision=pair.left_revision,
                chunk_sequence_number=pair.left_chunk,
                graph_text=pair.left_text,
            )
            is not None
            for grant in scope.grants_by_document().get(pair.left[0], ())
            if grant.documents.get(pair.left[0]) == pair.left_revision
        )
        right_ok = any(
            verifier.prove_chunk(
                grant=grant,
                document_id=pair.right[0],
                source_revision=pair.right_revision,
                chunk_sequence_number=pair.right_chunk,
                graph_text=pair.right_text,
            )
            is not None
            for grant in scope.grants_by_document().get(pair.right[0], ())
            if grant.documents.get(pair.right[0]) == pair.right_revision
        )
        if left_ok and right_ok:
            usable_pairs.append((pair.left, pair.right))
        else:
            saw_unproven = True
    groups = group_visible_cliques(
        namespace=DEFAULT_NAMESPACE,
        name_key=DEFAULT_NAME_KEY,
        members=members,
        direct_pairs=usable_pairs,
    )
    return groups, saw_unproven


def fact_with_omitted_role_fixture() -> tuple[GraphFact, set[str]]:
    """Grounded fact whose required role entity was omitted after a support-budget stop."""
    omitted_entity = "entity-unverified"
    fact = make_fact(
        fact_id="fact-needs-role",
        roles=(
            FactRole(role="supplier", entity_id="entity-verified"),
            FactRole(role="buyer", entity_id=omitted_entity),
        ),
    )
    return fact, {omitted_entity}
