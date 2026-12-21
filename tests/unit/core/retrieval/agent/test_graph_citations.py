# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""What the graph results of a run make citable, and that nothing else does."""

from __future__ import annotations

from docpipe.core.retrieval.agent.agent_loop import ToolRecord
from docpipe.core.retrieval.agent.graph_citations import GraphCitations
from docpipe.core.retrieval.application.evidence_assembly import graph_fact_to_public_dict
from tests.unit.core.operators.graph.domain.boundary_fixtures import make_evidence, make_fact


def _record(tool: str, *items: dict) -> ToolRecord:
    return ToolRecord(tool=tool, items=tuple(items))


def _fact_item(**kwargs):
    kwargs.setdefault("fact_id", "f-x")
    return graph_fact_to_public_dict(fact=make_fact(**kwargs))


def test_a_fact_makes_its_evidence_documents_and_chunks_citable():
    fact = make_fact(
        fact_id="f-1",
        document_id="doc-a",
        evidence=(make_evidence(document_id="doc-a", chunk_sequence_number=2), make_evidence(document_id="doc-b")),
    )
    cites = GraphCitations.collect(records=[_record("get_facts", graph_fact_to_public_dict(fact=fact))])

    assert cites.document_ids == {"doc-a", "doc-b"}
    assert ("doc-a", 2) in cites.chunks
    assert ("doc-b", 0) in cites.chunks


def test_paths_and_chunk_items_are_walked_to_their_facts():
    path = {"entity_ids": ["a", "b"], "steps": [{"from_entity_id": "a", "fact": _fact_item(document_id="doc-p")}]}
    chunk = {"document_id": "doc-c", "chunk_sequence_number": 5, "seed": True, "facts": [], "entity_ids": ["e"]}

    cites = GraphCitations.collect(records=[_record("find_path", path), _record("get_chunk_context", chunk)])

    assert {"doc-p", "doc-c"} <= cites.document_ids
    assert ("doc-c", 5) in cites.chunks


def test_vector_and_describe_records_add_nothing():
    cites = GraphCitations.collect(
        records=[
            _record("vector_search", {"document_id": "doc-v", "text": "t", "score": 1.0, "document_set_id": "s"}),
            _record("describe_library", {"document_set_id": "set-1"}),
        ]
    )

    assert cites.document_ids == set()
    assert cites.chunks == set()


def test_an_entity_item_makes_its_alias_sources_citable():
    entity: dict = {
        "entity_id": "e-1",
        "name": "Acme",
        "entity_type": None,
        "sources": [],
        "matched_aliases": [
            {
                "short_name": "Acme",
                "full_name": "Acme Corp",
                "document_id": "doc-e",
                "chunk_sequence_number": 1,
                "quote": "Acme Corp",
                "quote_start": None,
                "quote_end": None,
                "source_refs": [],
            }
        ],
    }

    cites = GraphCitations.collect(records=[_record("find_entities", entity)])

    assert cites.document_ids == {"doc-e"}
    assert ("doc-e", 1) in cites.chunks


def test_a_text_field_that_looks_like_a_document_id_is_not_citable():
    item = {"entity_id": "e-1", "name": "doc-forged", "quote": "document_id: doc-forged"}

    assert GraphCitations.collect(records=[_record("find_entities", item)]).document_ids == set()
