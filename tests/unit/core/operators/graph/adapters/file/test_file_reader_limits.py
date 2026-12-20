# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Record budget, deadline, backend failure and cancellation, run through every tool."""

import threading
from pathlib import Path
from typing import Protocol

import duckdb
import pytest

from docpipe.core.operators.graph.adapters.file.graph_reader import FileGraphReader
from docpipe.core.operators.graph.adapters.file.read_session import ReadSession, ReadStop
from docpipe.core.operators.graph.adapters.file.read_sql import any_visible_document
from docpipe.core.operators.graph.domain.read_contract import (
    RECORD_BUDGET_LIMIT,
    CallDeadline,
    ChunkRef,
    DocumentId,
    ReadEnvelope,
    RecordBudget,
)
from tests.unit.core.operators.graph.adapters.file.file_world import fresh_call, open_reader, publish_world
from tests.unit.core.operators.graph.adapters.read_fixtures import (
    ALPHA,
    ALPHA_BETA,
    BETA,
    BETA_GAMMA,
    GAMMA,
    GRAPH_ID,
    EntitySpec,
    World,
    chain_document,
    make_document,
    single_set_world,
)
from tests.unit.core.operators.graph.domain.boundary_fixtures import charged_row_failing_proof_fixture

WORLD = single_set_world(chain_document(ALPHA_BETA, BETA_GAMMA))


class ToolCall(Protocol):
    def __call__(
        self, *, reader: FileGraphReader, world: World, deadline: CallDeadline, budget: RecordBudget
    ) -> ReadEnvelope: ...


def _lookup(*, reader: FileGraphReader, world: World, deadline: CallDeadline, budget: RecordBudget) -> ReadEnvelope:
    return reader.find_entities(
        graph_id=GRAPH_ID, scope=world.scope(), name="a", verifier=world.verifier(), deadline=deadline, budget=budget
    )


def _expand(*, reader: FileGraphReader, world: World, deadline: CallDeadline, budget: RecordBudget) -> ReadEnvelope:
    return reader.expand_entity(
        graph_id=GRAPH_ID,
        scope=world.scope(),
        entity_id=BETA,
        verifier=world.verifier(),
        deadline=deadline,
        budget=budget,
    )


def _path(*, reader: FileGraphReader, world: World, deadline: CallDeadline, budget: RecordBudget) -> ReadEnvelope:
    return reader.find_path(
        graph_id=GRAPH_ID,
        scope=world.scope(),
        start_entity_id=ALPHA,
        end_entity_id=GAMMA,
        verifier=world.verifier(),
        deadline=deadline,
        budget=budget,
    )


def _facts(*, reader: FileGraphReader, world: World, deadline: CallDeadline, budget: RecordBudget) -> ReadEnvelope:
    return reader.get_facts(
        graph_id=GRAPH_ID,
        scope=world.scope(),
        selector=DocumentId("doc-open"),
        verifier=world.verifier(),
        deadline=deadline,
        budget=budget,
    )


def _chunks(*, reader: FileGraphReader, world: World, deadline: CallDeadline, budget: RecordBudget) -> ReadEnvelope:
    return reader.get_chunk_context(
        graph_id=GRAPH_ID,
        scope=world.scope(),
        chunks=(ChunkRef(document_id="doc-open", chunk_sequence_number=0),),
        neighbors=2,
        verifier=world.verifier(),
        deadline=deadline,
        budget=budget,
    )


TOOLS: dict[str, ToolCall] = {
    "find_entities": _lookup,
    "expand_entity": _expand,
    "find_path": _path,
    "get_facts": _facts,
    "get_chunk_context": _chunks,
}


@pytest.fixture
def graph_path(*, tmp_path: Path) -> Path:
    path = tmp_path / "graph.duckdb"
    publish_world(world=WORLD, path=path)
    return path


def _run(*, path: Path, tool: str, limit: int | None = None) -> tuple[ReadEnvelope, int]:
    deadline, budget = fresh_call(budget=limit)
    with open_reader(path=path) as reader:
        return TOOLS[tool](reader=reader, world=WORLD, deadline=deadline, budget=budget), budget.used


@pytest.mark.parametrize("tool", TOOLS)
def test_a_call_needing_exactly_its_budget_completes_and_one_unit_less_stops(*, graph_path: Path, tool: str) -> None:
    full, needed = _run(path=graph_path, tool=tool)

    exact, _ = _run(path=graph_path, tool=tool, limit=needed)
    short, used_short = _run(path=graph_path, tool=tool, limit=needed - 1)

    assert full.items and not full.incomplete
    assert exact == full
    assert short.reasons == ("candidate_limit",)
    assert all(item in full.items for item in short.items)
    assert used_short == needed - 1


@pytest.mark.parametrize("tool", TOOLS)
def test_a_zero_budget_is_never_a_complete_empty_result(*, graph_path: Path, tool: str) -> None:
    result, used = _run(path=graph_path, tool=tool, limit=0)

    assert (result.items, result.reasons, used) == ((), ("candidate_limit",), 0)


@pytest.mark.parametrize("tool", TOOLS)
def test_an_expired_deadline_reads_nothing(*, graph_path: Path, tool: str) -> None:
    budget = RecordBudget()
    with open_reader(path=graph_path) as reader:
        result = TOOLS[tool](
            reader=reader, world=WORLD, deadline=CallDeadline.start(remaining_seconds=0), budget=budget
        )

    assert (result.items, result.reasons, budget.used) == ((), ("deadline",), 0)


@pytest.mark.parametrize("tool", TOOLS)
def test_a_store_without_graph_tables_reports_unavailable(*, tmp_path: Path, tool: str) -> None:
    path = tmp_path / "empty.duckdb"
    duckdb.connect(str(path)).close()
    deadline, budget = fresh_call()

    with open_reader(path=path) as reader:
        result = TOOLS[tool](reader=reader, world=WORLD, deadline=deadline, budget=budget)

    assert (result.items, result.reasons) == ((), ("unavailable",))


def _many_entities_world(*, count: int) -> World:
    documents = [
        make_document(
            document_id=f"doc-{index:03d}",
            texts={0: f"Company {index:03d} is named."},
            entities=(EntitySpec(local_id="co", name=f"Company {index:03d}", chunks=(0,)),),
        )
        for index in range(count)
    ]
    return single_set_world(*documents)


@pytest.mark.parametrize(("count", "budget_is_spent"), [(200, False), (201, True)])
def test_the_default_budget_is_exactly_one_thousand_units(*, tmp_path: Path, count: int, budget_is_spent: bool) -> None:
    world = _many_entities_world(count=count)
    publish_world(world=world, path=tmp_path / "graph.duckdb")
    deadline, budget = fresh_call()

    with open_reader(path=tmp_path / "graph.duckdb") as reader:
        result = reader.find_entities(
            graph_id=GRAPH_ID,
            scope=world.scope(),
            name="company",
            limit=20,
            verifier=world.verifier(),
            deadline=deadline,
            budget=budget,
        )

    assert (budget.used, "candidate_limit" in result.reasons) == (RECORD_BUDGET_LIMIT, budget_is_spent)
    assert "result_limit" in result.reasons or budget_is_spent


def test_a_fetched_row_that_fails_the_proof_is_charged(*, tmp_path: Path) -> None:
    case = charged_row_failing_proof_fixture()
    world = single_set_world(
        make_document(
            document_id="doc-open",
            texts={0: "Acme is named."},
            entities=(EntitySpec(local_id="acme", name="Acme", chunks=(0,)),),
        )
    )
    publish_world(world=world, path=tmp_path / "graph.duckdb")
    failing = world.verifier(attachment_overrides={("set-open", "doc-open", 0): case.graph_text})

    def run(limit: int | None):
        deadline, budget = fresh_call(budget=limit)
        with open_reader(path=tmp_path / "graph.duckdb") as reader:
            result = reader.find_entities(
                graph_id=GRAPH_ID,
                scope=world.scope(),
                name="acme",
                verifier=failing,
                deadline=deadline,
                budget=budget,
            )
        return result, budget.used

    unlimited, needed = run(None)
    at_limit, _ = run(needed)
    over_limit, _ = run(needed - 1)

    assert unlimited.reasons == (case.expected_reason_at_limit,)
    assert at_limit.reasons == (case.expected_reason_at_limit,)
    assert over_limit.reasons == (case.expected_reason_over_limit,)


class _BlockingCursor:
    """Stands in for a long query that only ends when it is interrupted."""

    description = (("document_id",),)

    def __init__(self) -> None:
        self.released = threading.Event()

    def execute(self, *_args: object) -> "_BlockingCursor":
        self.released.wait(timeout=5)
        raise duckdb.InterruptException("interrupted")

    def interrupt(self) -> None:
        self.released.set()


def test_a_running_query_is_interrupted_at_the_deadline() -> None:
    cursor = _BlockingCursor()
    session = ReadSession(
        cursor=cursor,  # type: ignore[arg-type]
        scope=WORLD.scope(),
        deadline=CallDeadline.start(remaining_seconds=0.05),
        budget=RecordBudget(),
    )

    with pytest.raises(ReadStop) as stop:
        session.fetch(body=any_visible_document())

    assert stop.value.reason == "deadline"
