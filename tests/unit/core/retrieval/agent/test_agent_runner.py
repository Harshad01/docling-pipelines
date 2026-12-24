# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the real run callback: the baseline loop over a fake model and a fake vector store."""

import asyncio
import time

from docpipe.core.retrieval.agent.agent_runner import RetrievalAgentRunner
from docpipe.core.retrieval.agent.extension import AgentExtension, ExtensionDelivery, ExtensionRun
from docpipe.core.retrieval.agent.prompt_host import PromptHost
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.agent_run import AgentRunRequest, AgentRunStatus, VectorHit
from tests.unit.core.retrieval.agent.fake_llm import FakeTool, ScriptedLLM, asks, call, limits, looks_then, says
from tests.unit.core.retrieval.fake_clock import FakeClock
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

REQUEST = AgentRunRequest(owner=CALLER, document_library_id="lib-1", query="Who supplies Northwind?", limit=2)


def hit(document_id: str, score: float, text: str | None = None) -> VectorHit:
    return VectorHit(document_id=document_id, text=text or f"text {document_id}", score=score)


class RescoringSearcher(FakeSearcher):
    """Gives the best passage a new score on every search, as a real index does when the query changes."""

    def __init__(self, *, first_scores: list[float], **kwargs) -> None:
        super().__init__(**kwargs)
        self._first_scores = iter(first_scores)

    def search(self, **kwargs):
        first_score = next(self._first_scores)
        return [
            VectorHit(h.document_id, h.text, first_score if h.document_id == "d1" else h.score)
            for h in super().search(**kwargs)
        ]


def runner(llm, *, derivatives=None, searcher=None, extension=None, clock=time.monotonic, **limit_overrides):
    retriever = VectorRetriever(
        resolver=FakeResolver(*(derivatives or [derivative(vector_store(), set_id="set-1")])),
        connections=connections(),
        allowlist=allowlist(),
        embedder=FakeEmbedder(),
        searchers={"opensearch": searcher or FakeSearcher(hits={"index-1": [hit("d1", 0.9), hit("d2", 0.5)]})},
    )
    return RetrievalAgentRunner(
        llm=llm, retriever=retriever, limits=limits(**limit_overrides), extension=extension, clock=clock
    )


def run(subject, request=REQUEST):
    return asyncio.run(subject(request))


def search_then(answer: str):
    return ScriptedLLM(asks(call("vector_search", arguments={"query": "supplier"})), says(answer))


class TestBaselineRun:
    def test_a_run_that_calls_no_tool_does_not_succeed(self):
        llm = ScriptedLLM(says("A guess."), says("The same guess."), says("I found nothing."))

        result = run(runner(llm))

        assert (result.generated_text, result.status) == ("I found nothing.", AgentRunStatus.PARTIAL)
        assert llm.requests[1]["messages"][-1]["content"] == PromptHost.tool_reminder()

    def test_a_cited_answer_over_retrieved_documents_succeeds_without_graph_fields(self):
        result = run(runner(search_then("Acme supplies it [doc:d1].")))

        assert (result.generated_text, result.status) == ("Acme supplies it [doc:d1].", AgentRunStatus.SUCCESS)
        assert [(r.document_set_id, [h.document_id for h in r.hits]) for r in result.results] == [
            ("set-1", ["d1", "d2"])
        ]
        assert (result.graph_evidence, result.graph_coverage) == (None, None)
        assert [(step.step, step.tool, step.item_count) for step in result.trace] == [(1, "vector_search", 2)]
        assert (result.budget.llm_calls, result.budget.tool_calls, result.budget.max_llm_calls) == (2, 1, 8)

    def test_an_invented_citation_is_removed_and_the_answer_is_partial(self):
        result = run(runner(search_then("Acme [doc:d1] and Globex [doc:d99].")))

        assert (result.generated_text, result.status) == ("Acme [doc:d1] and Globex.", AgentRunStatus.PARTIAL)

    def test_an_incomplete_search_makes_the_answer_partial(self):
        searcher = FakeSearcher(hits={"index-1": [hit("d1", 0.9)]}, failing=frozenset({"index-2"}))
        derivatives = [
            derivative(vector_store(path="index-1"), set_id="set-1"),
            derivative(vector_store(path="index-2"), set_id="set-2"),
        ]

        result = run(runner(search_then("Acme [doc:d1]."), derivatives=derivatives, searcher=searcher))

        assert (result.status, [r.document_set_id for r in result.results]) == (AgentRunStatus.PARTIAL, ["set-1"])
        assert result.trace[0].incomplete is True

    def test_the_budget_that_ends_exploration_makes_the_answer_partial(self):
        llm = ScriptedLLM(asks(call("vector_search", arguments={"query": "a"})), says("Best effort [doc:d1]."))

        result = run(runner(llm, max_llm_calls=2))

        assert (result.status, result.budget.llm_calls) == (AgentRunStatus.PARTIAL, 2)
        assert llm.requests[1]["tools"] == []

    def test_a_failed_model_call_after_retrieval_keeps_the_hits_and_is_partial(self):
        llm = ScriptedLLM(asks(call("vector_search", arguments={"query": "a"})), RuntimeError("model host down"))

        result = run(runner(llm))

        assert (result.generated_text, result.status) == (None, AgentRunStatus.PARTIAL)
        assert [r.document_set_id for r in result.results] == ["set-1"]

    def test_a_failed_model_call_with_nothing_retrieved_is_an_error(self):
        result = run(runner(ScriptedLLM(RuntimeError("model host down"))))

        assert (result.generated_text, result.results, result.status) == (None, [], AgentRunStatus.ERROR)
        assert result.budget.llm_calls == 1

    def test_repeated_searches_keep_each_passage_once_with_its_best_score_and_at_most_limit_per_set(self):
        llm = ScriptedLLM(
            asks(call("vector_search", arguments={"query": "a"}, call_id="1")),
            asks(call("vector_search", arguments={"query": "b"}, call_id="2")),
            says("Done [doc:d1]."),
        )
        searcher = RescoringSearcher(
            first_scores=[0.4, 0.8], hits={"index-1": [hit("d1", 0.4), hit("d2", 0.3), hit("d3", 0.2)]}
        )

        result = run(runner(llm, searcher=searcher))

        (only_set,) = result.results
        assert [(h.document_id, h.score) for h in only_set.hits] == [("d1", 0.8), ("d2", 0.3)]


class TestExtensionSeam:
    @staticmethod
    def extension(extra: FakeTool) -> AgentExtension:
        class Run(ExtensionRun):
            def tools(self, *, baseline):
                return [*baseline, extra.agent_tool]

        return AgentExtension(start_run=lambda request, deadline: Run(prompt_fragment="Extra tools exist."))

    def test_an_extension_adds_a_tool_and_a_prompt_fragment_to_the_baseline(self):
        extra = FakeTool("find_entities")
        llm = looks_then("Done.")

        run(runner(llm, extension=self.extension(extra)))

        request = llm.requests[0]
        assert [t["function"]["name"] for t in request["tools"]] == [
            "describe_library",
            "vector_search",
            "find_entities",
        ]
        assert request["messages"][0]["content"].endswith("Extra tools exist.")

    def test_an_extension_tool_is_traced_but_its_records_do_not_make_documents_citable(self):
        extra = FakeTool("get_facts")
        llm = ScriptedLLM(asks(call("get_facts")), says("Fact [doc:d1]."))

        result = run(runner(llm, extension=self.extension(extra)))

        assert [step.tool for step in result.trace] == ["get_facts"]
        assert (result.generated_text, result.status) == ("Fact.", AgentRunStatus.PARTIAL)
        assert result.results == []

    def test_both_arms_share_the_baseline_tools_and_prompt(self):
        baseline_llm, graph_llm = looks_then("Done."), looks_then("Done.")

        run(runner(baseline_llm))
        run(runner(graph_llm, extension=self.extension(FakeTool("find_entities"))))

        baseline, graph = baseline_llm.requests[0], graph_llm.requests[0]
        assert graph["tools"][:2] == baseline["tools"]
        assert graph["messages"][0]["content"].startswith(baseline["messages"][0]["content"])
        assert graph["messages"][1] == baseline["messages"][1]
        assert graph["kwargs"].keys() == baseline["kwargs"].keys()


class TestRunHooks:
    @staticmethod
    def extension(run: ExtensionRun) -> AgentExtension:
        return AgentExtension(start_run=lambda request, deadline: run)

    def test_the_run_is_closed_once_after_a_finished_run(self):
        closed = []

        class Run(ExtensionRun):
            def close(self):
                closed.append(True)

        run(runner(looks_then("Done."), extension=self.extension(Run())))

        assert closed == [True]

    def test_the_run_is_closed_when_the_loop_raises(self):
        closed = []

        class Run(ExtensionRun):
            def before_synthesis(self, *, records, seconds):
                raise RuntimeError("boom")

            def close(self):
                closed.append(True)

        llm = ScriptedLLM(asks(call("vector_search", arguments={"query": "a"})), says("x"), fallback=asks())
        try:
            run(runner(llm, max_llm_calls=2, extension=self.extension(Run())))
        except RuntimeError:
            pass

        assert closed == [True]

    def test_before_synthesis_false_skips_the_final_answer_call(self):
        class Run(ExtensionRun):
            def before_synthesis(self, *, records, seconds):
                return False

        llm = ScriptedLLM(asks(call("vector_search", arguments={"query": "a"})), says("Never asked."), fallback=asks())

        result = run(runner(llm, max_llm_calls=2, extension=self.extension(Run())))

        assert (result.generated_text, result.status) == (None, AgentRunStatus.PARTIAL)
        assert llm.calls == 1

    def test_finish_can_replace_the_answer_add_citable_chunks_and_set_the_graph_fields(self):
        class Run(ExtensionRun):
            def finish(self, *, answer, records, incomplete, seconds):
                return ExtensionDelivery(
                    answer="Summary [doc:g1] [chunk:g1:2] [chunk:g1:3].",
                    incomplete=True,
                    citable_document_ids=frozenset({"g1"}),
                    citable_chunks=frozenset({("g1", 2)}),
                    graph_evidence=[{"fact_id": "f"}],
                    graph_coverage={"incomplete": True, "reasons": ["source_unavailable"], "calls": []},
                )

        result = run(runner(looks_then("Original."), extension=self.extension(Run())))

        assert result.generated_text == "Summary [doc:g1] [chunk:g1:2]."
        assert result.status == AgentRunStatus.PARTIAL
        assert result.graph_evidence == [{"fact_id": "f"}]
        assert result.graph_coverage["reasons"] == ["source_unavailable"]

    def test_a_graph_only_answer_without_an_answer_text_is_partial_not_an_error(self):
        class Run(ExtensionRun):
            def finish(self, *, answer, records, incomplete, seconds):
                return ExtensionDelivery(
                    answer=None, incomplete=True, graph_evidence=[{"fact_id": "f"}], graph_coverage={"incomplete": True}
                )

        result = run(runner(looks_then("Original."), extension=self.extension(Run())))

        assert (result.generated_text, result.results, result.status) == (None, [], AgentRunStatus.PARTIAL)

    def test_the_extension_works_within_the_time_the_run_has_left_and_that_time_counts_in_the_budget(self):
        clock = FakeClock()
        given = {}

        class Run(ExtensionRun):
            def finish(self, *, answer, records, incomplete, seconds):
                given["finish"] = seconds
                clock.advance(seconds=1)
                return super().finish(answer=answer, records=records, incomplete=incomplete, seconds=seconds)

        def start_run(request, deadline):
            given["start"] = deadline
            clock.advance(seconds=2)
            return Run()

        result = run(
            runner(
                looks_then("Done."),
                extension=AgentExtension(start_run=start_run),
                clock=clock,
                max_elapsed_ms=4_000,
                synthesis_reserve_ms=1_000,
            )
        )

        assert given["start"].remaining() <= 4.0
        assert given["finish"] == 2.0
        assert result.budget.elapsed_ms == 3_000
