# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Mixed open, protected and unknown document sets in one graph, read through all five graph tools.

The graph is written by the real chunker, graph store and document set operators; the reader is the production
derivative resolver, source reader and target resolver. A name, fact, hop or chunk that only a document the caller
may not read could supply must not reach any tool result, whichever backend holds the graph.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from docpipe.core.retrieval.agent.graph_call_executor import GraphCallResult
from tests.integration.retrieval.acceptance_corpus import (
    ALL_SOURCES,
    COMBINATIONS,
    ENTITY_NAMES,
    SET_SOURCES,
    Combination,
    World,
    alias_names,
    fact_ids,
    path_facts,
    source_documents,
)
from tests.integration.retrieval.graph_world import Session

GENERIC = ("unavailable",)
NEVER_STORED = "no-such-document"
# Hops of the paths that exist between visible entities, by combination.
PATHS = {
    "open+protected": {
        ("Acme Corp", "Harbor Logistics"): {("open-fact", "ok-fact")},
        ("Harbor Logistics", "Dockside Ltd"): {("ok-fact", "ok-fact-2")},
        ("Acme Corp", "Dockside Ltd"): {("open-fact", "ok-fact-2")},
    },
    "protected+unknown": {("Harbor Logistics", "Dockside Ltd"): {("ok-fact", "ok-fact-2")}},
}
PATH_PAIRS = [
    ("Acme Corp", "Harbor Logistics"),
    ("Harbor Logistics", "Dockside Ltd"),
    ("Acme Corp", "Dockside Ltd"),
    ("Obsidian Bank", "Acme Corp"),
    ("Quartz Insurance", "Harbor Logistics"),
    ("Zephyr Counsel", "Dockside Ltd"),
    ("Basalt Auditors", "Acme Corp"),
]
ALL_DOCUMENTS = tuple(ALL_SOURCES)
# The graph serves chunks that carry facts; the second paragraph of open-1 only holds an alias.
CHUNKS_WITH_FACTS = {"open-1": (0,), "prot-ok": (0, 1)}


@pytest.fixture(scope="module")
def entity_ids(shared_world: World) -> dict[str, str]:
    """Ids of the entities a caller must not reach, learned while every set is open to everybody."""
    with shared_world.every_set_open():
        oracle = Session(
            read=shared_world.read,
            library_id=shared_world.library(*SET_SOURCES),
            graph_stores=shared_world.graph_stores,
        )
        try:
            return {name: oracle.call("find_entities", name=name).items[0]["entity_id"] for name in ENTITY_NAMES}
        finally:
            oracle.close()


@pytest.fixture(params=COMBINATIONS, ids=lambda combination: combination.name)
def combo(request: pytest.FixtureRequest) -> Combination:
    return request.param


@pytest.fixture
def session(shared_world: World, combo: Combination) -> Iterator[Session]:
    reader = Session(
        read=shared_world.read, library_id=shared_world.library(*combo.kinds), graph_stores=shared_world.graph_stores
    )
    assert reader.graph_ids, reader.initialization.reasons
    yield reader
    reader.close()


def outcome(result: GraphCallResult) -> tuple[list, tuple]:
    return list(result.items), tuple(result.reasons)


def northwind_id(session: Session) -> str:
    (item,) = session.call("find_entities", name="Northwind Ltd").items
    return item["entity_id"]


class TestFindEntities:
    def test_aliases_and_mentions_come_only_from_visible_documents(self, session, combo):
        result = session.call("find_entities", name="Northwind Ltd")

        assert (result.error, result.reasons) == (None, ())
        assert alias_names(result.items) == combo.aliases
        assert source_documents(result.items) == combo.documents

    def test_an_entity_only_hidden_documents_mention_is_not_found(self, session, combo):
        hidden = [name for name in ENTITY_NAMES if name not in combo.visible_names()]

        for name in hidden:
            assert not session.call("find_entities", name=name).items, name

    def test_a_visible_entity_is_found_with_visible_sources_only(self, session, combo):
        for name in sorted(combo.visible_names() - {"Northwind Ltd"}):
            result = session.call("find_entities", name=name)

            assert [item["name"] for item in result.items] == [name]
            assert source_documents(result.items) <= combo.documents


class TestExpandEntity:
    def test_the_facts_of_a_shared_entity_come_only_from_visible_documents(self, session, combo):
        result = session.call("expand_entity", entity_id=northwind_id(session))

        assert fact_ids(result.items) == combo.facts
        assert result.reasons == ()

    def test_every_visible_entity_expands_to_its_visible_facts(self, session, combo, entity_ids):
        for name in sorted(combo.visible_names() - {"Northwind Ltd"}):
            result = session.call("expand_entity", entity_id=entity_ids[name])

            assert fact_ids(result.items) == combo.facts_around(name=name), name

    def test_a_hidden_entity_id_gets_the_generic_unavailable_answer(self, session, combo, entity_ids):
        hidden = [name for name in ENTITY_NAMES if name not in combo.visible_names()]
        never_seen = session.call("expand_entity", entity_id="0" * 32)

        for name in hidden:
            result = session.call("expand_entity", entity_id=entity_ids[name])

            assert outcome(result) == ([], GENERIC), name
            assert outcome(result) == outcome(never_seen)


class TestFindPath:
    def test_paths_run_only_through_visible_facts(self, session, combo, entity_ids):
        expected = PATHS.get(combo.name, {})

        for start, end in PATH_PAIRS:
            result = session.call("find_path", start_entity_id=entity_ids[start], end_entity_id=entity_ids[end])

            assert path_facts(result.items) == expected.get((start, end), set()), (start, end)

    def test_a_path_from_a_hidden_entity_is_the_generic_unavailable_answer(self, session, combo, entity_ids):
        hidden = [name for name in ENTITY_NAMES if name not in combo.visible_names()]

        for name in hidden:
            partner = "Dockside Ltd" if name != "Dockside Ltd" else "Harbor Logistics"
            result = session.call("find_path", start_entity_id=entity_ids[name], end_entity_id=entity_ids[partner])

            assert outcome(result) == ([], GENERIC), name


class TestGetFacts:
    def test_requested_fact_ids_return_only_visible_facts(self, session, combo):
        every_fact = sorted(claim.fact_id for source in ALL_SOURCES.values() for claim in source.claims)

        result = session.call("get_facts", fact_ids=every_fact)

        assert fact_ids(result.items) == combo.facts
        assert result.reasons == GENERIC

    def test_a_document_returns_its_own_facts_or_the_generic_answer(self, session, combo):
        never_stored = session.call("get_facts", document_id=NEVER_STORED)

        for doc_id, source in ALL_SOURCES.items():
            result = session.call("get_facts", document_id=doc_id)

            if doc_id in combo.documents:
                assert fact_ids(result.items) == {claim.fact_id for claim in source.claims}, doc_id
                assert result.reasons == (), doc_id
            else:
                assert outcome(result) == outcome(never_stored), doc_id
        assert outcome(never_stored) == ([], GENERIC)


class TestGetChunkContext:
    def test_only_visible_chunks_and_their_neighbours_are_returned(self, session, combo):
        refs = [{"document_id": doc_id, "chunk_sequence_number": 0} for doc_id in ALL_DOCUMENTS]

        result = session.call("get_chunk_context", chunks=refs, neighbors=1)

        expected_chunks = {(doc_id, sequence) for doc_id in combo.documents for sequence in CHUNKS_WITH_FACTS[doc_id]}
        assert {(item["document_id"], item["chunk_sequence_number"]) for item in result.items} == expected_chunks
        assert fact_ids([fact for item in result.items for fact in item["facts"]]) == combo.facts

    def test_hidden_and_never_stored_chunks_are_indistinguishable(self, session, combo):
        hidden = sorted(set(ALL_DOCUMENTS) - combo.documents)
        never_stored = session.call(
            "get_chunk_context", chunks=[{"document_id": NEVER_STORED, "chunk_sequence_number": 0}]
        )

        for doc_id in hidden:
            result = session.call("get_chunk_context", chunks=[{"document_id": doc_id, "chunk_sequence_number": 0}])

            assert outcome(result) == outcome(never_stored), doc_id
        assert outcome(never_stored) == ([], GENERIC)


class TestFinalEvidence:
    def test_everything_the_run_was_shown_stays_citable_and_nothing_else_is(self, session, combo):
        every_fact = sorted(claim.fact_id for source in ALL_SOURCES.values() for claim in source.claims)
        session.call("find_entities", name="Northwind Ltd")
        session.call("expand_entity", entity_id=northwind_id(session))
        session.call("get_facts", fact_ids=every_fact)
        session.call(
            "get_chunk_context", chunks=[{"document_id": doc, "chunk_sequence_number": 0} for doc in ALL_DOCUMENTS]
        )

        checked, citations = session.final()

        assert {fact_id for _, fact_id in checked.surviving} == combo.facts
        assert (checked.lost, checked.lost_chunks, checked.lost_lookups) == (set(), (), False)
        assert citations.document_ids == combo.documents
        assert {doc for doc, _ in citations.chunks} == combo.documents
