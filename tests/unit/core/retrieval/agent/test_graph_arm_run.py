# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""End-to-end runs of the graph arm and the baseline arm over a scripted model and fake ports."""

from __future__ import annotations

import asyncio
import json
import re

import pytest

from docpipe.api.dto.retrieval_dto import GraphCoverageResponse, GraphFactResponse
from docpipe.core.operators.graph.domain.read_contract import ReadEnvelope
from docpipe.core.retrieval.agent.agent_runner import RetrievalAgentRunner
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.agent_run import AgentRunRequest, AgentRunStatus
from tests.unit.core.retrieval.agent.fake_llm import ScriptedLLM, asks, call, limits, says
from tests.unit.core.retrieval.application.graph_run_fakes import (
    LIBRARY,
    FakeOpener,
    GraphWorld,
    graph_store,
)
from tests.unit.core.retrieval.application.graph_run_fakes import derivative as graph_derivative
from tests.unit.core.retrieval.vector_fakes import (
    FakeEmbedder,
    FakeResolver,
    FakeSearcher,
    allowlist,
    connections,
    derivative,
    vector_store,
)

OWNER = "caller-1"
REQUEST = AgentRunRequest(owner=OWNER, document_library_id=LIBRARY, query="Who supplies Northwind?", limit=2)
GRAPH_WORDS = ("graph", "find_entities", "get_facts", "get_chunk_context", "expand_entity", "find_path")


class HandleAwareLLM(ScriptedLLM):
    """Replaces the placeholder GRAPH in the arguments of a scripted call with the handle describe_library listed."""

    def chat_with_tools(self, *, messages, tools, **kwargs):
        reply = super().chat_with_tools(messages=messages, tools=tools, **kwargs)
        match = re.search(r'\\"?"?graph_id\\?"?: \\?"(graph-[0-9a-f]+)', json.dumps(messages))
        if match and reply.tool_calls:
            calls = tuple(
                type(tool_call)(
                    id=tool_call.id, name=tool_call.name, arguments=tool_call.arguments.replace("GRAPH", match.group(1))
                )
                for tool_call in reply.tool_calls
            )
            return type(reply)(
                content=reply.content,
                tool_calls=calls,
                input_tokens=reply.input_tokens,
                output_tokens=reply.output_tokens,
            )
        return reply


def derivative_with_graph(*, set_id: str, connection: str):
    return graph_derivative(set_id, graph_store(connection=connection))


def runner(llm, *, extension=None) -> RetrievalAgentRunner:
    retriever = VectorRetriever(
        resolver=FakeResolver(derivative(vector_store(), set_id="set-open")),
        connections=connections(),
        allowlist=allowlist(),
        embedder=FakeEmbedder(),
        searchers={"opensearch": FakeSearcher(hits={"index-1": []})},
    )
    return RetrievalAgentRunner(llm=llm, retriever=retriever, limits=limits(), extension=extension)


def run(subject):
    return asyncio.run(subject(REQUEST))


def get_facts_script(*, answer: str):
    return HandleAwareLLM(
        asks(call("describe_library", call_id="1")),
        asks(call("get_facts", arguments={"graph_id": "GRAPH", "document_id": "doc-open"}, call_id="2")),
        says(answer),
    )


def world_with_fact(*, backend: str = "neo4j", document_id: str = "doc-open") -> GraphWorld:
    world = GraphWorld(backend=backend)
    world.reader.responses["get_facts"] = ReadEnvelope(
        items=(world.fact(fact_id="fact-1", document_id=document_id),), incomplete=False
    )
    return world


@pytest.mark.parametrize("backend", ["neo4j", "file"])
class TestGraphArm:
    def test_a_graph_answer_carries_typed_evidence_and_complete_coverage(self, backend):
        world = world_with_fact(backend=backend)
        llm = get_facts_script(answer="Acme supplies Northwind [doc:doc-open] [chunk:doc-open:0].")

        result = run(runner(llm, extension=world.extension()))

        assert result.status == AgentRunStatus.SUCCESS
        assert result.generated_text == "Acme supplies Northwind [doc:doc-open] [chunk:doc-open:0]."
        (fact,) = result.graph_evidence
        GraphFactResponse.model_validate(fact)
        assert (fact["fact_id"], fact["evidence"][0]["chunk_sequence_number"]) == ("fact-1", 0)
        assert result.graph_coverage == {
            "incomplete": False,
            "reasons": [],
            "calls": [{"graph_id": fact["graph_id"], "tool": "get_facts", "incomplete": False, "reasons": []}],
        }
        assert [step.tool for step in result.trace] == ["describe_library", "get_facts"]

    def test_the_model_sees_the_graph_tools_the_fragment_and_a_handle_without_connection_values(self, backend):
        world = world_with_fact(backend=backend)
        llm = get_facts_script(answer="Done.")

        run(runner(llm, extension=world.extension()))

        first = llm.requests[0]
        assert [tool["function"]["name"] for tool in first["tools"]][2:] == [
            "find_entities",
            "expand_entity",
            "find_path",
            "get_facts",
            "get_chunk_context",
        ]
        assert "get_chunk_context" in first["messages"][0]["content"]
        seen = json.dumps(llm.requests[1]["messages"])
        assert "graph-" in seen
        for private in ("private-host", "secret-value", "/private/path", "bolt://", "kb"):
            assert private not in seen

    def test_invented_citations_are_removed_and_make_the_answer_partial(self, backend):
        world = world_with_fact(backend=backend)
        llm = get_facts_script(answer="Acme [doc:doc-open] [chunk:doc-open:9] [doc:invented] [chunk:doc-open:0].")

        result = run(runner(llm, extension=world.extension()))

        assert result.generated_text == "Acme [doc:doc-open] [chunk:doc-open:0]."
        assert result.status == AgentRunStatus.PARTIAL

    def test_a_run_without_a_graph_call_still_reports_empty_evidence_and_complete_coverage(self, backend):
        world = GraphWorld(backend=backend)

        result = run(runner(ScriptedLLM(says("Plain answer.")), extension=world.extension()))

        assert (result.graph_evidence, result.graph_coverage) == (
            [],
            {"incomplete": False, "reasons": [], "calls": []},
        )
        assert result.status == AgentRunStatus.SUCCESS

    def test_a_target_that_cannot_be_opened_gets_no_tools_and_reports_unavailable(self, backend):
        world = GraphWorld(backend=backend)
        llm = ScriptedLLM(says("Plain answer."))

        result = run(
            runner(llm, extension=world.extension(opener=FakeOpener(error=RuntimeError("bolt://private-host"))))
        )

        assert [tool["function"]["name"] for tool in llm.requests[0]["tools"]] == ["describe_library", "vector_search"]
        assert "get_facts" not in llm.requests[0]["messages"][0]["content"]
        assert result.graph_evidence == []
        assert result.graph_coverage == {"incomplete": True, "reasons": ["unavailable"], "calls": []}
        assert result.status == AgentRunStatus.PARTIAL
        assert "private-host" not in json.dumps(result.graph_coverage)

    def test_the_readers_are_closed_after_the_run(self, backend):
        world = world_with_fact(backend=backend)

        run(runner(get_facts_script(answer="Done."), extension=world.extension()))

        assert world.reader.closed


class TestPartialAvailability:
    def test_an_unmapped_target_has_no_handle_and_describe_library_says_so(self):
        world = GraphWorld()
        world.resolver.derivatives.append(derivative_with_graph(set_id="set-x", connection="not-configured"))
        world.store.add(set_id="set-x", document_id="doc-x", document=world.store.sets["set-open"]["doc-open"])
        llm = HandleAwareLLM(asks(call("describe_library", call_id="1")), says("Done."))

        result = run(runner(llm, extension=world.extension()))

        described = json.loads(llm.requests[1]["messages"][-1]["content"])
        assert len([item for item in described["items"] if "graph_id" in item]) == 1
        assert (described["incomplete"], described["reasons"]) == (True, ["unavailable"])
        assert result.graph_coverage["reasons"] == ["unavailable"]
        assert result.status == AgentRunStatus.PARTIAL
        assert "not-configured" not in json.dumps(llm.requests[1]["messages"]) + json.dumps(result.graph_coverage)


class TestRevocationAfterDelivery:
    @staticmethod
    def _revoke(world: GraphWorld) -> None:
        world.store.sets["set-prot"]["doc-prot"].users = ("someone-else",)

    def test_a_revocation_after_synthesis_drops_the_fact_and_the_generated_answer(self):
        world = world_with_fact(document_id="doc-prot")
        llm = HandleAwareLLM(
            asks(call("describe_library", call_id="1")),
            asks(call("get_facts", arguments={"graph_id": "GRAPH", "document_id": "doc-prot"}, call_id="2")),
            says(None),
            says("Acme supplies Northwind [doc:doc-prot]."),
        )
        llm.on_call = lambda: self._revoke(world) if llm.calls == 4 else None

        result = run(runner(llm, extension=world.extension()))

        assert llm.calls == 4
        assert result.graph_evidence == []
        assert "Acme supplies Northwind [doc:doc-prot]" not in (result.generated_text or "")
        assert "no longer available" in result.generated_text
        assert result.status == AgentRunStatus.PARTIAL
        assert result.graph_coverage["incomplete"] is True
        assert "source_unavailable" in result.graph_coverage["reasons"]
        GraphCoverageResponse.model_validate(result.graph_coverage)

    def test_a_revocation_before_synthesis_skips_the_answer_call(self):
        world = world_with_fact(document_id="doc-prot")
        llm = HandleAwareLLM(
            asks(call("describe_library", call_id="1")),
            asks(call("get_facts", arguments={"graph_id": "GRAPH", "document_id": "doc-prot"}, call_id="2")),
            says(None),
            says("Never asked."),
        )
        llm.on_call = lambda: self._revoke(world) if llm.calls == 3 else None

        result = run(runner(llm, extension=world.extension()))

        assert llm.calls == 3
        assert result.graph_evidence == []
        assert result.status == AgentRunStatus.PARTIAL
        assert "Never asked" not in (result.generated_text or "")

    def test_remaining_facts_are_summarized_with_their_own_citations(self):
        world = GraphWorld()
        world.reader.responses["get_facts"] = ReadEnvelope(
            items=(world.fact(fact_id="fact-open"), world.fact(fact_id="fact-prot", document_id="doc-prot")),
            incomplete=False,
        )
        llm = HandleAwareLLM(
            asks(call("describe_library", call_id="1")),
            asks(call("get_facts", arguments={"graph_id": "GRAPH", "document_id": "x"}, call_id="2")),
            says(None),
            says("Both [doc:doc-open] [doc:doc-prot]."),
        )
        llm.on_call = lambda: self._revoke(world) if llm.calls == 4 else None

        result = run(runner(llm, extension=world.extension()))

        assert [fact["fact_id"] for fact in result.graph_evidence] == ["fact-open"]
        assert "[doc:doc-open]" in result.generated_text
        assert "doc-prot" not in result.generated_text


class TestBaselineArm:
    def test_the_baseline_arm_shows_no_graph_tool_prompt_or_response_field(self):
        llm = ScriptedLLM(says("Plain answer."))

        result = run(runner(llm))

        request = llm.requests[0]
        assert [tool["function"]["name"] for tool in request["tools"]] == ["describe_library", "vector_search"]
        assert not any(word in request["messages"][0]["content"].lower() for word in GRAPH_WORDS)
        assert (result.graph_evidence, result.graph_coverage) == (None, None)

    def test_the_graph_arm_adds_only_the_graph_tools_and_fragment_to_the_baseline_request(self):
        baseline_llm, graph_llm = ScriptedLLM(says("Done.")), ScriptedLLM(says("Done."))

        run(runner(baseline_llm))
        run(runner(graph_llm, extension=GraphWorld().extension()))

        baseline, graph = baseline_llm.requests[0], graph_llm.requests[0]
        assert graph["tools"][:2] == baseline["tools"]
        assert graph["messages"][0]["content"].startswith(baseline["messages"][0]["content"])
        assert graph["messages"][1] == baseline["messages"][1]
