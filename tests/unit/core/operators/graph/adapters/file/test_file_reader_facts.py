# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

import json
from pathlib import Path

import pytest

from docpipe.core.operators.graph.domain.read_contract import ChunkRef, DocumentId, FactIds
from tests.unit.core.operators.graph.adapters.file.file_world import fresh_call, open_reader, publish_world
from tests.unit.core.operators.graph.adapters.read_fixtures import (
    ACL_PROTECTED,
    ACL_UNPROTECTED,
    ALL_MIXED_DOCUMENTS,
    DISPOSITION_FLAGGED,
    GRAPH_ID,
    MIXED_VISIBLE,
    EntitySpec,
    FactSpec,
    SetSpec,
    World,
    attributes_with_literal,
    entity_id_of,
    make_document,
    mixed_world,
    single_set_world,
)
from tests.unit.core.operators.graph.domain.boundary_fixtures import COLLISION_ATTRIBUTES_JSON

TEXTS = {
    0: "Acme supplies Northwind.",
    1: "Zeta guarantees the supply.",
    2: "Dated 2024.",
    3: "Acme, Northwind and Zeta are named here.",
}
ACME = entity_id_of(document_id="doc-a", local_id="acme", name="Acme")
NORTHWIND = entity_id_of(document_id="doc-a", local_id="north", name="Northwind")
ZETA = entity_id_of(document_id="doc-a", local_id="zeta", name="Zeta")


def _document(*, facts: tuple[FactSpec, ...], document_id: str = "doc-a", **kwargs):
    return make_document(
        document_id=document_id,
        texts=TEXTS,
        entities=(
            EntitySpec(local_id="acme", name="Acme", chunks=(3,)),
            EntitySpec(local_id="north", name="Northwind", chunks=(3,)),
            EntitySpec(local_id="zeta", name="Zeta", chunks=(3,)),
        ),
        facts=facts,
        **kwargs,
    )


SUPPLY = FactSpec(
    fact_id="fact-supply",
    chunks=(0, 1),
    roles=(("supplier", "acme"), ("buyer", "north"), ("guarantor", "zeta")),
    anchor_local_id="acme",
    attributes_json=COLLISION_ATTRIBUTES_JSON,
)


def _read(*, tmp_path: Path, world: World, call: str, verifier=None, **arguments):
    path = tmp_path / "graph.duckdb"
    if not path.exists():
        publish_world(world=world, path=path)
    deadline, budget = fresh_call(budget=arguments.pop("budget", None))
    with open_reader(path=path) as reader:
        return getattr(reader, call)(
            graph_id=GRAPH_ID,
            scope=world.scope(),
            verifier=verifier or world.verifier(),
            deadline=deadline,
            budget=budget,
            **arguments,
        )


def _expand(*, tmp_path: Path, world: World, entity_id: str, **arguments):
    return _read(tmp_path=tmp_path, world=world, call="expand_entity", entity_id=entity_id, **arguments)


def test_expansion_returns_one_n_ary_fact_with_roles_anchor_and_all_evidence(*, tmp_path: Path) -> None:
    result = _expand(tmp_path=tmp_path, world=single_set_world(_document(facts=(SUPPLY,))), entity_id=NORTHWIND)

    [fact] = result.items
    assert not result.incomplete
    assert (fact.graph_id, fact.fact_id, fact.document_id) == (GRAPH_ID, "fact-supply", "doc-a")
    assert [(role.role, role.entity_id) for role in fact.roles] == [
        ("supplier", ACME),
        ("buyer", NORTHWIND),
        ("guarantor", ZETA),
    ]
    assert (fact.anchor_kind, fact.anchor_id, fact.sources) == ("entity", ACME, ("open_llm",))
    assert [(entry.chunk_sequence_number, entry.source_text) for entry in fact.evidence] == [
        (0, TEXTS[0]),
        (1, TEXTS[1]),
    ]
    first = fact.evidence[0]
    assert (first.quote, first.quote_start, first.quote_end, first.pages) == (TEXTS[0], 0, len(TEXTS[0]), None)
    assert (first.document_name, first.document_location) == ("doc-a.pdf", None)


def test_expansion_keeps_the_attribute_envelope_unchanged(*, tmp_path: Path) -> None:
    result = _expand(tmp_path=tmp_path, world=single_set_world(_document(facts=(SUPPLY,))), entity_id=ACME)

    assert result.items[0].attributes_json == COLLISION_ATTRIBUTES_JSON


def test_expansion_filters_by_stored_predicate_only(*, tmp_path: Path) -> None:
    other = FactSpec(fact_id="fact-owns", chunks=(0,), roles=(("owner", "acme"),), predicate="owns")
    world = single_set_world(_document(facts=(SUPPLY, other)))

    owns = _expand(tmp_path=tmp_path, world=world, entity_id=ACME, relation="owns")
    synonym = _expand(tmp_path=tmp_path, world=world, entity_id=ACME, relation="possesses")

    assert [fact.fact_id for fact in owns.items] == ["fact-owns"]
    assert (synonym.items, synonym.incomplete) == ((), False)


def test_expansion_excludes_flagged_facts(*, tmp_path: Path) -> None:
    flagged = FactSpec(fact_id="fact-flagged", chunks=(0,), roles=(("a", "acme"),), disposition=DISPOSITION_FLAGGED)
    world = single_set_world(_document(facts=(SUPPLY, flagged)))

    result = _expand(tmp_path=tmp_path, world=world, entity_id=ACME)

    assert [fact.fact_id for fact in result.items] == ["fact-supply"]


@pytest.mark.parametrize("entity_id", ["unknown", "0" * 32])
def test_expansion_of_an_unknown_entity_is_generic_unavailable(*, tmp_path: Path, entity_id: str) -> None:
    result = _expand(tmp_path=tmp_path, world=single_set_world(_document(facts=(SUPPLY,))), entity_id=entity_id)

    assert (result.items, result.reasons) == ((), ("unavailable",))


def test_native_pages_come_from_chunk_structure_in_order_without_duplicates(*, tmp_path: Path) -> None:
    structure = {"pages": [{"page_no": 3}, {"page_no": 2}, {"page_no": 3}]}
    world = single_set_world(_document(facts=(SUPPLY,), structures={0: structure}))

    [fact] = _expand(tmp_path=tmp_path, world=world, entity_id=ACME).items

    assert [entry.pages for entry in fact.evidence] == [(3, 2), None]


def test_pages_are_not_taken_from_element_provenance(*, tmp_path: Path) -> None:
    structure = {"pages": [], "elements": [{"ref": "#/texts/0", "provenance": [{"page_no": 4}]}]}
    world = single_set_world(_document(facts=(SUPPLY,), structures={0: structure}))

    [fact] = _expand(tmp_path=tmp_path, world=world, entity_id=ACME).items

    assert [entry.pages for entry in fact.evidence] == [None, None]


def test_evidence_keeps_the_extraction_order_of_the_fact(*, tmp_path: Path) -> None:
    reversed_fact = FactSpec(fact_id="fact-reversed", chunks=(1, 0), roles=(("supplier", "acme"),))
    world = single_set_world(_document(facts=(reversed_fact,)))

    [fact] = _expand(tmp_path=tmp_path, world=world, entity_id=ACME).items

    assert [entry.chunk_sequence_number for entry in fact.evidence] == [1, 0]


def test_a_fact_whose_chunk_text_moved_is_withheld_and_reports_source_unavailable(*, tmp_path: Path) -> None:
    world = single_set_world(_document(facts=(SUPPLY,)))
    verifier = world.verifier(attachment_overrides={("set-open", "doc-a", 0): "Rechunked attachment text."})

    result = _expand(tmp_path=tmp_path, world=world, entity_id=ACME, verifier=verifier)

    assert (result.items, result.reasons) == ((), ("source_unavailable",))


def test_a_fact_keeps_its_leading_evidence_when_only_trailing_entries_fail(*, tmp_path: Path) -> None:
    world = single_set_world(_document(facts=(SUPPLY,)))
    verifier = world.verifier(attachment_overrides={("set-open", "doc-a", 1): "Rechunked attachment text."})

    result = _expand(tmp_path=tmp_path, world=world, entity_id=ACME, verifier=verifier)

    assert [entry.chunk_sequence_number for entry in result.items[0].evidence] == [0]
    assert result.reasons == ("source_unavailable",)


def test_a_fact_is_withheld_when_a_failed_entry_would_shift_later_indices(*, tmp_path: Path) -> None:
    world = single_set_world(_document(facts=(SUPPLY,)))
    verifier = world.verifier(attachment_overrides={("set-open", "doc-a", 0): "Rechunked attachment text."})

    result = _expand(tmp_path=tmp_path, world=world, entity_id=ACME, verifier=verifier)

    assert (result.items, result.reasons) == ((), ("source_unavailable",))


def test_open_attachment_beside_a_denied_one_proves_alone_and_denied_text_is_never_read(*, tmp_path: Path) -> None:
    document = _document(facts=(SUPPLY,), allowed_users=("someone-else",))
    open_set = SetSpec(set_id="set-open", acl_state=ACL_UNPROTECTED, documents=(document,))
    protected = SetSpec(set_id="set-prot", acl_state=ACL_PROTECTED, documents=(document,))
    world = World(sets=(open_set, protected))
    verifier = world.verifier()

    result = _expand(tmp_path=tmp_path, world=world, entity_id=ACME, verifier=verifier)

    assert [fact.fact_id for fact in result.items] == ["fact-supply"]
    assert {set_id for set_id, _, _ in verifier.reads} == {"set-open"}


def test_two_sets_with_the_same_hash_prove_by_the_one_whose_text_equals_the_graph(*, tmp_path: Path) -> None:
    document = _document(facts=(SUPPLY,))
    first = SetSpec(set_id="set-a", acl_state=ACL_UNPROTECTED, documents=(document,))
    second = SetSpec(set_id="set-b", acl_state=ACL_UNPROTECTED, documents=(document,))
    world = World(sets=(first, second))
    verifier = world.verifier(attachment_overrides={("set-a", "doc-a", 0): "Different text."})

    result = _expand(tmp_path=tmp_path, world=world, entity_id=ACME, verifier=verifier)

    assert [fact.fact_id for fact in result.items] == ["fact-supply"]
    assert not result.incomplete


def _facts(*, tmp_path: Path, world: World, selector, **kwargs):
    return _read(tmp_path=tmp_path, world=world, call="get_facts", selector=selector, **kwargs)


def test_get_facts_by_id_returns_visible_facts_and_one_generic_unavailable_for_the_rest(*, tmp_path: Path) -> None:
    world = single_set_world(_document(facts=(SUPPLY,)))

    result = _facts(tmp_path=tmp_path, world=world, selector=FactIds(("fact-supply", "missing", "denied")))

    assert [fact.fact_id for fact in result.items] == ["fact-supply"]
    assert result.reasons == ("unavailable",)


def test_get_facts_by_document_discovers_a_document_anchored_fact_without_roles(*, tmp_path: Path) -> None:
    literal_only = FactSpec(
        fact_id="fact-date", chunks=(2,), attributes_json=attributes_with_literal(key="date", values=["2024"])
    )
    world = single_set_world(_document(facts=(SUPPLY, literal_only)))

    result = _facts(tmp_path=tmp_path, world=world, selector=DocumentId("doc-a"))

    assert [fact.fact_id for fact in result.items] == ["fact-date", "fact-supply"]
    date = result.items[0]
    assert (date.anchor_kind, date.anchor_id, date.roles) == ("document", "doc-a", ())
    assert json.loads(date.attributes_json)["literals"] == {"date": ["2024"]}


def test_hidden_and_missing_documents_share_one_generic_result(*, tmp_path: Path) -> None:
    hidden = _document(facts=(SUPPLY,), document_id="doc-hidden", allowed_users=("someone-else",))
    world = World(sets=(SetSpec(set_id="set-prot", acl_state=ACL_PROTECTED, documents=(hidden,)),))

    hidden_result = _facts(tmp_path=tmp_path, world=world, selector=DocumentId("doc-hidden"))
    missing_result = _facts(tmp_path=tmp_path, world=world, selector=DocumentId("doc-nowhere"))

    assert (hidden_result.items, hidden_result.reasons) == ((), ("unavailable",))
    assert missing_result == hidden_result


def test_get_facts_by_document_caps_at_fifty_whole_facts(*, tmp_path: Path) -> None:
    facts = tuple(FactSpec(fact_id=f"fact-{index:02d}", chunks=(0,)) for index in range(51))

    result = _facts(tmp_path=tmp_path, world=single_set_world(_document(facts=facts)), selector=DocumentId("doc-a"))

    assert [fact.fact_id for fact in result.items] == [f"fact-{index:02d}" for index in range(50)]
    assert result.reasons == ("result_limit",)


@pytest.mark.parametrize("combination", MIXED_VISIBLE)
def test_every_fact_read_in_a_shared_namespace_sees_only_visible_documents(*, tmp_path: Path, combination: str) -> None:
    world = mixed_world(combination=combination)
    visible = MIXED_VISIBLE[combination]
    by_document = {
        document_id: _facts(tmp_path=tmp_path / document_id, world=world, selector=DocumentId(document_id))
        for document_id in ALL_MIXED_DOCUMENTS
    }
    by_id = _facts(
        tmp_path=tmp_path / "by-id",
        world=world,
        selector=FactIds(tuple(f"fact-supply-{document_id}" for document_id in ALL_MIXED_DOCUMENTS)),
    )
    expanded = {
        document_id: _expand(
            tmp_path=tmp_path / f"expand-{document_id}",
            world=world,
            entity_id=entity_id_of(document_id=document_id, local_id="e", name=f"Entity {document_id}"),
        )
        for document_id in ALL_MIXED_DOCUMENTS
    }

    for document_id in ALL_MIXED_DOCUMENTS:
        expected_ids = [f"fact-date-{document_id}", f"fact-supply-{document_id}"] if document_id in visible else []
        assert [fact.fact_id for fact in by_document[document_id].items] == expected_ids
        assert (by_document[document_id].reasons == ()) == (document_id in visible)
        assert [fact.fact_id for fact in expanded[document_id].items] == expected_ids[1:]
    assert sorted(fact.fact_id for fact in by_id.items) == sorted(
        f"fact-supply-{document_id}" for document_id in visible
    )
    assert by_id.reasons == ("unavailable",)


WITHHELD_CALLS = {
    "by-id": ("get_facts", {"selector": FactIds(("fact-supply",))}),
    "by-document": ("get_facts", {"selector": DocumentId("doc-a")}),
    "expand": ("expand_entity", {"entity_id": ACME}),
    "chunk-context": ("get_chunk_context", {"chunks": (ChunkRef(document_id="doc-a", chunk_sequence_number=0),)}),
}


def _unlocated_buyer_world() -> World:
    entities = (
        EntitySpec(local_id="acme", name="Acme", chunks=(3,)),
        EntitySpec(local_id="north", name="Northwind", chunks=(3,), located=False),
    )
    fact = FactSpec(fact_id="fact-supply", chunks=(0,), roles=(("supplier", "acme"), ("buyer", "north")))
    return single_set_world(make_document(document_id="doc-a", texts=TEXTS, entities=entities, facts=(fact,)))


def _ghost_buyer_world() -> World:
    entities = (EntitySpec(local_id="acme", name="Acme", chunks=(3,)),)
    fact = FactSpec(fact_id="fact-supply", chunks=(0,), roles=(("supplier", "acme"), ("buyer", "ghost")))
    return single_set_world(make_document(document_id="doc-a", texts=TEXTS, entities=entities, facts=(fact,)))


@pytest.mark.parametrize("call", WITHHELD_CALLS)
@pytest.mark.parametrize(
    "make_world", [_unlocated_buyer_world, _ghost_buyer_world], ids=["no-visible-id", "unresolved"]
)
def test_a_withheld_fact_makes_every_fact_read_incomplete(*, tmp_path: Path, make_world, call: str) -> None:
    name, arguments = WITHHELD_CALLS[call]

    result = _read(tmp_path=tmp_path, world=make_world(), call=name, **arguments)

    assert [fact for item in result.items for fact in getattr(item, "facts", (item,))] == []
    assert (result.incomplete, result.reasons) == (True, ("source_unavailable",))


def test_a_withheld_fact_beside_a_missing_id_adds_one_source_unavailable(*, tmp_path: Path) -> None:
    result = _facts(tmp_path=tmp_path, world=_ghost_buyer_world(), selector=FactIds(("fact-supply", "missing")))

    assert (result.items, result.reasons) == ((), ("unavailable", "source_unavailable"))


def test_a_fact_with_every_role_resolved_is_returned_complete(*, tmp_path: Path) -> None:
    world = single_set_world(_document(facts=(SUPPLY,)))

    result = _facts(tmp_path=tmp_path, world=world, selector=FactIds(("fact-supply",)))

    assert [fact.fact_id for fact in result.items] == ["fact-supply"]
    assert (result.incomplete, result.reasons) == (False, ())
