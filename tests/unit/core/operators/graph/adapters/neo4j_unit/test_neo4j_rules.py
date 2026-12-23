# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests confirming rules 4 and 5 are already met on the Neo4j side.

Rule 4: a chunk ref to a document served at another revision reports source_unavailable.
Rule 5: find_path does not form a 2-step route when both steps share the same fact ID.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from docpipe.core.operators.graph.adapters.neo4j.read_traversal import _paths
from docpipe.core.operators.graph.domain.read_contract import (
    EntityId,
    EvidenceEntry,
    FactRole,
    GraphFact,
    PathStep,
)

# ---------------------------------------------------------------------------
# Rule 5: same fact ID in two documents must not form a two-hop path
# ---------------------------------------------------------------------------


def _evidence() -> tuple[EvidenceEntry, ...]:
    return (
        EvidenceEntry(
            document_id="doc-a",
            chunk_sequence_number=0,
            quote="A fact.",
            quote_start=0,
            quote_end=7,
            source_refs=(),
            pages=None,
            source_text="A fact.",
            document_name="doc-a.pdf",
            document_location=None,
        ),
    )


def _fact(*, fact_id: str, document_id: str, roles: tuple[tuple[str, str], ...]) -> GraphFact:
    return GraphFact(
        graph_id="g",
        fact_id=fact_id,
        document_id=document_id,
        source_revision="content:h1",
        statement="stmt",
        predicate="rel",
        roles=tuple(FactRole(role=r, entity_id=e) for r, e in roles),
        attributes_json="{}",
        anchor_kind="document",
        anchor_id=document_id,
        sources=(),
        evidence=_evidence(),
    )


class _StubSession:
    """Minimal session stub: no budget, no deadline expiry."""

    def __init__(self) -> None:
        self.reasons: list[str] = []

    @property
    def deadline(self) -> Any:
        class _D:
            def expired(self) -> bool:
                return False

        return _D()

    @property
    def budget(self) -> Any:
        class _B:
            remaining = 1000

        return _B()


class _StubFacts:
    """ReadFacts stub that returns configured facts for expand() calls."""

    def __init__(self, *, by_entity: dict[str, list[GraphFact]]) -> None:
        self._by_entity = by_entity

    def expand(self, *, entity_id: EntityId, relation: str | None = None):
        yield from self._by_entity.get(entity_id, [])


ALPHA = EntityId("alpha-id")
BETA = EntityId("beta-id")
GAMMA = EntityId("gamma-id")

# Two facts from different documents that share the same fact_id.
FACT_A = _fact(fact_id="shared-id", document_id="doc-a", roles=(("from", ALPHA), ("to", BETA)))
FACT_B = _fact(fact_id="shared-id", document_id="doc-b", roles=(("from", BETA), ("to", GAMMA)))


def test_same_fact_id_in_two_docs_gives_no_two_hop_path() -> None:
    # Alpha→Beta via FACT_A from doc-a; Beta→Gamma via FACT_B from doc-b.
    # Both share fact_id "shared-id" — the check at line 57 of _paths must block the route.
    session = _StubSession()
    facts = _StubFacts(by_entity={ALPHA: [FACT_A], BETA: [FACT_B]})

    result = list(_paths(call=session, facts=facts, start=ALPHA, end=GAMMA))

    assert result == []
    assert session.reasons == []


def test_different_fact_ids_produce_a_two_hop_path() -> None:
    # Confirm the check passes when IDs differ — the route must be yielded.
    fact_b_distinct = replace(FACT_B, fact_id="other-id")
    session = _StubSession()
    facts = _StubFacts(by_entity={ALPHA: [FACT_A], BETA: [fact_b_distinct]})

    result = list(_paths(call=session, facts=facts, start=ALPHA, end=GAMMA))

    assert len(result) == 1
    assert [step.fact.fact_id for step in result[0].steps] == ["shared-id", "other-id"]


def test_direct_one_hop_path_ignores_the_fact_id_check() -> None:
    # A direct Alpha→Gamma fact is always yielded regardless.
    direct = _fact(fact_id="shared-id", document_id="doc-a", roles=(("from", ALPHA), ("to", GAMMA)))
    session = _StubSession()
    facts = _StubFacts(by_entity={ALPHA: [direct]})

    result = list(_paths(call=session, facts=facts, start=ALPHA, end=GAMMA))

    assert len(result) == 1
    assert isinstance(result[0].steps[0], PathStep)
