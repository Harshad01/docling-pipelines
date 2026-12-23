# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the table tools and for agent runs that answer from tables."""

import asyncio
import json
import re
import threading
from pathlib import Path
from typing import Any

import pytest

from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.retrieval.agent.agent_runner import RetrievalAgentRunner
from docpipe.core.retrieval.agent.baseline_tools import BaselineTools
from docpipe.core.retrieval.agent.prompt_host import PromptHost
from docpipe.core.retrieval.agent.table_tools import TABLE_TOOL_NAMES, TableTools
from docpipe.core.retrieval.application import library_population
from docpipe.core.retrieval.application.library_tables import LibraryTables, TableResult
from docpipe.core.retrieval.domain.agent_run import AgentRunRequest, AgentRunStatus, VectorHit
from tests.unit.core.retrieval.agent.fake_llm import ScriptedLLM, asks, call, change_before_the_answer, limits, says
from tests.unit.core.retrieval.application.fakes import expire_now
from tests.unit.core.retrieval.application.table_fakes import FakeTableStore, grid, library, table_source
from tests.unit.core.retrieval.vector_fakes import (
    CALLER,
    FakeResolver,
    FakeSearcher,
    derivative,
    fake_retriever,
    vector_store,
)

REQUEST = AgentRunRequest(owner=CALLER, document_library_id="lib-1", query="Highest price?", limit=3)
GUIDE = Path(__file__).resolve().parents[5] / "docs" / "guides" / "RETRIEVAL_TABLE_TOOLS_GUIDE.md"
WITHHELD = "Documents behind this answer changed"


@pytest.fixture
def store() -> FakeTableStore:
    store = FakeTableStore()
    store.put("d1", grid(header=["Item", "Price"], rows=[["Chair", "10"], ["Desk", "99"]]), users=(CALLER,))
    store.put("d2", grid(header=["Item", "Price"], rows=[["Lamp", "5"]]), users=(CALLER,))
    store.put("hidden", grid(header=["Item", "Price"], rows=[["Yacht", "999"]]), users=("bob",))
    return store


@pytest.fixture
def table_id(store) -> str:
    tables = library(store=store, resolver=FakeResolver(derivative(protected=True)))
    return tables.list_layouts(deadline=CallDeadline.start()).items[1]["table_id"]


def run(*, store: FakeTableStore, llm: ScriptedLLM, searcher: FakeSearcher | None = None, **limit_overrides: int):
    resolver = FakeResolver(derivative(vector_store(), protected=True))
    runner = RetrievalAgentRunner(
        llm=llm,
        retriever=fake_retriever(resolver=resolver, searcher=searcher),
        limits=limits(**limit_overrides),
        table_source=table_source(store=store, resolver=resolver),
    )
    return asyncio.run(runner(REQUEST))


def maximum_then(answer: str, *, table_id: str) -> ScriptedLLM:
    arguments = {"table_id": table_id, "column": "Price", "operation": "maximum"}
    return ScriptedLLM(asks(call("calculate_table_column", arguments=arguments)), says(answer))


class TestTools:
    @staticmethod
    def _tools(store: FakeTableStore) -> dict[str, Any]:
        return {tool.name: tool for tool in TableTools.build(tables=library(store=store))}

    def test_the_three_tools_have_strict_object_schemas(self, store):
        tools = self._tools(store)

        assert tuple(tools) == TABLE_TOOL_NAMES
        assert all(tool.parameters["additionalProperties"] is False for tool in tools.values())

    @pytest.mark.parametrize(
        ("name", "arguments"),
        [
            ("list_tables", {"library_id": "other"}),
            ("read_table_rows", {"table_id": "t-1", "filter": "chair"}),
            ("read_table_rows", {"table_id": "t-1", "offset": -1}),
            ("read_table_rows", {"table_id": "t-1", "columns": []}),
            ("read_table_rows", {}),
            ("calculate_table_column", {"table_id": "t-1", "column": "Price", "operation": "median"}),
            ("calculate_table_column", {"table_id": "t-1", "column": "Price", "operation": "sum", "row_ids": []}),
            (
                "calculate_table_column",
                {"table_id": "t-1", "column": "Price", "operation": "sum", "row_ids": ["r"] * 501},
            ),
        ],
    )
    def test_arguments_the_tool_does_not_define_are_refused_before_any_read(self, store, name, arguments):
        outcome = self._tools(store)[name].run(raw_arguments=arguments, deadline=CallDeadline.start())

        assert outcome.error == "invalid_arguments"
        assert store.inventory_calls == []

    def test_a_result_that_is_ready_after_the_deadline_is_not_returned(self, store, monkeypatch):
        deadline = CallDeadline.start()

        def finish_late(self, **_):
            expire_now(deadline=deadline)
            return TableResult(items=({"value": "1"},))

        monkeypatch.setattr(LibraryTables, "list_layouts", finish_late)

        outcome = self._tools(store)["list_tables"].run(raw_arguments={}, deadline=deadline)

        assert (outcome.items, outcome.reasons) == ((), ("deadline",))

    def test_a_result_that_came_too_late_leaves_no_evidence(self, store, table_id, monkeypatch):
        tables = library(store=store)
        deadline = CallDeadline.start()
        calculate = LibraryTables.calculate

        def finish_late(self, **arguments):
            result = calculate(self, **arguments)
            expire_now(deadline=deadline)
            return result

        monkeypatch.setattr(LibraryTables, "calculate", finish_late)
        tools = {tool.name: tool for tool in TableTools.build(tables=tables)}
        arguments = {"table_id": table_id, "column": "Price", "operation": "sum"}

        tools["calculate_table_column"].run(raw_arguments=arguments, deadline=deadline)

        assert not tables.has_evidence

    def test_describe_library_adds_counts_of_readable_documents_only(self, store):
        resolver = FakeResolver(derivative(protected=True))
        tables = library(store=store, resolver=resolver)
        tools = BaselineTools.build(retriever=fake_retriever(resolver=resolver), request=REQUEST, tables=tables)

        outcome = tools[0].run(raw_arguments={}, deadline=CallDeadline.start())

        assert outcome.items[0] == {"library_document_count": 2}
        assert (outcome.items[1]["document_set_id"], outcome.items[1]["document_count"]) == ("set-1", 2)
        assert [tool.name for tool in tools] == ["describe_library", "vector_search", *TABLE_TOOL_NAMES]


class TestPromptAndGuide:
    def test_the_prompt_names_every_table_tool_and_does_not_trust_search_for_complete_lists(self):
        prompt = PromptHost.system_prompt()

        assert all(name in prompt for name in TABLE_TOOL_NAMES)
        assert "never proof of a complete list" in prompt and "next_offset" in prompt

    def test_the_guide_describes_every_tool_with_exactly_its_arguments_and_its_links_resolve(self, store):
        guide = GUIDE.read_text(encoding="utf-8")

        for tool in TableTools.build(tables=library(store=store)):
            section = re.search(rf"^### `{tool.name}`\n(.*?)(?=^##)", guide, re.DOTALL | re.MULTILINE)
            assert section, tool.name
            assert set(re.findall(r"^\| `([a-z_]+)` \|", section[1], re.MULTILINE)) == set(
                tool.parameters.get("properties", {})
            )
        for target in re.findall(r"\]\((?!https?:|#)([^)#]+)", guide):
            assert (GUIDE.parent / target).exists(), target


class TestAgentRun:
    def test_an_answer_that_cites_the_row_with_the_maximum_succeeds(self, store, table_id):
        llm = maximum_then("The desk costs 99 [doc:d1].", table_id=table_id)

        result = run(store=store, llm=llm)

        assert (result.generated_text, result.status) == ("The desk costs 99 [doc:d1].", AgentRunStatus.SUCCESS)
        assert "Yacht" not in json.dumps(llm.requests[1]["messages"])

    def test_the_agent_can_add_up_rows_it_chose_from_a_page(self, store, table_id):
        page = library(store=store, resolver=FakeResolver(derivative(protected=True))).read_rows(
            layout_id=table_id,
            columns=None,
            sort_by=None,
            descending=False,
            document_id=None,
            offset=0,
            deadline=CallDeadline.start(),
        )
        furniture = [row_id for item in page.items for row_id, row in item.get("rows", {}).items() if row[0] != "Lamp"]
        arguments = {"table_id": table_id, "column": "Price", "operation": "sum", "row_ids": furniture}
        llm = ScriptedLLM(
            asks(call("read_table_rows", arguments={"table_id": table_id})),
            asks(call("calculate_table_column", arguments=arguments)),
            says("Furniture costs 109 [doc:d1]."),
        )

        result = run(store=store, llm=llm)

        assert all(row_id in json.dumps(llm.requests[1]["messages"]) for row_id in furniture)
        assert '"109"' in json.dumps(llm.requests[2]["messages"]).replace("\\", "")
        assert (result.generated_text, result.status) == ("Furniture costs 109 [doc:d1].", AgentRunStatus.SUCCESS)

    def test_a_citation_of_a_document_no_tool_returned_is_removed(self, store, table_id):
        result = run(store=store, llm=maximum_then("Desk [doc:d1], yacht [doc:hidden].", table_id=table_id))

        assert (result.generated_text, result.status) == ("Desk [doc:d1], yacht.", AgentRunStatus.PARTIAL)

    def test_a_revoked_document_withholds_the_answer(self, store, table_id):
        llm = maximum_then("The desk costs 99 [doc:d1].", table_id=table_id)
        change_before_the_answer(llm, lambda: setattr(store.sets["set-1"]["d1"], "users", ("bob",)))

        result = run(store=store, llm=llm)

        assert result.generated_text.startswith(WITHHELD)
        assert (result.status, "desk" in result.generated_text) == (AgentRunStatus.PARTIAL, False)

    def test_a_check_that_cannot_run_withholds_the_answer(self, store, table_id):
        llm = maximum_then("The desk costs 99 [doc:d1].", table_id=table_id)
        change_before_the_answer(llm, lambda: store.broken_sets.add("set-1"))

        result = run(store=store, llm=llm)

        assert (result.generated_text.startswith(WITHHELD), result.status) == (True, AgentRunStatus.PARTIAL)

    def test_a_check_that_crashes_withholds_the_answer(self, store, table_id, monkeypatch):
        def crash(self, **_):
            raise RuntimeError

        monkeypatch.setattr(LibraryTables, "sources_hold", crash)

        result = run(store=store, llm=maximum_then("The desk costs 99 [doc:d1].", table_id=table_id))

        assert (result.generated_text.startswith(WITHHELD), result.status) == (True, AgentRunStatus.PARTIAL)

    def test_an_answer_without_table_evidence_is_not_checked(self, store, monkeypatch):
        monkeypatch.setattr(LibraryTables, "sources_hold", lambda self, **_: pytest.fail("nothing to check"))

        result = run(store=store, llm=ScriptedLLM(says("I could not find it.")))

        assert result.generated_text == "I could not find it."

    def test_a_check_that_hangs_does_not_outlast_the_run_and_withholds_the_answer(self, store, table_id, monkeypatch):
        release = threading.Event()
        monkeypatch.setattr(LibraryTables, "sources_hold", lambda self, **_: release.wait(timeout=5))
        monkeypatch.setattr(
            RetrievalAgentRunner, "_deadline", lambda self, **_: CallDeadline.start(remaining_seconds=0.05)
        )
        threading.Timer(1, release.set).start()

        result = run(store=store, llm=maximum_then("The desk costs 99 [doc:d1].", table_id=table_id))

        assert (result.generated_text.startswith(WITHHELD), result.status) == (True, AgentRunStatus.PARTIAL)

    @pytest.mark.parametrize("cap", [{"max_tool_result_chars": 600}, {"max_synthesis_chars": 600}])
    def test_a_page_cut_by_the_loop_names_no_next_offset(self, store, table_id, cap: dict[str, int]):
        store.put("d1", grid(header=["Item", "Price"], rows=[["x" * 900, "10"]]), users=(CALLER,))
        llm = ScriptedLLM(asks(call("read_table_rows", arguments={"table_id": table_id})), says("Cut."))

        result = run(store=store, llm=llm, searcher=None, **cap)

        envelope = json.loads(llm.requests[1]["messages"][-1]["content"])
        assert envelope["reasons"] == ["output_limit"]
        assert not any("next_offset" in item for item in envelope["items"])
        assert result.status == AgentRunStatus.PARTIAL

    def test_a_library_over_the_bound_can_still_be_searched(self, store, monkeypatch):
        monkeypatch.setattr(library_population, "MAX_POPULATION_DOCUMENTS", 1)
        searches = asks(call("list_tables"), call("vector_search", arguments={"query": "desk"}))
        llm = ScriptedLLM(searches, says("Desk [doc:d9]."))
        searcher = FakeSearcher(hits={"index-1": [VectorHit(document_id="d9", text="desk", score=0.9)]})

        result = run(store=store, llm=llm, searcher=searcher)

        assert result.generated_text == "Desk [doc:d9]."
        assert [(step.tool, step.item_count) for step in result.trace] == [("list_tables", 0), ("vector_search", 1)]

    def test_an_added_document_does_not_withhold_the_answer(self, store, table_id):
        llm = maximum_then("The desk costs 99 [doc:d1].", table_id=table_id)
        added = grid(header=["Item", "Price"], rows=[["Boat", "500"]])
        change_before_the_answer(llm, lambda: store.put("d3", added, users=(CALLER,)))

        assert run(store=store, llm=llm).status == AgentRunStatus.SUCCESS

    def test_an_incomplete_table_result_makes_the_run_partial(self, store, table_id):
        store.put("d3", structured=False, users=(CALLER,))

        result = run(store=store, llm=maximum_then("The desk costs 99 [doc:d1].", table_id=table_id))

        assert (result.status, result.trace[0].incomplete) == (AgentRunStatus.PARTIAL, True)

    def test_a_failed_model_call_after_a_table_result_is_partial(self, store):
        llm = ScriptedLLM(asks(call("list_tables")), RuntimeError("model host down"))

        assert run(store=store, llm=llm).status == AgentRunStatus.PARTIAL

    def test_the_trace_and_the_log_hold_no_table_content(self, store, table_id, caplog):
        result = run(store=store, llm=maximum_then("The desk costs 99 [doc:d1].", table_id=table_id))

        for text in (repr(result.trace), caplog.text):
            assert not any(word in text for word in ("Desk", "Price", "d1.pdf"))
