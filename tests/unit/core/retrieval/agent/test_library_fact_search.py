# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""One `vector_search` that returns passages and graph facts, seen by the model and in the response."""

import asyncio
import json
from dataclasses import replace

import pytest

from docpipe.api.dto.retrieval_dto import GraphCoverageResponse
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ReadEnvelope
from docpipe.core.retrieval.agent.agent_runner import RetrievalAgentRunner
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.agent_run import AgentRunRequest, AgentRunStatus, VectorHit
from tests.unit.core.retrieval.agent.fake_llm import ScriptedLLM, asks, call, limits, says
from tests.unit.core.retrieval.application.graph_run_fakes import LIBRARY, GraphWorld
from tests.unit.core.retrieval.vector_fakes import (
    FakeEmbedder,
    FakeResolver,
    FakeSearcher,
    allowlist,
    connections,
    derivative,
    vector_store,
)

QUESTION = "Who supplies Northwind?"
PASSAGE = VectorHit(document_id="doc-passage", text="A passage.", score=0.9)


def world_with(*fact_ids: str, statement: str | None = None) -> GraphWorld:
    """A graph that finds these facts and still holds them when they are checked before delivery."""
    world = GraphWorld()
    facts = tuple(world.fact(fact_id=fact_id) for fact_id in fact_ids)
    if statement is not None:
        facts = tuple(replace(fact, statement=statement) for fact in facts)
    answer_with(world, *facts)
    return world


def answer_with(world: GraphWorld, *facts) -> None:
    for method in ("search_facts", "get_facts"):
        world.reader.responses[method] = ReadEnvelope(items=facts, incomplete=False)


def ask(
    *,
    world: GraphWorld | None,
    answer: str = "Done.",
    hits=(PASSAGE,),
    failing: frozenset[str] = frozenset(),
    arguments: dict | None = None,
    limit: int = 10,
    protected: bool = False,
):
    """Ask one question that needs one search. Return the result, what the model saw, the searcher and the requests."""
    llm = ScriptedLLM(
        asks(call("vector_search", arguments=arguments or {"query": QUESTION}, call_id="1")), says(answer)
    )
    searcher = FakeSearcher(hits={"index-1": list(hits)}, failing=failing)
    retriever = VectorRetriever(
        resolver=FakeResolver(derivative(vector_store(), set_id="set-open", protected=protected)),
        connections=connections(),
        allowlist=allowlist(),
        embedder=FakeEmbedder(),
        searchers={"opensearch": searcher},
    )
    runner = RetrievalAgentRunner(
        llm=llm, retriever=retriever, limits=limits(), extension=world.extension() if world else None
    )
    request = AgentRunRequest(owner="caller-1", document_library_id=LIBRARY, query=QUESTION, limit=limit)
    result = asyncio.run(runner(request))
    seen = json.loads(llm.requests[1]["messages"][-1]["content"])
    return result, seen, searcher, llm.requests


def test_a_search_returns_passages_first_and_then_facts():
    world = world_with("fact-1")

    result, seen, _, requests = ask(world=world, answer="Acme does [doc:doc-open], see [doc:doc-passage].")

    passage, found = seen["items"]
    assert passage["document_id"] == "doc-passage"
    assert found["fact"]["fact_id"] == "fact-1"
    assert found["fact"]["evidence"][0]["quote"]
    assert "source_text" not in json.dumps(found)
    assert "diagnostics" not in found["fact"]
    assert not seen["incomplete"]
    assert result.status == AgentRunStatus.SUCCESS
    assert result.generated_text == "Acme does [doc:doc-open], see [doc:doc-passage]."
    assert [hit.document_id for hit in result.results[0].hits] == ["doc-passage"]
    assert [fact["fact_id"] for fact in result.graph_evidence] == ["fact-1"]
    GraphCoverageResponse.model_validate(result.graph_coverage)
    assert [entry["tool"] for entry in result.graph_coverage["calls"]] == ["search_facts"]
    (tool,) = [tool for tool in requests[0]["tools"] if tool["function"]["name"] == "vector_search"]
    assert "facts of the graphs" in tool["function"]["description"]


def test_a_library_without_a_graph_gets_passages_only():
    _, seen, _, requests = ask(world=None)

    assert [item["document_id"] for item in seen["items"]] == ["doc-passage"]
    assert "facts of the graphs" not in json.dumps(requests[0]["tools"])


def test_no_matching_fact_leaves_the_result_complete():
    result, seen, _, _ = ask(world=world_with())

    assert len(seen["items"]) == 1
    assert not seen["incomplete"]
    assert result.status == AgentRunStatus.SUCCESS


def test_a_failing_graph_keeps_the_passages():
    world = GraphWorld()
    world.reader.errors["search_facts"] = RuntimeError("bolt://private-host")

    result, seen, _, _ = ask(world=world)

    assert [item["document_id"] for item in seen["items"]] == ["doc-passage"]
    assert (seen["incomplete"], seen["reasons"]) == (True, ["unavailable"])
    assert result.status == AgentRunStatus.PARTIAL
    assert result.graph_coverage["reasons"] == ["unavailable"]
    assert "private-host" not in json.dumps(seen)


def test_a_failing_passage_store_keeps_the_facts():
    world = world_with("fact-1")

    _, seen, _, _ = ask(world=world, failing=frozenset({"index-1"}))

    assert [item["fact"]["fact_id"] for item in seen["items"]] == ["fact-1"]
    assert seen["incomplete"]


def test_a_protected_set_without_a_filtering_store_still_gives_facts(monkeypatch):
    monkeypatch.setattr(FakeSearcher, "supports_acl_filter", False)

    _, seen, searcher, _ = ask(
        world=world_with("fact-1"), protected=True, arguments={"query": QUESTION, "document_id": "doc-open"}
    )

    assert [item["fact"]["fact_id"] for item in seen["items"]] == ["fact-1"]
    assert seen["incomplete"]
    assert searcher.document_ids == []


def test_the_facts_get_half_of_the_time_that_is_left():
    world = world_with()

    ask(world=world)

    (read,) = world.reader.reads(method="search_facts")
    assert read["deadline"].remaining() <= CallDeadline.start().remaining() / 2


def test_long_passages_and_facts_share_the_result():
    world = world_with(*(f"fact-{i}" for i in range(6)), statement="é" * 60)
    hits = [VectorHit(document_id=f"doc-{i}", text="x" * 1_500, score=1 - i / 10) for i in range(8)]

    result, seen, _, _ = ask(world=world, hits=hits)

    passages = [item for item in seen["items"] if "fact" not in item]
    found = [item for item in seen["items"] if "fact" in item]
    assert [item["document_id"] for item in passages] == ["doc-0", "doc-1", "doc-2", "doc-3"][: len(passages)]
    assert len(passages) >= 3
    assert found
    assert len(json.dumps(found)) <= 2_000
    assert len(json.dumps(seen)) <= 8_000
    assert seen["reasons"] == ["output_limit"]
    assert len(result.graph_evidence) == len(found)


def test_a_fact_that_is_too_long_makes_room_for_the_next():
    world = GraphWorld()
    long = replace(world.fact(fact_id="long"), statement="x" * 3_000)
    answer_with(world, long, world.fact(fact_id="next"))

    result, seen, _, _ = ask(world=world)

    assert [item["fact"]["fact_id"] for item in seen["items"] if "fact" in item] == ["next"]
    assert [fact["fact_id"] for fact in result.graph_evidence] == ["next"]
    assert not seen["incomplete"]


def test_the_document_limit_reaches_both_searches():
    world = world_with()

    _, _, searcher, _ = ask(world=world, arguments={"query": QUESTION, "document_id": "doc-open"})

    assert searcher.document_ids == ["doc-open"]
    assert [read["document_id"] for read in world.reader.reads(method="search_facts")] == ["doc-open"]


@pytest.mark.parametrize("document_id", ["", "  ", "x" * 257, 7])
def test_a_bad_document_id_searches_nothing(document_id):
    world = world_with()

    _, seen, searcher, _ = ask(world=world, arguments={"query": QUESTION, "document_id": document_id})

    assert seen == {"error": "invalid_arguments"}
    assert searcher.document_ids == []
    assert world.reader.reads(method="search_facts") == []


def test_a_document_that_was_revoked_after_the_search_cannot_be_cited():
    world = world_with("fact-1")
    # The check before delivery reads the fact again and does not find it.
    world.reader.responses["get_facts"] = ReadEnvelope(items=(), incomplete=True, reasons=("unavailable",))

    result, _, _, _ = ask(world=world, answer="Acme does [doc:doc-open].")

    assert "doc-open" not in result.generated_text
    assert result.graph_evidence == []
    assert result.status == AgentRunStatus.PARTIAL


def test_a_set_that_left_the_library_gives_no_facts():
    world = world_with("fact-1")
    world.resolver.derivatives.clear()

    result = world.executor.search_facts(
        graph_id=world.handle, query=QUESTION, document_id=None, deadline=CallDeadline.start()
    )

    assert (result.items, result.reasons) == ((), ("unavailable",))
    assert world.reader.reads(method="search_facts") == []
