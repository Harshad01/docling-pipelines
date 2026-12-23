# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

from pathlib import Path

import pytest

from docpipe.core.operators.graph.domain.read_contract import ReadEnvelope
from tests.unit.core.operators.graph.adapters.file.file_world import fresh_call, open_reader, publish_world
from tests.unit.core.operators.graph.adapters.read_fixtures import (
    ACL_PROTECTED,
    ACL_UNPROTECTED,
    ALPHA,
    ALPHA_BETA,
    BETA,
    BETA_GAMMA,
    CHAIN_ENTITIES,
    CHAIN_TEXTS,
    DISPOSITION_FLAGGED,
    GAMMA,
    GRAPH_ID,
    EntitySpec,
    FactSpec,
    SetSpec,
    World,
    chain_document,
    entity_id_of,
    make_document,
    single_set_world,
)

_document = chain_document


def _find_path(*, tmp_path: Path, world: World, start: str, end: str, limit: int = 5, budget: int | None = None):
    path = tmp_path / "graph.duckdb"
    publish_world(world=world, path=path)
    deadline, call_budget = fresh_call(budget=budget)
    with open_reader(path=path) as reader:
        return reader.find_path(
            graph_id=GRAPH_ID,
            scope=world.scope(),
            start_entity_id=start,
            end_entity_id=end,
            limit=limit,
            verifier=world.verifier(),
            deadline=deadline,
            budget=call_budget,
        )


def _shape(result: ReadEnvelope) -> list[tuple[tuple[str, ...], tuple[str, ...]]]:
    return [(path.entity_ids, tuple(step.fact.fact_id for step in path.steps)) for path in result.items]


def test_two_facts_join_through_a_shared_entity_with_separate_evidence(*, tmp_path: Path) -> None:
    result = _find_path(
        tmp_path=tmp_path, world=single_set_world(_document(ALPHA_BETA, BETA_GAMMA)), start=ALPHA, end=GAMMA
    )

    assert _shape(result) == [((ALPHA, BETA, GAMMA), ("f1", "f2"))]
    first, second = result.items[0].steps
    assert (first.from_role, first.to_role, second.from_role, second.to_role) == (
        "supplier",
        "buyer",
        "supplier",
        "buyer",
    )
    assert [step.fact.evidence[0].chunk_sequence_number for step in result.items[0].steps] == [0, 1]
    assert not result.incomplete


def test_the_same_connection_is_found_from_the_other_end(*, tmp_path: Path) -> None:
    result = _find_path(
        tmp_path=tmp_path, world=single_set_world(_document(ALPHA_BETA, BETA_GAMMA)), start=GAMMA, end=ALPHA
    )

    assert _shape(result) == [((GAMMA, BETA, ALPHA), ("f2", "f1"))]


def test_one_n_ary_fact_connects_two_of_its_participants(*, tmp_path: Path) -> None:
    trio = FactSpec(fact_id="f-trio", chunks=(0,), roles=(("a", "alpha"), ("b", "beta"), ("c", "gamma")))

    result = _find_path(tmp_path=tmp_path, world=single_set_world(_document(trio)), start=ALPHA, end=GAMMA)

    assert _shape(result) == [((ALPHA, GAMMA), ("f-trio",))]
    assert (result.items[0].steps[0].from_role, result.items[0].steps[0].to_role) == ("a", "c")


def test_a_triangle_gives_the_direct_fact_first_and_never_reuses_an_entity_or_fact(*, tmp_path: Path) -> None:
    direct = FactSpec(fact_id="f0-direct", chunks=(0,), roles=(("x", "gamma"), ("y", "alpha")))
    world = single_set_world(_document(ALPHA_BETA, BETA_GAMMA, direct))

    result = _find_path(tmp_path=tmp_path, world=world, start=ALPHA, end=GAMMA)

    assert _shape(result) == [((ALPHA, GAMMA), ("f0-direct",)), ((ALPHA, BETA, GAMMA), ("f1", "f2"))]


def test_a_flagged_fact_is_not_a_connection(*, tmp_path: Path) -> None:
    flagged = FactSpec(
        fact_id="f-flagged",
        chunks=(0,),
        roles=(("x", "alpha"), ("y", "gamma")),
        disposition=DISPOSITION_FLAGGED,
    )

    result = _find_path(tmp_path=tmp_path, world=single_set_world(_document(flagged)), start=ALPHA, end=GAMMA)

    assert (result.items, result.incomplete) == ((), False)


def test_only_a_longer_connection_gives_a_complete_empty_result(*, tmp_path: Path) -> None:
    delta = EntitySpec(local_id="delta", name="Delta", chunks=(2,))
    gamma_delta = FactSpec(fact_id="f3", chunks=(1,), roles=(("a", "gamma"), ("b", "delta")))
    document = make_document(
        document_id="doc-open",
        texts=CHAIN_TEXTS,
        entities=(*CHAIN_ENTITIES, delta),
        facts=(ALPHA_BETA, BETA_GAMMA, gamma_delta),
    )
    delta_id = entity_id_of(document_id="doc-open", local_id="delta", name="Delta")

    result = _find_path(tmp_path=tmp_path, world=single_set_world(document), start=ALPHA, end=delta_id)

    assert (result.items, result.incomplete) == ((), False)


def test_endpoints_must_differ(*, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="distinct"):
        _find_path(tmp_path=tmp_path, world=single_set_world(_document(ALPHA_BETA)), start=ALPHA, end=ALPHA)


@pytest.mark.parametrize("which", ["start", "end"])
def test_an_unknown_endpoint_is_generic_unavailable(*, tmp_path: Path, which: str) -> None:
    ends = {"start": ("unknown", GAMMA), "end": (ALPHA, "unknown")}[which]

    result = _find_path(
        tmp_path=tmp_path,
        world=single_set_world(_document(ALPHA_BETA, BETA_GAMMA)),
        start=ends[0],
        end=ends[1],
    )

    assert (result.items, result.reasons) == ((), ("unavailable",))


def _hidden_shortcut_worlds() -> tuple[World, World]:
    """The visible two-fact route, with and without a denied document holding a direct Alpha-Gamma fact."""
    open_document = _document(ALPHA_BETA, BETA_GAMMA)
    hidden = make_document(
        document_id="doc-hidden",
        texts={0: "Alpha steel supplies Gamma.", 1: "Alpha and Gamma are named in steel."},
        entities=(
            EntitySpec(local_id="alpha", name="Alpha", chunks=(1,)),
            EntitySpec(local_id="gamma", name="Gamma", chunks=(1,)),
        ),
        facts=(FactSpec(fact_id="f-hidden", chunks=(0,), roles=(("x", "alpha"), ("y", "gamma"))),),
        allowed_users=("someone-else",),
    )
    open_set = SetSpec(set_id="set-open", acl_state=ACL_UNPROTECTED, documents=(open_document,))
    protected = SetSpec(set_id="set-prot", acl_state=ACL_PROTECTED, documents=(hidden,))
    return World(sets=(open_set, protected), keywords=("steel",)), World(sets=(open_set,))


def test_a_hidden_shortest_path_neither_appears_nor_changes_the_visible_alternative(*, tmp_path: Path) -> None:
    with_hidden, without_hidden = _hidden_shortcut_worlds()

    result = _find_path(tmp_path=tmp_path / "hidden", world=with_hidden, start=ALPHA, end=GAMMA)
    baseline = _find_path(tmp_path=tmp_path / "never-stored", world=without_hidden, start=ALPHA, end=GAMMA)

    assert _shape(result) == [((ALPHA, BETA, GAMMA), ("f1", "f2"))]
    assert result == baseline


def test_authorized_facts_of_different_sets_join_with_their_own_citations(*, tmp_path: Path) -> None:
    open_document = _document(ALPHA_BETA)
    protected_document = make_document(
        document_id="doc-prot",
        texts={0: "Beta steel supplies Gamma.", 1: "Beta and Gamma are named in steel."},
        entities=(
            EntitySpec(local_id="beta", name="Beta", chunks=(0, 1)),
            EntitySpec(local_id="gamma", name="Gamma", chunks=(1,)),
        ),
        facts=(FactSpec(fact_id="f-prot", chunks=(0,), roles=(("supplier", "beta"), ("buyer", "gamma"))),),
    )
    world = World(
        sets=(
            SetSpec(set_id="set-open", acl_state=ACL_UNPROTECTED, documents=(open_document,)),
            SetSpec(set_id="set-prot", acl_state=ACL_PROTECTED, documents=(protected_document,)),
        ),
        keywords=("steel",),
    )
    # Both Gamma mentions are directly supported, so one group takes its ID from the smaller document.
    result = _find_path(tmp_path=tmp_path, world=world, start=ALPHA, end=GAMMA)

    [path] = result.items
    assert [step.fact.document_id for step in path.steps] == ["doc-open", "doc-prot"]
    assert [step.fact.evidence[0].document_id for step in path.steps] == ["doc-open", "doc-prot"]


def test_two_documents_with_the_same_fact_id_give_no_route_through_both(*, tmp_path: Path) -> None:
    open_document = _document(ALPHA_BETA)
    protected_document = make_document(
        document_id="doc-prot",
        texts={0: "Beta steel supplies Gamma.", 1: "Beta and Gamma are named in steel."},
        entities=(
            EntitySpec(local_id="beta", name="Beta", chunks=(0, 1)),
            EntitySpec(local_id="gamma", name="Gamma", chunks=(1,)),
        ),
        facts=(FactSpec(fact_id=ALPHA_BETA.fact_id, chunks=(0,), roles=(("supplier", "beta"), ("buyer", "gamma"))),),
    )
    world = World(
        sets=(
            SetSpec(set_id="set-open", acl_state=ACL_UNPROTECTED, documents=(open_document,)),
            SetSpec(set_id="set-prot", acl_state=ACL_PROTECTED, documents=(protected_document,)),
        ),
        keywords=("steel",),
    )

    result = _find_path(tmp_path=tmp_path, world=world, start=ALPHA, end=GAMMA)

    assert (result.items, result.incomplete) == ((), False)


def test_more_paths_than_the_limit_report_result_limit(*, tmp_path: Path) -> None:
    extra = FactSpec(fact_id="f0-direct", chunks=(0,), roles=(("x", "alpha"), ("y", "gamma")))

    result = _find_path(
        tmp_path=tmp_path,
        world=single_set_world(_document(ALPHA_BETA, BETA_GAMMA, extra)),
        start=ALPHA,
        end=GAMMA,
        limit=1,
    )

    assert _shape(result) == [((ALPHA, GAMMA), ("f0-direct",))]
    assert result.reasons == ("result_limit",)


def test_a_high_degree_entity_reports_fanout_limit_even_without_a_path(*, tmp_path: Path) -> None:
    hub_facts = tuple(
        FactSpec(fact_id=f"hub-{index:03d}", chunks=(0,), roles=(("x", "alpha"), ("y", "beta"))) for index in range(101)
    )
    delta = EntitySpec(local_id="delta", name="Delta", chunks=(2,))
    document = make_document(
        document_id="doc-open", texts=CHAIN_TEXTS, entities=(*CHAIN_ENTITIES, delta), facts=hub_facts
    )
    delta_id = entity_id_of(document_id="doc-open", local_id="delta", name="Delta")

    result = _find_path(tmp_path=tmp_path, world=single_set_world(document), start=ALPHA, end=delta_id)

    assert (result.items, result.reasons) == ((), ("fanout_limit",))
