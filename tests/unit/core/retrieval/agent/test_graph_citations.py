# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""What revalidated evidence makes citable, and that nothing else does."""

from __future__ import annotations

from docpipe.core.operators.graph.domain.read_contract import EntityAlias, EntityItem, EntitySourceRef
from docpipe.core.retrieval.agent.agent_loop import ToolRecord
from docpipe.core.retrieval.agent.graph_citations import GraphCitations, delivered_chunk_pairs
from docpipe.core.retrieval.application.graph_ledger import ChunkReference, EntityLookup
from docpipe.core.retrieval.application.graph_revalidation import Revalidated
from tests.unit.core.operators.graph.domain.boundary_fixtures import make_evidence, make_fact


def _chunk(document_id: str, sequence: int) -> ChunkReference:
    return ChunkReference(graph_id="graph-1", document_id=document_id, chunk_sequence_number=sequence)


def test_a_surviving_fact_makes_its_evidence_documents_and_chunks_citable():
    fact = make_fact(
        fact_id="f-1",
        document_id="doc-a",
        evidence=(make_evidence(document_id="doc-a", chunk_sequence_number=2), make_evidence(document_id="doc-b")),
    )
    checked = Revalidated(surviving={("graph-1", "f-1"): fact}, lost=set())

    cites = GraphCitations.from_revalidated(checked=checked)

    assert cites.document_ids == {"doc-a", "doc-b"}
    assert cites.chunks == {("doc-a", 2), ("doc-b", 0)}


def test_a_lost_fact_makes_nothing_citable():
    fact = make_fact(fact_id="f-1", document_id="doc-a")
    checked = Revalidated(surviving={}, lost={("graph-1", fact.fact_id)})

    cites = GraphCitations.from_revalidated(checked=checked)

    assert (cites.document_ids, cites.chunks) == (set(), set())


def test_a_chunk_that_was_proved_again_is_citable_and_a_lost_chunk_is_not():
    checked = Revalidated(
        surviving={}, lost=set(), surviving_chunks=(_chunk("doc-c", 5),), lost_chunks=(_chunk("doc-gone", 1),)
    )

    cites = GraphCitations.from_revalidated(checked=checked)

    assert cites.document_ids == {"doc-c"}
    assert cites.chunks == {("doc-c", 5)}


def test_a_lookup_that_still_holds_makes_its_alias_and_mention_sources_citable():
    alias = EntityAlias(
        short_name="Acme",
        full_name="Acme Corp",
        document_id="doc-e",
        chunk_sequence_number=1,
        quote="Acme Corp",
        quote_start=None,
        quote_end=None,
        source_refs=(),
    )
    mention = EntitySourceRef(
        document_id="doc-m", chunk_sequence_number=3, quote="Acme", quote_start=None, quote_end=None, source_refs=()
    )
    entity = EntityItem(entity_id="e-1", name="Acme", entity_type=None, matched_aliases=(alias,), sources=(mention,))
    lookup = EntityLookup(graph_id="graph-1", name="acme", entity_type=None, items=(entity,))

    cites = GraphCitations.from_revalidated(checked=Revalidated(surviving={}, lost=set(), held_lookups=(lookup,)))

    assert cites.document_ids == {"doc-e", "doc-m"}
    assert cites.chunks == {("doc-e", 1), ("doc-m", 3)}


def test_only_the_chunk_items_of_get_chunk_context_are_listed_as_delivered_chunks():
    chunk = {"document_id": "doc-c", "chunk_sequence_number": 5, "seed": True, "facts": [], "entity_ids": ["e"]}
    other = {"document_id": "doc-v", "chunk_sequence_number": 0, "text": "t", "score": 1.0}

    pairs = delivered_chunk_pairs(
        records=[ToolRecord(tool="get_chunk_context", items=(chunk,)), ToolRecord(tool="vector_search", items=(other,))]
    )

    assert pairs == {("doc-c", 5)}
