# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""One graph call: validation, revalidated scope, store read and citation-ready items."""

from __future__ import annotations

import json
import logging
from dataclasses import replace

import pytest

from docpipe.core.operators.graph.domain.read_contract import (
    CallDeadline,
    ChunkItem,
    EntityItem,
    FactRole,
    PathItem,
    PathStep,
    ReadEnvelope,
)
from tests.unit.core.operators.graph.domain.boundary_fixtures import make_evidence
from tests.unit.core.retrieval.application.graph_run_fakes import GraphWorld, derivative, graph_store

PUBLIC_FACT_KEYS = {
    "graph_id",
    "fact_id",
    "document_id",
    "statement",
    "predicate",
    "roles",
    "attributes_json",
    "anchor_kind",
    "anchor_id",
    "sources",
    "evidence",
}
PUBLIC_EVIDENCE_KEYS = {
    "document_id",
    "chunk_sequence_number",
    "quote",
    "quote_start",
    "quote_end",
    "source_refs",
    "pages",
    "source_text",
    "document_name",
    "document_location",
}


def _facts_answer(world: GraphWorld, *facts) -> None:
    world.reader.responses["get_facts"] = ReadEnvelope(items=tuple(facts), incomplete=False)


class TestFactsAreCitationReady:
    def test_a_fact_is_delivered_in_the_exact_public_shape_with_recovered_evidence(self):
        world = GraphWorld()
        _facts_answer(world, world.fact(fact_id="fact-1"))

        result = world.run(tool="get_facts", fact_ids=["fact-1"])

        (item,) = result.items
        assert set(item) == PUBLIC_FACT_KEYS
        assert set(item["evidence"][0]) == PUBLIC_EVIDENCE_KEYS
        assert item["graph_id"] == world.handle
        assert item["evidence"][0]["pages"] is None
        assert item["evidence"][0]["source_text"] == GraphWorld.CHUNK_TEXT
        assert result.reasons == ()

    def test_the_ledger_keeps_the_fact_and_one_complete_call_entry(self):
        world = GraphWorld()
        _facts_answer(world, world.fact(fact_id="fact-1"))

        world.run(tool="get_facts", fact_ids=["fact-1"])

        assert list(world.ledger.facts()) == [(world.handle, "fact-1")]
        (call,) = world.ledger.calls()
        assert (call.graph_id, call.tool, call.reasons) == (world.handle, "get_facts", ())

    def test_the_reader_gets_the_scope_of_the_caller_and_a_fresh_budget_for_every_call(self):
        world = GraphWorld()
        _facts_answer(world)

        world.run(tool="get_facts", fact_ids=["fact-1"])
        world.run(tool="get_facts", fact_ids=["fact-1"])

        first, second = world.reader.reads(method="get_facts")
        assert first["scope"].caller == "caller-1"
        assert first["budget"] is not second["budget"]
        assert first["budget"].used == 0

    def test_a_fact_whose_chunk_cannot_be_proved_is_left_out_and_reported(self):
        world = GraphWorld()
        world.store.sets["set-open"]["doc-open"].chunks = ("Another text.",)
        _facts_answer(world, world.fact(fact_id="fact-1"))

        result = world.run(tool="get_facts", fact_ids=["fact-1"])

        assert result.items == ()
        assert result.reasons == ("source_unavailable",)
        assert world.ledger.facts() == {}

    def test_reasons_of_the_store_read_are_kept(self):
        world = GraphWorld()
        world.reader.responses["get_facts"] = ReadEnvelope(
            items=(world.fact(fact_id="fact-1"),), incomplete=True, reasons=("result_limit",)
        )

        result = world.run(tool="get_facts", fact_ids=["fact-1"])

        assert result.reasons == ("result_limit",)
        assert len(result.items) == 1

    def test_facts_over_the_tool_result_cap_are_cut_whole_with_output_limit(self):
        world = GraphWorld()
        _facts_answer(world, *(world.fact(fact_id=f"fact-{index:03d}") for index in range(40)))

        result = world.run(tool="get_facts", document_id="doc-open")

        assert 0 < len(result.items) < 40
        assert "output_limit" in result.reasons
        assert len(json.dumps(list(result.items), separators=(",", ":"))) <= 8000
        assert all(item["evidence"] for item in result.items)


class TestOtherTools:
    def test_entities_are_listed_with_their_sources_and_remembered_for_revalidation(self):
        world = GraphWorld()
        entity = EntityItem(entity_id="entity-1", name="Acme", entity_type="organization")
        world.reader.responses["find_entities"] = ReadEnvelope(items=(entity,), incomplete=False)

        result = world.run(tool="find_entities", name="acme", entity_type="organization")

        assert result.items[0]["entity_id"] == "entity-1"
        assert result.items[0]["matched_aliases"] == []
        (lookup,) = world.ledger.lookups()
        assert (lookup.name, lookup.entity_type, lookup.items) == ("acme", "organization", (entity,))

    def test_a_path_is_delivered_with_the_recovered_facts_of_every_step(self):
        world = GraphWorld()
        first = world.fact(fact_id="fact-1")
        second = world.fact(fact_id="fact-2")
        path = PathItem(
            entity_ids=("a", "b", "c"),
            steps=(
                PathStep(from_entity_id="a", from_role="supplier", fact=first, to_role="buyer", to_entity_id="b"),
                PathStep(from_entity_id="b", from_role="buyer", fact=second, to_role="supplier", to_entity_id="c"),
            ),
        )
        world.reader.responses["find_path"] = ReadEnvelope(items=(path,), incomplete=False)

        result = world.run(tool="find_path", start_entity_id="a", end_entity_id="c")

        (item,) = result.items
        assert item["entity_ids"] == ["a", "b", "c"]
        assert [step["fact"]["fact_id"] for step in item["steps"]] == ["fact-1", "fact-2"]
        assert sorted(key[1] for key in world.ledger.facts()) == ["fact-1", "fact-2"]

    def test_a_path_through_a_fact_with_unprovable_source_is_dropped(self):
        world = GraphWorld()
        good = world.fact(fact_id="fact-1")
        bad = world.fact(fact_id="fact-2", document_id="doc-prot")
        path = PathItem(
            entity_ids=("a", "b", "c"),
            steps=(
                PathStep(from_entity_id="a", from_role="supplier", fact=good, to_role="buyer", to_entity_id="b"),
                PathStep(from_entity_id="b", from_role="buyer", fact=bad, to_role="supplier", to_entity_id="c"),
            ),
        )
        world.reader.responses["find_path"] = ReadEnvelope(items=(path,), incomplete=False)
        world.store.sets["set-prot"]["doc-prot"].chunks = ("Another text.",)

        result = world.run(tool="find_path", start_entity_id="a", end_entity_id="c")

        assert result.items == ()
        assert "source_unavailable" in result.reasons

    def test_a_chunk_item_keeps_its_recovered_facts_and_entity_ids(self):
        world = GraphWorld()
        chunk = ChunkItem(
            document_id="doc-open",
            chunk_sequence_number=0,
            seed=True,
            facts=(world.fact(fact_id="fact-1"),),
            entity_ids=("entity-1",),
        )
        world.reader.responses["get_chunk_context"] = ReadEnvelope(items=(chunk,), incomplete=False)

        result = world.run(tool="get_chunk_context", chunks=[{"document_id": "doc-open", "chunk_sequence_number": 0}])

        (item,) = result.items
        assert set(item) == {"document_id", "chunk_sequence_number", "seed", "facts", "entity_ids"}
        assert item["entity_ids"] == ["entity-1"]
        assert item["facts"][0]["fact_id"] == "fact-1"

    def test_a_chunk_left_with_neither_facts_nor_entities_is_dropped(self):
        world = GraphWorld()
        world.store.sets["set-open"]["doc-open"].chunks = ("Another text.",)
        chunk = ChunkItem(
            document_id="doc-open",
            chunk_sequence_number=0,
            seed=True,
            facts=(world.fact(fact_id="fact-1"),),
            entity_ids=(),
        )
        world.reader.responses["get_chunk_context"] = ReadEnvelope(items=(chunk,), incomplete=False)

        result = world.run(tool="get_chunk_context", chunks=[{"document_id": "doc-open", "chunk_sequence_number": 0}])

        assert result.items == ()
        assert result.reasons == ("source_unavailable",)


class TestRefusedCalls:
    def test_a_fabricated_handle_fails_without_a_read_or_a_trace(self):
        world = GraphWorld()

        result = world.executor.execute(
            tool="get_facts",
            raw_arguments={"graph_id": "graph-made-up", "document_id": "x"},
            deadline=CallDeadline.start(),
        )

        assert result.error == "unknown_graph"
        assert world.reader.calls == [("has_authorized_completed_document", world.reader.calls[0][1])]
        assert world.ledger.calls() == ()

    def test_a_handle_of_another_run_fails(self):
        first, second = GraphWorld(), GraphWorld()

        result = first.executor.execute(
            tool="get_facts",
            raw_arguments={"graph_id": second.handle, "document_id": "x"},
            deadline=CallDeadline.start(),
        )

        assert result.error == "unknown_graph"
        assert first.reader.reads(method="get_facts") == []

    @pytest.mark.parametrize(
        ("tool", "arguments"),
        [
            ("find_entities", {"name": "acme", "limit": "5"}),
            ("find_entities", {"name": "acme", "cypher": "MATCH (n) RETURN n"}),
            ("get_facts", {"fact_ids": ["a"], "document_id": "b"}),
            ("get_facts", {}),
            ("find_path", {"start_entity_id": "a", "end_entity_id": "a"}),
            ("get_chunk_context", {"chunks": []}),
        ],
        ids=["string_limit", "raw_cypher", "both_selectors", "no_selector", "equal_endpoints", "empty_chunks"],
    )
    def test_malformed_arguments_are_refused_before_any_scope_or_store_access(self, *, tool, arguments):
        world = GraphWorld()
        listed_before = world.resolver.listed

        result = world.run(tool=tool, **arguments)

        assert result.error == "invalid_arguments"
        assert result.items == ()
        assert world.resolver.listed == listed_before
        assert world.reader.reads(method=tool) == []
        assert world.ledger.calls() == ()

    def test_a_reader_failure_is_a_sanitized_unavailable_result(self, caplog):
        world = GraphWorld()
        world.reader.errors["get_facts"] = RuntimeError("bolt://private-host:7687 password=secret-value")

        with caplog.at_level(logging.DEBUG, logger="docpipe"):
            result = world.run(tool="get_facts", document_id="doc-open")

        assert result.reasons == ("unavailable",)
        assert result.items == ()
        assert "private-host" not in caplog.text
        assert "secret-value" not in caplog.text


class TestRevalidationBeforeEveryCall:
    def test_the_library_is_read_again_for_every_call(self):
        world = GraphWorld()
        _facts_answer(world)
        listed = world.resolver.listed

        world.run(tool="get_facts", document_id="doc-open")
        world.run(tool="get_facts", document_id="doc-open")

        assert world.resolver.listed == listed + 2

    def test_a_set_removed_from_the_library_is_refused_and_counts_as_unavailable(self):
        world = GraphWorld()
        _facts_answer(world, world.fact(fact_id="fact-1"))
        world.resolver.derivatives = []

        result = world.run(tool="get_facts", document_id="doc-open")

        assert result.reasons == ("unavailable",)
        assert result.items == ()
        assert world.reader.reads(method="get_facts") == []
        (call,) = world.ledger.calls()
        assert call.reasons == ("unavailable",)

    def test_a_revoked_protected_document_supplies_nothing_on_the_next_call(self):
        world = GraphWorld()
        _facts_answer(world, world.fact(fact_id="fact-2", document_id="doc-prot"))
        assert len(world.run(tool="get_facts", fact_ids=["fact-2"]).items) == 1

        world.store.sets["set-prot"]["doc-prot"].users = ("someone-else",)
        result = world.run(tool="get_facts", fact_ids=["fact-2"])

        assert result.items == ()
        assert result.reasons == ("source_unavailable",)

    def test_a_set_added_to_the_library_later_does_not_widen_the_handle(self):
        world = GraphWorld()
        world.store.add(set_id="set-new", document_id="doc-new", document=world.store.sets["set-open"]["doc-open"])
        world.resolver.derivatives.append(derivative("set-new", graph_store()))
        _facts_answer(world)

        world.run(tool="get_facts", document_id="doc-open")

        (read,) = world.reader.reads(method="get_facts")
        assert {grant.set_id for grant in read["scope"].grants} == {"set-open", "set-prot"}


def test_roles_and_evidence_order_of_a_fact_pass_through_unchanged():
    world = GraphWorld()
    fact = world.fact(fact_id="fact-1")
    fact = replace(
        fact,
        roles=(FactRole(role="buyer", entity_id="e-2"), FactRole(role="supplier", entity_id="e-1")),
        evidence=(make_evidence(document_id="doc-open"),),
    )
    _facts_answer(world, fact)

    (item,) = world.run(tool="get_facts", fact_ids=["fact-1"]).items

    assert [role["role"] for role in item["roles"]] == ["buyer", "supplier"]


class TestChunkLedger:
    def test_the_chunks_a_call_delivered_are_kept_even_when_they_carry_no_fact(self):
        world = GraphWorld()
        chunk = ChunkItem(
            document_id="doc-open", chunk_sequence_number=0, seed=True, facts=(), entity_ids=("entity-1",)
        )
        world.reader.responses["get_chunk_context"] = ReadEnvelope(items=(chunk,), incomplete=False)

        world.run(tool="get_chunk_context", chunks=[{"document_id": "doc-open", "chunk_sequence_number": 0}])

        (kept,) = world.ledger.chunks()
        assert (kept.graph_id, kept.document_id, kept.chunk_sequence_number) == (world.handle, "doc-open", 0)

    def test_a_chunk_dropped_from_the_result_is_not_kept(self):
        world = GraphWorld()
        world.store.sets["set-open"]["doc-open"].chunks = ("Another text.",)
        chunk = ChunkItem(
            document_id="doc-open",
            chunk_sequence_number=0,
            seed=True,
            facts=(world.fact(fact_id="fact-1"),),
            entity_ids=(),
        )
        world.reader.responses["get_chunk_context"] = ReadEnvelope(items=(chunk,), incomplete=False)

        world.run(tool="get_chunk_context", chunks=[{"document_id": "doc-open", "chunk_sequence_number": 0}])

        assert world.ledger.chunks() == ()


class TestTargetResolutionFailure:
    def test_a_resolution_that_raises_inside_the_call_is_an_unavailable_ledger_entry(self, caplog, monkeypatch):
        world = GraphWorld()
        _facts_answer(world)

        def broken(*, library_id):
            raise RuntimeError("bolt://private-host:7687 password=secret-value")

        monkeypatch.setattr(world.resolver, "list_for_library", broken)

        with caplog.at_level(logging.DEBUG, logger="docpipe"):
            result = world.run(tool="get_facts", document_id="doc-open")

        assert (result.error, result.reasons, result.items) == (None, ("unavailable",), ())
        (call,) = world.ledger.calls()
        assert (call.graph_id, call.tool, call.reasons) == (world.handle, "get_facts", ("unavailable",))
        assert "private-host" not in caplog.text
        assert "secret-value" not in caplog.text
