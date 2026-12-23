# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the vector retriever with a fake embedder and a fake store."""

from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.agent_run import VectorHit
from tests.unit.core.retrieval.vector_fakes import (
    CALLER,
    FakeEmbedder,
    FakeResolver,
    FakeSearcher,
    allowlist,
    connections,
    derivative,
    embedding,
    vector_store,
)


def retriever(*derivatives, searcher=None, embedder=None, models=None):
    searcher = searcher or FakeSearcher()
    embedder = embedder or FakeEmbedder()
    return (
        VectorRetriever(
            resolver=FakeResolver(*derivatives),
            connections=connections(),
            allowlist=allowlist(models=models),
            embedder=embedder,
            searchers={"opensearch": searcher},
        ),
        searcher,
        embedder,
    )


def search(subject, *, deadline=None, limit=5):
    return subject.search(
        library_id="lib", query="what?", limit=limit, caller=CALLER, deadline=deadline or CallDeadline.start()
    )


def hit(document_id: str, score: float) -> VectorHit:
    return VectorHit(document_id=document_id, text=f"text of {document_id}", score=score)


def test_hits_are_grouped_by_set_and_ordered_by_best_score_without_mixing_stores():
    subject, _, _ = retriever(
        derivative(vector_store(path="a"), set_id="set-a"),
        derivative(vector_store(path="b"), set_id="set-b"),
        searcher=FakeSearcher(hits={"a": [hit("d1", 0.4), hit("d2", 0.3)], "b": [hit("d3", 0.9)]}),
    )

    outcome = search(subject)

    assert [(result.document_set_id, [h.document_id for h in result.hits]) for result in outcome.results] == [
        ("set-b", ["d3"]),
        ("set-a", ["d1", "d2"]),
    ]
    assert not outcome.incomplete


def test_the_query_is_embedded_once_per_model_and_the_limit_and_caller_reach_the_store():
    subject, searcher, embedder = retriever(
        derivative(vector_store(path="a"), set_id="set-a"), derivative(vector_store(path="b"), set_id="set-b")
    )

    search(subject, limit=3)

    assert embedder.calls == [("litellm", "embed-1", "what?")]
    assert [(search_call[1], search_call[2]) for search_call in searcher.searches] == [(CALLER, 3), (CALLER, 3)]


def test_two_models_are_embedded_separately():
    subject, _, embedder = retriever(
        derivative(vector_store(path="a"), vector_store(path="b", spec=embedding(model_id="embed-2"))),
        models={"litellm": ["embed-1", "embed-2"]},
    )

    search(subject)

    assert [call[1] for call in embedder.calls] == ["embed-1", "embed-2"]


def test_a_failing_store_is_unavailable_and_the_others_still_answer():
    subject, _, _ = retriever(
        derivative(vector_store(path="bad"), set_id="set-bad"),
        derivative(vector_store(path="good"), set_id="set-good"),
        searcher=FakeSearcher(hits={"good": [hit("d1", 0.5)]}, failing=frozenset({"bad"})),
    )

    outcome = search(subject)

    assert [result.document_set_id for result in outcome.results] == ["set-good"]
    assert outcome.reasons == ("unavailable",)


def test_an_embedding_failure_makes_only_that_models_stores_unavailable():
    subject, searcher, _ = retriever(
        derivative(vector_store(path="a"), vector_store(path="b", spec=embedding(model_id="embed-2"))),
        embedder=FakeEmbedder(failing_models=frozenset({"embed-2"})),
        models={"litellm": ["embed-1", "embed-2"]},
    )

    outcome = search(subject)

    assert [call[0].index_name for call in searcher.searches] == ["a"]
    assert outcome.reasons == ("unavailable",)


def test_an_expired_deadline_searches_nothing_and_reports_the_deadline():
    subject, searcher, _ = retriever(derivative(vector_store()))
    expired = CallDeadline.start(remaining_seconds=0)

    outcome = search(subject, deadline=expired)

    assert (searcher.searches, outcome.results, outcome.reasons) == ([], (), ("deadline",))


def test_skipped_stores_are_reported_as_unavailable_with_their_notes():
    subject, _, _ = retriever(derivative(vector_store(provider="milvus")))

    outcome = search(subject)

    assert (outcome.results, outcome.reasons, outcome.notes) == ((), ("unavailable",), ("provider_unsupported",))


def test_the_remaining_time_is_passed_to_the_store():
    subject, searcher, _ = retriever(derivative(vector_store()))

    search(subject, deadline=CallDeadline.start(remaining_seconds=2))

    assert 0 < searcher.searches[0][3] <= 2
