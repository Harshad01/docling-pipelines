# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Reusable input and expected-output boundary fixtures from design decision 9.

These cases are pure data consumed by the file and Neo4j adapter tests of later tasks.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from docpipe.core.operators.graph.domain.identity import LocalKey
from docpipe.core.operators.graph.domain.projection import ACL_PROTECTED, ACL_UNPROTECTED, SetGrant
from docpipe.core.operators.graph.domain.read_contract import (
    RECORD_BUDGET_LIMIT,
    ChunkRef,
    EvidenceEntry,
    FactRole,
    GraphFact,
    GraphId,
    ReadScope,
    ReasonCode,
)

# Adapter tests wire the chunk binding verifier and assert budget charging on failed proofs.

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


@dataclass(frozen=True, kw_only=True)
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


@dataclass(frozen=True, kw_only=True)
class SupportPairCase:
    """Frozen input data for two support pairs and their attachment chunk text."""

    scope: ReadScope
    attachment_texts: Mapping[tuple[str, int], str]
    pairs: tuple[SupportPairFixture, ...]


@dataclass(frozen=True, kw_only=True)
class ChargedProofFailureFixture:
    """Input and expected outcomes for a fetched row that fails chunk binding proof."""

    grant: SetGrant
    attachment_texts: Mapping[tuple[str, int], str]
    document_id: str
    source_revision: str
    chunk_sequence_number: int
    graph_text: str
    prior_rows_charged: int
    expected_reason_at_limit: ReasonCode
    expected_reason_over_limit: ReasonCode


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
    source_revision: str = "content:h1",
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
        source_revision=source_revision,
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


def support_pair_with_failing_chunk_fixture() -> SupportPairCase:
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
    attachment_texts = MappingProxyType(
        {
            ("doc-a", 0): "chunk a0",
            ("doc-b", 0): "chunk b0 attachment",
            ("doc-a", 1): "chunk a1",
            ("doc-b", 1): "chunk b1",
        }
    )
    pairs = (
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
    )
    return SupportPairCase(scope=scope, attachment_texts=attachment_texts, pairs=pairs)


def charged_row_failing_proof_fixture() -> ChargedProofFailureFixture:
    """One fetched row at the 1,000-unit boundary whose graph text fails attachment proof."""
    rev = "content:h1"
    grant = SetGrant(set_id="set-a", acl_state=ACL_UNPROTECTED, documents={"doc-a": rev})
    return ChargedProofFailureFixture(
        grant=grant,
        attachment_texts=MappingProxyType({("doc-a", 0): "attachment text"}),
        document_id="doc-a",
        source_revision=rev,
        chunk_sequence_number=0,
        graph_text="mismatched graph text",
        prior_rows_charged=RECORD_BUDGET_LIMIT - 1,
        expected_reason_at_limit="source_unavailable",
        expected_reason_over_limit="candidate_limit",
    )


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
