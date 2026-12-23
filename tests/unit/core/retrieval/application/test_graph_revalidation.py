# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Revalidation of delivered graph evidence against the library as it is now."""

from __future__ import annotations

from dataclasses import replace

import pytest

from docpipe.core.operators.graph.domain.read_contract import (
    CallDeadline,
    ChunkItem,
    ChunkRef,
    EntityAlias,
    EntityItem,
    FactRole,
    ReadEnvelope,
)
from docpipe.core.retrieval.application.graph_ledger import ChunkReference, EntityLookup
from docpipe.core.retrieval.application.graph_revalidation import GraphRevalidator
from tests.unit.core.operators.graph.domain.boundary_fixtures import COLLISION_ATTRIBUTES_JSON, make_evidence
from tests.unit.core.retrieval.application.graph_run_fakes import GraphWorld, ScopeAwareChunkReader


def _revalidator(world: GraphWorld) -> GraphRevalidator:
    return GraphRevalidator(
        handles=world.handles,
        resolver=world.target_resolver,
        verifier=world.verifier,
        assembly=world.assembly,
        library_id="library-1",
        caller="caller-1",
    )


def _revalidate(world: GraphWorld, *facts, lookups=(), chunks=(), deadline=None):
    return _revalidator(world).revalidate(
        facts={(fact.graph_id, fact.fact_id): fact for fact in facts},
        lookups=lookups,
        chunks=chunks,
        deadline=deadline or CallDeadline.start(),
    )


def _store_answer(world: GraphWorld, *facts) -> None:
    world.reader.responses["get_facts"] = ReadEnvelope(items=tuple(facts), incomplete=False)


class TestFacts:
    def test_an_unchanged_fact_survives_and_is_read_by_id_with_the_current_scope(self):
        world = GraphWorld()
        fact = world.fact(fact_id="fact-1")
        _store_answer(world, fact)

        result = _revalidate(world, fact)

        assert list(result.surviving) == [(world.handle, "fact-1")]
        assert not result.lost
        (read,) = world.reader.reads(method="get_facts")
        assert read["selector"].fact_ids == ("fact-1",)
        assert read["scope"].caller == "caller-1"

    def test_a_same_text_acl_revocation_removes_the_fact(self):
        world = GraphWorld()
        fact = world.fact(fact_id="fact-2", document_id="doc-prot")
        _store_answer(world, fact)
        assert _revalidate(world, fact).surviving

        world.store.sets["set-prot"]["doc-prot"].users = ("someone-else",)
        result = _revalidate(world, fact)

        assert result.surviving == {}
        assert result.lost == {(world.handle, "fact-2")}

    def test_a_removed_set_removes_its_facts_without_reading_the_store(self):
        world = GraphWorld()
        fact = world.fact(fact_id="fact-1")
        world.resolver.derivatives = []

        result = _revalidate(world, fact)

        assert result.lost == {(world.handle, "fact-1")}
        assert world.reader.reads(method="get_facts") == []

    def test_a_fact_the_store_no_longer_returns_is_lost(self):
        world = GraphWorld()
        _store_answer(world)

        result = _revalidate(world, world.fact(fact_id="fact-1"))

        assert result.lost == {(world.handle, "fact-1")}

    def test_a_changed_identity_link_removes_the_fact(self):
        world = GraphWorld()
        delivered = world.fact(fact_id="fact-1")
        moved = replace(delivered, roles=(FactRole(role="supplier", entity_id="another-entity"),))
        _store_answer(world, moved)

        result = _revalidate(world, delivered)

        assert result.lost == {(world.handle, "fact-1")}

    def test_a_shifted_evidence_list_removes_the_fact(self):
        world = GraphWorld()
        delivered = replace(
            world.fact(fact_id="fact-1"),
            evidence=(make_evidence(chunk_sequence_number=0), make_evidence(chunk_sequence_number=1)),
        )
        world.store.sets["set-open"]["doc-open"].chunks = (GraphWorld.CHUNK_TEXT, GraphWorld.CHUNK_TEXT)
        _store_answer(world, replace(delivered, evidence=delivered.evidence[1:]))

        result = _revalidate(world, delivered)

        assert result.lost == {(world.handle, "fact-1")}

    @pytest.mark.parametrize(
        "changed",
        [
            {"statement": "Acme no longer supplies Northwind."},
            {"predicate": "supplied"},
            {"attributes_json": COLLISION_ATTRIBUTES_JSON.replace("}", ', "fee": "900"}', 1)},
            {"sources": ("structure",)},
            {"source_revision": "content:h9"},
        ],
        ids=lambda changed: next(iter(changed)),
    )
    def test_a_fact_that_changed_around_the_same_quote_is_lost(self, changed):
        world = GraphWorld()
        delivered = world.fact(fact_id="fact-1")
        _store_answer(world, replace(delivered, **changed))

        result = _revalidate(world, delivered)

        assert result.lost == {(world.handle, "fact-1")}

    def test_new_text_around_the_same_quote_and_offsets_loses_the_fact(self):
        world = GraphWorld()
        delivered = world.fact(fact_id="fact-1")
        new_text = f"{GraphWorld.CHUNK_TEXT} The fee is 900."
        world.store.sets["set-open"]["doc-open"].chunks = (new_text,)
        (entry,) = delivered.evidence
        _store_answer(world, replace(delivered, evidence=(replace(entry, source_text=new_text),)))

        result = _revalidate(world, delivered)

        assert result.lost == {(world.handle, "fact-1")}

    def test_a_reader_failure_fails_closed(self):
        world = GraphWorld()
        world.reader.errors["get_facts"] = RuntimeError("driver detail")

        result = _revalidate(world, world.fact(fact_id="fact-1"))

        assert result.lost == {(world.handle, "fact-1")}

    def test_more_than_fifty_facts_are_read_in_batches_of_fifty(self):
        world = GraphWorld()
        facts = [world.fact(fact_id=f"fact-{index:03d}") for index in range(120)]
        _store_answer(world, *facts)

        result = _revalidate(world, *facts)

        assert [len(read["selector"].fact_ids) for read in world.reader.reads(method="get_facts")] == [50, 50, 20]
        assert len(result.surviving) == 120

    def test_facts_of_a_handle_this_run_never_issued_are_lost_without_a_read(self):
        world = GraphWorld()
        stranger = world.fact(fact_id="fact-1", handle="graph-not-issued")

        result = _revalidate(world, stranger)

        assert result.lost == {("graph-not-issued", "fact-1")}
        assert world.reader.reads(method="get_facts") == []


class TestEntityLookups:
    @staticmethod
    def _lookup(world: GraphWorld, *items: EntityItem) -> EntityLookup:
        return EntityLookup(graph_id=world.handle, name="acme", entity_type=None, items=items)

    def test_an_unchanged_lookup_survives(self):
        world = GraphWorld()
        entity = EntityItem(entity_id="entity-1", name="Acme", entity_type=None)
        world.reader.responses["find_entities"] = ReadEnvelope(items=(entity,), incomplete=False)

        result = _revalidate(world, lookups=(self._lookup(world, entity),))

        assert not result.lost_lookups

    def test_a_delivered_alias_that_is_gone_makes_the_lookup_lost(self):
        world = GraphWorld()
        alias = EntityAlias(
            short_name="Acme",
            full_name="Acme Corp",
            document_id="doc-prot",
            chunk_sequence_number=0,
            quote="Acme Corp",
            quote_start=None,
            quote_end=None,
            source_refs=(),
        )
        delivered = EntityItem(entity_id="entity-1", name="Acme", entity_type=None, matched_aliases=(alias,))
        world.reader.responses["find_entities"] = ReadEnvelope(
            items=(EntityItem(entity_id="entity-1", name="Acme", entity_type=None),), incomplete=False
        )

        result = _revalidate(world, lookups=(self._lookup(world, delivered),))

        assert result.lost_lookups

    def test_a_vanished_entity_makes_the_lookup_lost(self):
        world = GraphWorld()
        entity = EntityItem(entity_id="entity-1", name="Acme", entity_type=None)
        world.reader.responses["find_entities"] = ReadEnvelope(items=(), incomplete=False)

        assert _revalidate(world, lookups=(self._lookup(world, entity),)).lost_lookups


class TestChunks:
    REVISION = "content:h2"

    @classmethod
    def _world(cls) -> tuple[GraphWorld, ScopeAwareChunkReader, ChunkReference]:
        reader = ScopeAwareChunkReader()
        reader.store(
            item=ChunkItem(
                document_id="doc-prot", chunk_sequence_number=0, seed=True, facts=(), entity_ids=("entity-1",)
            ),
            revision=cls.REVISION,
        )
        world = GraphWorld(reader=reader)
        return world, reader, ChunkReference(graph_id=world.handle, document_id="doc-prot", chunk_sequence_number=0)

    def test_a_chunk_without_facts_that_still_holds_survives_and_is_read_alone_without_neighbours(self):
        world, reader, chunk = self._world()

        result = _revalidate(world, chunks=(chunk,))

        assert result.surviving_chunks == (chunk,)
        assert not result.has_losses
        (read,) = reader.reads(method="get_chunk_context")
        assert read["chunks"] == (ChunkRef(document_id="doc-prot", chunk_sequence_number=0),)
        assert read["neighbors"] == 0

    def test_a_revoked_caller_loses_the_chunk(self):
        world, _, chunk = self._world()
        world.store.sets["set-prot"]["doc-prot"].users = ("someone-else",)

        result = _revalidate(world, chunks=(chunk,))

        assert result.lost_chunks == (chunk,)
        assert result.surviving_chunks == ()
        assert result.has_losses

    def test_a_source_revision_that_changes_under_unchanged_text_loses_the_chunk(self):
        world, reader, chunk = self._world()
        world.store.sets["set-prot"]["doc-prot"].doc_hash = "h3"

        result = _revalidate(world, chunks=(chunk,))

        assert result.lost_chunks == (chunk,)
        (read,) = reader.reads(method="get_chunk_context")
        assert "content:h3" in [grant.documents.get("doc-prot") for grant in read["scope"].active_grants]

    def test_a_chunk_that_no_longer_shows_a_delivered_entity_is_lost(self):
        world, _, chunk = self._world()
        still_shown = replace(chunk, entity_ids=("entity-1",))
        gone = replace(chunk, entity_ids=("entity-1", "entity-2"))

        result = _revalidate(world, chunks=(still_shown, gone))

        assert (result.surviving_chunks, result.lost_chunks) == ((still_shown,), (gone,))

    def test_a_reader_failure_loses_the_chunk(self):
        world, reader, chunk = self._world()
        reader.errors["get_chunk_context"] = RuntimeError("driver detail")

        assert _revalidate(world, chunks=(chunk,)).lost_chunks == (chunk,)

    def test_a_removed_set_loses_the_chunk_without_a_read(self):
        world, reader, chunk = self._world()
        world.resolver.derivatives = []

        assert _revalidate(world, chunks=(chunk,)).lost_chunks == (chunk,)
        assert reader.reads(method="get_chunk_context") == []


class TestDeadline:
    def test_with_no_time_left_everything_delivered_is_lost_without_a_read(self):
        world = GraphWorld()
        fact = world.fact(fact_id="fact-1")
        chunk = ChunkReference(graph_id=world.handle, document_id="doc-open", chunk_sequence_number=0)
        entity = EntityItem(entity_id="entity-1", name="Acme", entity_type=None)
        lookup = EntityLookup(graph_id=world.handle, name="acme", entity_type=None, items=(entity,))

        result = _revalidate(
            world, fact, lookups=(lookup,), chunks=(chunk,), deadline=CallDeadline.start(remaining_seconds=0)
        )

        assert result.surviving == {}
        assert result.lost == {(world.handle, "fact-1")}
        assert (result.lost_lookups, result.lost_chunks, result.reasons) == (True, (chunk,), ("deadline",))
        assert world.reader.reads(method="get_facts") == []

    def test_with_nothing_delivered_no_time_left_is_not_a_loss(self):
        result = _revalidate(GraphWorld(), deadline=CallDeadline.start(remaining_seconds=0))

        assert not result.has_losses
        assert result.reasons == ()
