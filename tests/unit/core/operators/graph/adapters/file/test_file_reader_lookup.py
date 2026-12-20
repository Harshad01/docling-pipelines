# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

from pathlib import Path

import pytest

from docpipe.core.operators.graph.domain.read_contract import EntityItem, ReadEnvelope
from tests.unit.core.operators.graph.adapters.file.file_world import fresh_call, open_reader, publish_world
from tests.unit.core.operators.graph.adapters.read_fixtures import (
    ACL_PROTECTED,
    ACL_UNPROTECTED,
    CALLER,
    GRAPH_ID,
    MIXED_VISIBLE,
    AliasSpec,
    EntitySpec,
    SetSpec,
    World,
    entity_id_of,
    make_document,
    mixed_world,
)

LEASE_TEXTS = {0: "Acme Corp signs the lease.", 1: "Lessor means Acme Corp."}


def _lease_document(*, document_id: str = "doc-lease", party: str = "Acme Corp", allowed_users=(CALLER,)):
    return make_document(
        document_id=document_id,
        texts={0: f"{party} signs the lease.", 1: f"Lessor means {party}."},
        entities=(EntitySpec(local_id="party", name=party, chunks=(0,)),),
        aliases=(AliasSpec(local_id="party", short_name="Lessor", full_name=party, chunk=1),),
        allowed_users=allowed_users,
    )


def _open_world(*documents, **kwargs) -> World:
    return World(sets=(SetSpec(set_id="set-open", acl_state=ACL_UNPROTECTED, documents=tuple(documents)),), **kwargs)


def _lookup(*, tmp_path: Path, world: World, name: str, entity_type: str | None = None, limit: int = 20):
    path = tmp_path / "graph.duckdb"
    publish_world(world=world, path=path)
    deadline, budget = fresh_call()
    with open_reader(path=path) as reader:
        return reader.find_entities(
            graph_id=GRAPH_ID,
            scope=world.scope(),
            name=name,
            entity_type=entity_type,
            limit=limit,
            verifier=world.verifier(),
            deadline=deadline,
            budget=budget,
        )


def _names(result: ReadEnvelope[EntityItem]) -> list[str]:
    return [item.name for item in result.items]


@pytest.mark.parametrize("query", ["acme", "  ACME   corp ", "me Co"])
def test_lookup_matches_normalized_substrings_of_visible_names(*, tmp_path: Path, query: str) -> None:
    result = _lookup(tmp_path=tmp_path, world=_open_world(_lease_document()), name=query)

    assert _names(result) == ["Acme Corp"]
    assert not result.incomplete
    item = result.items[0]
    assert item.entity_id == entity_id_of(document_id="doc-lease", local_id="party", name="Acme Corp")
    assert item.entity_type == "ORG"
    assert [(ref.document_id, ref.chunk_sequence_number) for ref in item.sources] == [("doc-lease", 0)]


def test_lookup_returns_the_alias_that_matched_with_its_own_source(*, tmp_path: Path) -> None:
    result = _lookup(tmp_path=tmp_path, world=_open_world(_lease_document()), name="lessor")

    assert _names(result) == ["Acme Corp"]
    [alias] = result.items[0].matched_aliases
    assert (alias.short_name, alias.document_id, alias.chunk_sequence_number) == ("Lessor", "doc-lease", 1)


def test_lookup_with_no_visible_match_is_complete_and_empty(*, tmp_path: Path) -> None:
    result = _lookup(tmp_path=tmp_path, world=_open_world(_lease_document()), name="globex")

    assert (result.items, result.incomplete, result.reasons) == ((), False, ())


def test_lookup_type_filter_is_exact_after_normalization(*, tmp_path: Path) -> None:
    world = _open_world(_lease_document())

    wrong = _lookup(tmp_path=tmp_path / "wrong", world=world, name="acme", entity_type="person")
    right = _lookup(tmp_path=tmp_path / "right", world=world, name="acme", entity_type=" org ")

    assert (wrong.items, _names(right)) == ((), ["Acme Corp"])


def test_alias_in_a_denied_document_neither_matches_nor_appears(*, tmp_path: Path) -> None:
    visible = make_document(
        document_id="doc-visible",
        texts={0: "Acme Corp signs a lease."},
        entities=(EntitySpec(local_id="party", name="Acme Corp", chunks=(0,)),),
    )
    denied = _lease_document(document_id="doc-denied", allowed_users=("someone-else",))
    world = World(
        sets=(
            SetSpec(set_id="set-open", acl_state=ACL_UNPROTECTED, documents=(visible,)),
            SetSpec(set_id="set-prot", acl_state=ACL_PROTECTED, documents=(denied,)),
        ),
        keywords=("lease",),
    )

    by_alias = _lookup(tmp_path=tmp_path / "alias", world=world, name="lessor")
    by_name = _lookup(tmp_path=tmp_path / "name", world=world, name="acme")

    assert by_alias.items == ()
    assert [(ref.document_id) for item in by_name.items for ref in item.sources] == ["doc-visible"]
    assert all(not item.matched_aliases for item in by_name.items)


def test_same_alias_in_two_documents_returns_each_party_with_its_own_source(*, tmp_path: Path) -> None:
    world = _open_world(
        _lease_document(document_id="doc-1", party="Acme Corp"), _lease_document(document_id="doc-2", party="Beta LLC")
    )

    result = _lookup(tmp_path=tmp_path, world=world, name="lessor")

    assert sorted(_names(result)) == ["Acme Corp", "Beta LLC"]
    assert {item.name: item.matched_aliases[0].document_id for item in result.items} == {
        "Acme Corp": "doc-1",
        "Beta LLC": "doc-2",
    }


def test_homonyms_stay_separate_and_the_type_filter_picks_one(*, tmp_path: Path) -> None:
    person = make_document(
        document_id="doc-person",
        texts={0: "Paris the person visits."},
        entities=(EntitySpec(local_id="paris", name="Paris", chunks=(0,), entity_type="PERSON"),),
    )
    city = make_document(
        document_id="doc-city",
        texts={0: "Paris the city grows."},
        entities=(EntitySpec(local_id="paris", name="Paris", chunks=(0,), entity_type="CITY"),),
    )
    world = _open_world(person, city, keywords=("person", "city"))

    both = _lookup(tmp_path=tmp_path / "both", world=world, name="paris")
    only_city = _lookup(tmp_path=tmp_path / "city", world=world, name="paris", entity_type="city")

    assert sorted(item.entity_type for item in both.items) == ["CITY", "PERSON"]
    assert [item.entity_type for item in only_city.items] == ["CITY"]
    assert [item.entity_id for item in both.items] == sorted(item.entity_id for item in both.items)


def test_lookup_reports_result_limit_beyond_the_requested_limit(*, tmp_path: Path) -> None:
    documents = [
        make_document(
            document_id=f"doc-{index}",
            texts={0: f"Co {index} exists."},
            entities=(EntitySpec(local_id="co", name=f"Co {index}", chunks=(0,)),),
        )
        for index in range(3)
    ]

    result = _lookup(tmp_path=tmp_path, world=_open_world(*documents), name="co", limit=2)

    assert len(result.items) == 2
    assert (result.incomplete, result.reasons) == (True, ("result_limit",))


@pytest.mark.parametrize("combination", MIXED_VISIBLE)
def test_lookup_in_a_shared_namespace_sees_only_visible_documents(*, tmp_path: Path, combination: str) -> None:
    result = _lookup(tmp_path=tmp_path, world=mixed_world(combination=combination), name="entity doc")

    assert sorted(_names(result)) == sorted(f"Entity {document_id}" for document_id in MIXED_VISIBLE[combination])
    assert not result.incomplete
