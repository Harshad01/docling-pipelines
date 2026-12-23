# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for ``list_documents``, the kinds of ``describe_library``, and agent runs that use them."""

import asyncio
import json
import re
from pathlib import Path

import pytest

from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.retrieval.agent.agent_runner import RetrievalAgentRunner
from docpipe.core.retrieval.agent.agent_tool import AgentTool
from docpipe.core.retrieval.agent.baseline_tools import BaselineTools
from docpipe.core.retrieval.agent.prompt_host import PromptHost
from docpipe.core.retrieval.application.library_cards import GENERATED_NOTE
from docpipe.core.retrieval.domain.agent_run import AgentRunRequest, AgentRunResult, AgentRunStatus, VectorHit
from tests.unit.core.retrieval.agent.fake_llm import ScriptedLLM, asks, call, change_before_the_answer, limits, says
from tests.unit.core.retrieval.application.table_fakes import FakeTableStore, library, library_cards, table_source
from tests.unit.core.retrieval.vector_fakes import (
    CALLER,
    FakeResolver,
    FakeSearcher,
    derivative,
    fake_retriever,
    vector_store,
)

REQUEST = AgentRunRequest(owner=CALLER, document_library_id="lib-1", query="Which lease?", limit=3)

GUIDE = Path(__file__).resolve().parents[5] / "docs" / "guides" / "RETRIEVAL_TABLE_TOOLS_GUIDE.md"
WITHHELD = "Documents behind this answer changed"


@pytest.fixture
def store() -> FakeTableStore:
    store = FakeTableStore()
    store.put("d1", users=(CALLER,), card={"kind": "Lease", "title": "Clinic", "summary": "Rent is 900."})
    store.put("d2", users=(CALLER,), card={"kind": "Invoice"})
    store.put("hidden", users=("bob",), card={"kind": "Dismissal letter"})
    return store


def tools(
    store: FakeTableStore,
    *,
    with_cards: bool = True,
    resolver: FakeResolver | None = None,
    max_result_chars: int = 8_000,
) -> dict[str, AgentTool]:
    resolver = resolver or FakeResolver(derivative(vector_store(), protected=True))
    tables = library(store=store, resolver=resolver)
    cards = library_cards(store=store, tables=tables, max_result_chars=max_result_chars) if with_cards else None
    built = BaselineTools.build(
        retriever=fake_retriever(resolver=resolver), request=REQUEST, tables=tables, cards=cards
    )
    return {tool.name: tool for tool in built}


def run(
    *, store: FakeTableStore, llm: ScriptedLLM, searcher: FakeSearcher | None = None, **limit_overrides: int
) -> AgentRunResult:
    resolver = FakeResolver(derivative(vector_store(), protected=True))
    runner = RetrievalAgentRunner(
        llm=llm,
        retriever=fake_retriever(resolver=resolver, searcher=searcher),
        limits=limits(**limit_overrides),
        table_source=table_source(store=store, resolver=resolver),
        card_reader=store,
    )
    return asyncio.run(runner(REQUEST))


def list_then(answer: str) -> ScriptedLLM:
    return ScriptedLLM(asks(call("list_documents", arguments={"kind": "lease"})), says(answer))


class TestTools:
    @pytest.mark.parametrize("arguments", [{"kind": " "}, {"words": ""}, {"offset": -1}, {"library_id": "other"}])
    def test_arguments_the_tool_does_not_define_are_refused_before_any_read(self, store, arguments):
        outcome = tools(store)["list_documents"].run(raw_arguments=arguments, deadline=CallDeadline.start())

        assert outcome.error == "invalid_arguments"
        assert store.inventory_calls == []

    def test_describe_library_shows_the_kinds_next_to_the_curated_fields(self, store):
        outcome = tools(store)["describe_library"].run(raw_arguments={}, deadline=CallDeadline.start())

        document_set = outcome.items[1]
        assert {"purpose", "summary", "document_count"} <= document_set.keys()
        assert document_set["kinds"] == [{"kind": "Invoice", "documents": 1}, {"kind": "Lease", "documents": 1}]
        assert (outcome.incomplete, outcome.notes) == (False, (GENERATED_NOTE,))

    def test_kinds_leave_room_for_what_is_listed_after_the_sets(self):
        store, sets = FakeTableStore(), [f"set-{index}" for index in range(10)]
        for set_id in sets:
            for index in range(20):
                store.put(f"{set_id}-{index}", set_id=set_id, card={"kind": f"{index:02} {'x' * 70}"})
        resolver = FakeResolver(*(derivative(vector_store(), set_id=key) for key in sets))
        plain, with_kinds = (
            tools(store, resolver=resolver, with_cards=cards)["describe_library"].run(
                raw_arguments={}, deadline=CallDeadline.start()
            )
            for cards in (False, True)
        )

        free = 8_000 - len(plain.to_json())
        assert len(with_kinds.to_json()) < 8_000 - free // 3
        assert all(item["kinds"] and len(item["kinds"]) + item["kinds_left_out"] == 20 for item in with_kinds.items[1:])

    def test_kinds_are_left_out_when_the_other_fields_leave_no_room(self, store):
        offered = tools(store, max_result_chars=900)

        outcome = offered["describe_library"].run(raw_arguments={}, deadline=CallDeadline.start())

        assert "kinds" not in outcome.items[1] and outcome.items[1]["document_count"] == 2
        assert (outcome.reasons, outcome.notes) == (("output_limit",), ())

    def test_a_document_revoked_after_the_overview_is_not_listed(self, store):
        offered = tools(store)
        offered["describe_library"].run(raw_arguments={}, deadline=CallDeadline.start())
        store.sets["set-1"]["d1"].users = ("bob",)

        outcome = offered["list_documents"].run(raw_arguments={}, deadline=CallDeadline.start())

        assert [item["document_id"] for item in outcome.items if "document_id" in item] == ["d2"]

    def test_failed_card_reads_keep_the_counts(self, store):
        store.failing_sets.add("set-1")

        outcome = tools(store)["describe_library"].run(raw_arguments={}, deadline=CallDeadline.start())

        assert (outcome.items[1]["document_count"], outcome.items[1]["kinds"]) == (2, None)
        assert outcome.reasons == ("unavailable",)

    def test_a_store_without_cards_offers_neither_kinds_nor_the_list(self, store):
        offered = tools(store, with_cards=False)

        outcome = offered["describe_library"].run(raw_arguments={}, deadline=CallDeadline.start())

        assert "list_documents" not in offered and "list_tables" in offered
        assert "kinds" not in outcome.items[1]

    def test_the_guide_describes_exactly_the_arguments_of_the_tool(self, store):
        section = GUIDE.read_text(encoding="utf-8").split("### `list_documents`")[1].split("\n### ")[0]

        arguments = re.findall(r"^\| `([a-z_]+)` \|", section, re.MULTILINE)
        assert set(arguments) == set(tools(store)["list_documents"].parameters["properties"])

    def test_the_prompt_says_what_cards_are_for(self):
        prompt = PromptHost.system_prompt()

        assert "list_documents" in prompt and "they prove nothing" in prompt


class TestAgentRun:
    @pytest.mark.parametrize("citation", [" [doc:d1]", "【doc:d1】"])
    def test_a_citation_that_rests_on_a_card_only_is_removed(self, store, citation):
        result = run(store=store, llm=list_then(f"The rent is 900{citation}."))

        assert (result.generated_text, result.status) == ("The rent is 900.", AgentRunStatus.PARTIAL)

    def test_what_the_library_holds_can_be_answered_without_a_citation(self, store):
        llm = ScriptedLLM(asks(call("describe_library")), says("It holds one lease and one invoice."))

        result = run(store=store, llm=llm)

        assert (result.generated_text, result.status) == (
            "It holds one lease and one invoice.",
            AgentRunStatus.SUCCESS,
        )
        assert "Dismissal" not in json.dumps(llm.requests[1]["messages"])

    def test_a_card_followed_by_a_passage_keeps_the_citation(self, store):
        llm = ScriptedLLM(
            asks(call("list_documents")),
            asks(call("vector_search", arguments={"query": "rent of the clinic"})),
            says("The rent is 900 [doc:d1]."),
        )
        searcher = FakeSearcher(hits={"index-1": [VectorHit(document_id="d1", text="Rent: 900", score=0.9)]})

        result = run(store=store, llm=llm, searcher=searcher)

        assert (result.generated_text, result.status) == ("The rent is 900 [doc:d1].", AgentRunStatus.SUCCESS)

    def test_a_listed_document_that_is_revoked_withholds_the_answer(self, store):
        llm = list_then("There is one lease.")
        change_before_the_answer(llm, lambda: setattr(store.sets["set-1"]["d1"], "users", ("bob",)))

        result = run(store=store, llm=llm)

        assert result.generated_text.startswith(WITHHELD)
        assert result.status == AgentRunStatus.PARTIAL

    @pytest.mark.parametrize("first_call", ["describe_library", "list_documents"])
    def test_a_change_of_a_document_that_was_only_counted_does_not_matter(self, store, first_call):
        arguments = {"kind": "lease"} if first_call == "list_documents" else {}
        llm = ScriptedLLM(asks(call(first_call, arguments=arguments)), says("There is one lease."))
        change_before_the_answer(llm, lambda: store.sets["set-1"].pop("d2"))

        result = run(store=store, llm=llm)

        assert (result.generated_text, result.status) == ("There is one lease.", AgentRunStatus.SUCCESS)

    def test_a_page_cut_by_the_loop_names_no_next_offset(self, store):
        llm = ScriptedLLM(asks(call("list_documents")), says("Cut."))

        result = run(store=store, llm=llm, max_synthesis_chars=450)

        envelope = json.loads(llm.requests[1]["messages"][-1]["content"])
        assert envelope["reasons"] == ["output_limit"]
        assert not any("next_offset" in item for item in envelope["items"])
        assert result.status == AgentRunStatus.PARTIAL
