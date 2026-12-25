# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the baseline tools: ``describe_library`` and ``vector_search`` over a fake store."""

import json

import pytest

from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.retrieval.agent.baseline_tools import BaselineTools
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.agent_run import AgentRunRequest, VectorHit
from tests.unit.core.retrieval.vector_fakes import (
    CALLER,
    FakeEmbedder,
    FakeResolver,
    FakeSearcher,
    allowlist,
    connections,
    derivative,
    vector_store,
)

REQUEST = AgentRunRequest(owner=CALLER, document_library_id="lib-1", query="q", limit=3)


def build(*derivatives, searcher=None):
    retriever = VectorRetriever(
        resolver=FakeResolver(*derivatives),
        connections=connections(),
        allowlist=allowlist(),
        embedder=FakeEmbedder(),
        searchers={"opensearch": searcher or FakeSearcher()},
    )
    return {tool.name: tool for tool in BaselineTools.build(retriever=retriever, request=REQUEST)}


def hit(document_id: str, score: float = 0.5) -> VectorHit:
    return VectorHit(document_id=document_id, text=f"text {document_id}", score=score)


def test_the_baseline_offers_exactly_two_tools_and_no_sql_tool():
    assert sorted(build(derivative(vector_store()))) == ["describe_library", "vector_search"]


def test_the_schemas_are_strict_objects_without_a_title():
    tools = build(derivative(vector_store()))

    describe = tools["describe_library"].as_schema()["function"]["parameters"]
    search = tools["vector_search"].as_schema()["function"]["parameters"]
    assert describe["additionalProperties"] is False and describe["properties"] == {}
    assert search["required"] == ["query"] and "title" not in search


def test_vector_search_returns_flat_hit_items_with_their_set():
    searcher = FakeSearcher(hits={"index-1": [hit("d1", 0.9), hit("d2", 0.4)]})
    tools = build(derivative(vector_store(), set_id="set-9"), searcher=searcher)

    outcome = tools["vector_search"].run(raw_arguments={"query": "what"}, deadline=CallDeadline.start())

    assert outcome.items == [
        {"document_set_id": "set-9", "document_id": "d1", "text": "text d1", "score": 0.9},
        {"document_set_id": "set-9", "document_id": "d2", "text": "text d2", "score": 0.4},
    ]
    assert outcome.incomplete is False


def test_a_passage_names_its_document_when_the_store_does():
    named = VectorHit(document_id="d1", text="Revenue: 5", score=0.9, document_name="acme_q4.pdf")
    tools = build(derivative(vector_store()), searcher=FakeSearcher(hits={"index-1": [named, hit("d2", 0.4)]}))

    outcome = tools["vector_search"].run(raw_arguments={"query": "revenue"}, deadline=CallDeadline.start())

    assert [item.get("document_name") for item in outcome.items] == ["acme_q4.pdf", None]
    assert "document_name" not in outcome.items[1]


def test_a_very_long_document_name_is_cut():
    named = VectorHit(document_id="d1", text="Revenue: 5", score=0.9, document_name="n" * 219)
    tools = build(derivative(vector_store()), searcher=FakeSearcher(hits={"index-1": [named]}))

    outcome = tools["vector_search"].run(raw_arguments={"query": "revenue"}, deadline=CallDeadline.start())

    assert outcome.items[0]["document_name"] == "n" * 100


def test_the_request_limit_is_the_default_and_the_ceiling_of_the_per_store_limit():
    searcher = FakeSearcher()
    tools = build(derivative(vector_store()), searcher=searcher)

    tools["vector_search"].run(raw_arguments={"query": "a"}, deadline=CallDeadline.start())
    tools["vector_search"].run(raw_arguments={"query": "a", "limit": 2}, deadline=CallDeadline.start())
    tools["vector_search"].run(raw_arguments={"query": "a", "limit": 50}, deadline=CallDeadline.start())

    assert [search[2] for search in searcher.searches] == [3, 2, 3]


def test_the_search_runs_for_the_requesting_user():
    searcher = FakeSearcher()
    tools = build(derivative(vector_store(), protected=True), searcher=searcher)

    tools["vector_search"].run(raw_arguments={"query": "a"}, deadline=CallDeadline.start())

    assert searcher.searches[0][1] == CALLER
    assert searcher.searches[0][0].acl_field == "allowed_users"


@pytest.mark.parametrize(
    "arguments", [{}, {"query": ""}, {"query": "   "}, {"query": 3}, {"query": "a", "limit": 0}, {"query": "a", "x": 1}]
)
def test_bad_arguments_are_refused_before_any_search(arguments):
    searcher = FakeSearcher()
    tools = build(derivative(vector_store()), searcher=searcher)

    outcome = tools["vector_search"].run(raw_arguments=arguments, deadline=CallDeadline.start())

    assert (outcome.error, searcher.searches) == ("invalid_arguments", [])


def test_describe_library_lists_sets_without_naming_a_store():
    store = vector_store(path="secret-index-name")
    described = derivative(store, set_id="set-1")
    unreachable = derivative(vector_store(provider="milvus"), set_id="set-2")
    tools = build(described, unreachable)

    outcome = tools["describe_library"].run(raw_arguments={}, deadline=CallDeadline.start())

    assert [(item["document_set_id"], item["vector_search"]) for item in outcome.items] == [
        ("set-1", "available"),
        ("set-2", "unavailable"),
    ]
    assert (outcome.incomplete, outcome.reasons, outcome.notes) == (True, ("unavailable",), ("provider_unsupported",))
    text = json.dumps(list(outcome.items))
    assert "secret-index-name" not in text and "search.internal" not in text


def test_describe_library_of_a_fully_searchable_library_is_complete():
    outcome = build(derivative(vector_store()))["describe_library"].run(raw_arguments={}, deadline=CallDeadline.start())

    assert (outcome.incomplete, outcome.reasons, outcome.notes) == (False, (), ())
