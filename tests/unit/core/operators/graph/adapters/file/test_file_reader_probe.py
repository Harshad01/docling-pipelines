# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

import hashlib
from dataclasses import replace
from pathlib import Path

import duckdb
import pytest

from docpipe.core.operators.graph.adapters.file.graph_reader import FileGraphReader
from docpipe.core.operators.graph.domain.projection import SetGrant
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, RecordBudget
from tests.unit.core.operators.graph.adapters.file.file_world import fresh_call, open_reader, publish_world
from tests.unit.core.operators.graph.adapters.read_fixtures import (
    ACL_PROTECTED,
    ACL_UNKNOWN,
    ACL_UNPROTECTED,
    CALLER,
    NAMESPACE,
    EntitySpec,
    SetSpec,
    World,
    make_document,
)

TEXTS = {0: "Acme supplies Northwind."}
ENTITIES = (EntitySpec(local_id="acme", name="Acme", chunks=(0,)),)


def _world(*, acl_state: str, allowed_users: tuple[str, ...] | None) -> World:
    document = make_document(document_id="doc-a", texts=TEXTS, entities=ENTITIES, allowed_users=allowed_users)
    return World(sets=(SetSpec(set_id="set-a", acl_state=acl_state, documents=(document,)),))


@pytest.mark.parametrize(
    ("acl_state", "allowed_users", "expected"),
    [
        pytest.param(ACL_UNPROTECTED, None, True, id="open-null-acl"),
        pytest.param(ACL_UNPROTECTED, (), True, id="open-empty-acl"),
        pytest.param(ACL_PROTECTED, (CALLER,), True, id="protected-caller-listed"),
        pytest.param(ACL_PROTECTED, ("someone-else",), False, id="protected-caller-denied"),
        pytest.param(ACL_PROTECTED, None, False, id="protected-null-acl"),
        pytest.param(ACL_PROTECTED, (), False, id="protected-empty-acl"),
        pytest.param(ACL_UNKNOWN, (CALLER,), False, id="unknown-state"),
    ],
)
def test_probe_applies_each_set_acl(
    *, tmp_path: Path, acl_state: str, allowed_users: tuple[str, ...] | None, expected: bool
) -> None:
    world = _world(acl_state=acl_state, allowed_users=allowed_users)
    publish_world(world=world, path=tmp_path / "graph.duckdb")
    deadline, budget = fresh_call()

    with open_reader(path=tmp_path / "graph.duckdb") as reader:
        result = reader.has_authorized_completed_document(scope=world.scope(), deadline=deadline, budget=budget)

    assert result.items == (expected,)
    assert not result.incomplete


def test_the_copied_graph_acl_is_not_a_gate_for_a_prefiltered_scope(*, tmp_path: Path) -> None:
    world = _world(acl_state=ACL_PROTECTED, allowed_users=("someone-else",))
    prefiltered = SetGrant(set_id="set-a", acl_state=ACL_PROTECTED, documents={"doc-a": "content:doc-a"})
    publish_world(world=world, path=tmp_path / "graph.duckdb")
    deadline, budget = fresh_call()

    with open_reader(path=tmp_path / "graph.duckdb") as reader:
        result = reader.has_authorized_completed_document(
            scope=replace(world.scope(), grants=(prefiltered,)), deadline=deadline, budget=budget
        )

    assert result.items == (True,)


def test_probe_ignores_a_grant_at_another_revision(*, tmp_path: Path) -> None:
    world = _world(acl_state=ACL_UNPROTECTED, allowed_users=None)
    stale = replace(world.sets[0], revision_overrides={"doc-a": "content:older"})
    publish_world(world=world, path=tmp_path / "graph.duckdb")
    deadline, budget = fresh_call()

    with open_reader(path=tmp_path / "graph.duckdb") as reader:
        result = reader.has_authorized_completed_document(
            scope=replace(world.scope(), grants=(stale.grant(),)), deadline=deadline, budget=budget
        )

    assert result.items == (False,)


def test_probe_ignores_documents_of_another_library(*, tmp_path: Path) -> None:
    world = _world(acl_state=ACL_UNPROTECTED, allowed_users=None)
    foreign = make_document(document_id="doc-foreign", texts=TEXTS, entities=ENTITIES)
    only_foreign = World(sets=(SetSpec(set_id="set-b", acl_state=ACL_UNPROTECTED, documents=(foreign,)),))
    publish_world(world=world, path=tmp_path / "graph.duckdb")
    deadline, budget = fresh_call()

    with open_reader(path=tmp_path / "graph.duckdb") as reader:
        result = reader.has_authorized_completed_document(scope=only_foreign.scope(), deadline=deadline, budget=budget)

    assert result.items == (False,)


def test_open_never_creates_a_missing_file(*, tmp_path: Path) -> None:
    missing = tmp_path / "absent.duckdb"

    with pytest.raises(FileNotFoundError):
        FileGraphReader.open(storage_path=str(missing), namespace=NAMESPACE)

    assert not missing.exists()


def test_reads_leave_the_file_unchanged(*, tmp_path: Path) -> None:
    world = _world(acl_state=ACL_UNPROTECTED, allowed_users=None)
    path = tmp_path / "graph.duckdb"
    publish_world(world=world, path=path)
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    deadline, budget = fresh_call()

    with open_reader(path=path) as reader:
        reader.has_authorized_completed_document(scope=world.scope(), deadline=deadline, budget=budget)

    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_probe_reports_unavailable_when_the_store_has_no_graph_tables(*, tmp_path: Path) -> None:
    path = tmp_path / "empty.duckdb"
    duckdb.connect(str(path)).close()
    deadline, budget = fresh_call()

    with open_reader(path=path) as reader:
        result = reader.has_authorized_completed_document(
            scope=_world(acl_state=ACL_UNPROTECTED, allowed_users=None).scope(), deadline=deadline, budget=budget
        )

    assert (result.items, result.reasons) == ((), ("unavailable",))


def test_probe_stops_on_a_spent_budget_and_an_expired_deadline(*, tmp_path: Path) -> None:
    world = _world(acl_state=ACL_UNPROTECTED, allowed_users=None)
    publish_world(world=world, path=tmp_path / "graph.duckdb")

    with open_reader(path=tmp_path / "graph.duckdb") as reader:
        spent = reader.has_authorized_completed_document(
            scope=world.scope(), deadline=CallDeadline.start(), budget=RecordBudget(limit=0)
        )
        expired = reader.has_authorized_completed_document(
            scope=world.scope(), deadline=CallDeadline.start(remaining_seconds=0), budget=RecordBudget()
        )

    assert (spent.items, spent.reasons) == ((), ("candidate_limit",))
    assert (expired.items, expired.reasons) == ((), ("deadline",))
