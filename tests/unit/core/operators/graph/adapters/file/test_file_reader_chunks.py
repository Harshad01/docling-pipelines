# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

from pathlib import Path

import duckdb
import pytest

from docpipe.core.operators.graph.adapters.file.graph_reader import FileGraphReader
from docpipe.core.operators.graph.domain.read_contract import ChunkRef, ReadEnvelope
from tests.unit.core.operators.graph.adapters.file.file_world import fresh_call, open_reader, publish_world
from tests.unit.core.operators.graph.adapters.read_fixtures import (
    ACL_PROTECTED,
    ACL_UNPROTECTED,
    ALL_MIXED_DOCUMENTS,
    GRAPH_ID,
    MIXED_VISIBLE,
    EntitySpec,
    FactSpec,
    SetSpec,
    World,
    entity_id_of,
    make_document,
    mixed_world,
    single_set_world,
)
from tests.unit.core.operators.graph.domain.boundary_fixtures import first_chunk_51_facts_fixture

SEQUENCES = (1, 3, 5, 8)


def _gapped_document(*, document_id: str = "doc-a", allowed_users: tuple[str, ...] = ("reader",)):
    """Chunks 1, 3, 5, 8, each with one entity of its own and one document-anchored fact."""
    return make_document(
        document_id=document_id,
        texts={sequence: f"{document_id} chunk {sequence} names Entity{sequence}." for sequence in SEQUENCES},
        entities=tuple(
            EntitySpec(local_id=f"e{sequence}", name=f"Entity{sequence} of {document_id}", chunks=(sequence,))
            for sequence in SEQUENCES
        ),
        facts=tuple(FactSpec(fact_id=f"{document_id}-fact-{sequence}", chunks=(sequence,)) for sequence in SEQUENCES),
        allowed_users=allowed_users,
    )


def _context(*, tmp_path: Path, world: World, refs: list[ChunkRef], neighbors: int = 0, verifier=None, budget=None):
    path = tmp_path / "graph.duckdb"
    if not path.exists():
        publish_world(world=world, path=path)
    deadline, call_budget = fresh_call(budget=budget)
    with open_reader(path=path) as reader:
        return reader.get_chunk_context(
            graph_id=GRAPH_ID,
            scope=world.scope(),
            chunks=tuple(refs),
            neighbors=neighbors,
            verifier=verifier or world.verifier(),
            deadline=deadline,
            budget=call_budget,
        )


def _ref(*, document_id: str, sequence: int) -> ChunkRef:
    return ChunkRef(document_id=document_id, chunk_sequence_number=sequence)


def _visited(result: ReadEnvelope) -> list[tuple[str, int, bool]]:
    return [(item.document_id, item.chunk_sequence_number, item.seed) for item in result.items]


def _supply_world() -> World:
    document = make_document(
        document_id="doc-a",
        texts={0: "Acme supplies Northwind.", 1: "Other text."},
        entities=(
            EntitySpec(local_id="acme", name="Acme", chunks=(0,)),
            EntitySpec(local_id="north", name="Northwind", chunks=(0,)),
        ),
        facts=(
            FactSpec(fact_id="f-b", chunks=(0,), roles=(("supplier", "acme"), ("buyer", "north"))),
            FactSpec(fact_id="f-a", chunks=(0,)),
        ),
    )
    return single_set_world(document)


def test_a_single_seed_returns_its_facts_with_evidence_and_projected_entity_ids(*, tmp_path: Path) -> None:
    result = _context(tmp_path=tmp_path, world=_supply_world(), refs=[_ref(document_id="doc-a", sequence=0)])

    [item] = result.items
    assert (item.document_id, item.chunk_sequence_number, item.seed, result.incomplete) == ("doc-a", 0, True, False)
    assert [fact.fact_id for fact in item.facts] == ["f-a", "f-b"]
    assert item.facts[1].evidence[0].source_text == "Acme supplies Northwind."
    assert list(item.entity_ids) == sorted(
        [
            entity_id_of(document_id="doc-a", local_id="acme", name="Acme"),
            entity_id_of(document_id="doc-a", local_id="north", name="Northwind"),
        ]
    )


def test_entity_ids_from_a_chunk_read_work_in_expansion(*, tmp_path: Path) -> None:
    world = _supply_world()
    [item] = _context(tmp_path=tmp_path, world=world, refs=[_ref(document_id="doc-a", sequence=0)]).items
    deadline, budget = fresh_call()

    with open_reader(path=tmp_path / "graph.duckdb") as reader:
        expanded = reader.expand_entity(
            graph_id=GRAPH_ID,
            scope=world.scope(),
            entity_id=item.entity_ids[0],
            verifier=world.verifier(),
            deadline=deadline,
            budget=budget,
        )

    assert [fact.fact_id for fact in expanded.items] == ["f-b"]


def test_neighbours_follow_the_stored_sequence_of_the_same_document_only(*, tmp_path: Path) -> None:
    world = single_set_world(_gapped_document(), _gapped_document(document_id="doc-b"))

    result = _context(tmp_path=tmp_path, world=world, refs=[_ref(document_id="doc-a", sequence=5)], neighbors=2)

    assert _visited(result) == [("doc-a", 1, False), ("doc-a", 3, False), ("doc-a", 5, True), ("doc-a", 8, False)]
    assert not result.incomplete


def test_neighbours_stop_at_a_document_edge(*, tmp_path: Path) -> None:
    world = single_set_world(_gapped_document(), _gapped_document(document_id="doc-b"))

    result = _context(tmp_path=tmp_path, world=world, refs=[_ref(document_id="doc-a", sequence=1)], neighbors=2)

    assert _visited(result) == [("doc-a", 1, True), ("doc-a", 3, False), ("doc-a", 5, False)]
    assert not result.incomplete


def test_overlapping_windows_and_repeated_seeds_list_each_fact_and_entity_once(*, tmp_path: Path) -> None:
    world = single_set_world(_gapped_document())

    result = _context(
        tmp_path=tmp_path,
        world=world,
        refs=[
            _ref(document_id="doc-a", sequence=3),
            _ref(document_id="doc-a", sequence=5),
            _ref(document_id="doc-a", sequence=3),
        ],
        neighbors=1,
    )

    # Chunk 5 was already visited as a neighbour of the first seed, so it is skipped as a seed.
    assert _visited(result) == [("doc-a", 1, False), ("doc-a", 3, True), ("doc-a", 5, False), ("doc-a", 8, False)]
    facts = [fact.fact_id for item in result.items for fact in item.facts]
    assert facts == sorted(set(facts))


def test_a_lexical_only_chunk_is_a_complete_empty_result(*, tmp_path: Path) -> None:
    document = make_document(document_id="doc-a", texts={0: "Plain text only."})

    result = _context(tmp_path=tmp_path, world=single_set_world(document), refs=[_ref(document_id="doc-a", sequence=0)])

    assert (result.items, result.incomplete, result.reasons) == ((), False, ())


def test_hidden_and_never_stored_refs_get_the_same_answer(*, tmp_path: Path) -> None:
    hidden = _gapped_document(document_id="doc-hidden", allowed_users=("someone-else",))
    visible = _gapped_document()
    with_hidden = World(
        sets=(
            SetSpec(set_id="set-open", acl_state=ACL_UNPROTECTED, documents=(visible,)),
            SetSpec(set_id="set-prot", acl_state=ACL_PROTECTED, documents=(hidden,)),
        )
    )
    refs = [
        _ref(document_id="doc-hidden", sequence=1),
        _ref(document_id="doc-never", sequence=1),
        _ref(document_id="doc-a", sequence=99),
    ]

    answers = [
        _context(tmp_path=tmp_path / name, world=with_hidden, refs=[ref], neighbors=2)
        for name, ref in zip(("hidden", "never", "gap"), refs, strict=True)
    ]

    assert all((answer.items, answer.reasons) == ((), ("unavailable",)) for answer in answers)


def test_a_mixed_batch_returns_visible_chunks_and_one_generic_unavailable(*, tmp_path: Path) -> None:
    world = single_set_world(_gapped_document())

    result = _context(
        tmp_path=tmp_path,
        world=world,
        refs=[
            _ref(document_id="doc-x", sequence=0),
            _ref(document_id="doc-a", sequence=3),
            _ref(document_id="doc-a", sequence=4),
        ],
        neighbors=0,
    )

    assert _visited(result) == [("doc-a", 3, True)]
    assert result.reasons == ("unavailable",)


def test_the_first_chunk_with_fifty_one_facts_lists_fifty_whole_facts(*, tmp_path: Path) -> None:
    ref, facts = first_chunk_51_facts_fixture()
    document = make_document(
        document_id=ref.document_id,
        texts={ref.chunk_sequence_number: "Chunk with many facts."},
        facts=tuple(FactSpec(fact_id=fact.fact_id, chunks=(ref.chunk_sequence_number,)) for fact in facts),
    )

    result = _context(tmp_path=tmp_path, world=single_set_world(document), refs=[ref])

    [item] = result.items
    assert [fact.fact_id for fact in item.facts] == [fact.fact_id for fact in facts[:50]]
    assert result.reasons == ("result_limit",)
    assert all(len(fact.evidence) == 1 for fact in item.facts)


def test_a_neighbour_that_fails_the_proof_is_skipped_and_reported(*, tmp_path: Path) -> None:
    world = single_set_world(_gapped_document())
    verifier = world.verifier(attachment_overrides={("set-open", "doc-a", 3): "moved text"})

    result = _context(
        tmp_path=tmp_path, world=world, refs=[_ref(document_id="doc-a", sequence=5)], neighbors=1, verifier=verifier
    )

    assert _visited(result) == [("doc-a", 5, True), ("doc-a", 8, False)]
    assert result.reasons == ("source_unavailable",)


def test_a_seed_that_fails_the_proof_supplies_nothing_and_walks_nowhere(*, tmp_path: Path) -> None:
    world = single_set_world(_gapped_document())
    verifier = world.verifier(attachment_overrides={("set-open", "doc-a", 5): "moved text"})

    result = _context(
        tmp_path=tmp_path, world=world, refs=[_ref(document_id="doc-a", sequence=5)], neighbors=2, verifier=verifier
    )

    assert (result.items, result.reasons) == ((), ("source_unavailable",))
    assert not any(read[2] in (1, 3, 8) for read in verifier.reads)


def test_a_revision_change_between_seed_and_neighbour_stops_the_walk(*, tmp_path: Path) -> None:
    world = single_set_world(_gapped_document())
    path = tmp_path / "graph.duckdb"
    publish_world(world=world, path=path)
    verifier = world.verifier()
    connection = duckdb.connect(str(path))
    verifier.on_first_proof.append(
        lambda: connection.cursor().execute("UPDATE kg_documents SET source_revision = 'content:replaced'")
    )
    deadline, budget = fresh_call()

    reader = FileGraphReader(connection=connection)
    result = reader.get_chunk_context(
        graph_id=GRAPH_ID,
        scope=world.scope(),
        chunks=(_ref(document_id="doc-a", sequence=5),),
        neighbors=2,
        verifier=verifier,
        deadline=deadline,
        budget=budget,
    )
    reader.close()

    assert result.items == ()
    assert result.reasons == ("source_unavailable",)


def test_a_chunk_ref_to_a_document_served_at_another_revision_is_source_unavailable(*, tmp_path: Path) -> None:
    stale = SetSpec(
        set_id="set-open",
        acl_state=ACL_UNPROTECTED,
        documents=(_gapped_document(),),
        revision_overrides={"doc-a": "content:older"},
    )

    result = _context(tmp_path=tmp_path, world=World(sets=(stale,)), refs=[_ref(document_id="doc-a", sequence=5)])

    assert (result.items, result.reasons) == ((), ("source_unavailable",))


def test_a_missing_sequence_of_a_served_document_stays_generic_unavailable(*, tmp_path: Path) -> None:
    result = _context(
        tmp_path=tmp_path, world=single_set_world(_gapped_document()), refs=[_ref(document_id="doc-a", sequence=4)]
    )

    assert (result.items, result.reasons) == ((), ("unavailable",))


@pytest.mark.parametrize("combination", MIXED_VISIBLE)
def test_chunk_refs_in_a_shared_namespace_resolve_only_visible_documents(*, tmp_path: Path, combination: str) -> None:
    world = mixed_world(combination=combination)

    result = _context(
        tmp_path=tmp_path, world=world, refs=[_ref(document_id=name, sequence=0) for name in ALL_MIXED_DOCUMENTS]
    )

    assert sorted(item.document_id for item in result.items) == sorted(MIXED_VISIBLE[combination])
    assert result.reasons == ("unavailable",)
