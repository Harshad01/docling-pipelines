# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The graph_evidence list and graph_coverage object a graph-arm response carries."""

from __future__ import annotations

import json

from docpipe.api.dto.retrieval_dto import GraphCoverageResponse, GraphFactResponse
from docpipe.core.retrieval.application.graph_delivery import build_graph_delivery
from docpipe.core.retrieval.application.graph_ledger import GraphCall
from tests.unit.core.operators.graph.domain.boundary_fixtures import make_fact


def _call(tool="get_facts", *reasons, graph_id="graph-1") -> GraphCall:
    return GraphCall(graph_id=graph_id, tool=tool, reasons=tuple(reasons))


def _build(*, init=(), calls=(), facts=(), delivery=(), max_chars=30000):
    return build_graph_delivery(
        initialization_reasons=init, calls=calls, facts=facts, delivery_reasons=delivery, max_chars=max_chars
    )


class TestCoverageAggregation:
    def test_no_call_and_no_failure_is_complete_with_empty_lists(self):
        delivery = _build()

        assert delivery.evidence == ()
        assert delivery.coverage == {"incomplete": False, "reasons": [], "calls": []}

    def test_a_failed_initialization_without_calls_reports_unavailable(self):
        delivery = _build(init=("unavailable",))

        assert delivery.coverage == {"incomplete": True, "reasons": ["unavailable"], "calls": []}

    def test_call_entries_keep_their_order_and_exact_keys(self):
        delivery = _build(calls=(_call("get_facts"), _call("find_path", "fanout_limit")))

        assert delivery.coverage["calls"] == [
            {"graph_id": "graph-1", "tool": "get_facts", "incomplete": False, "reasons": []},
            {"graph_id": "graph-1", "tool": "find_path", "incomplete": True, "reasons": ["fanout_limit"]},
        ]
        assert delivery.coverage["reasons"] == ["fanout_limit"]

    def test_top_level_reasons_are_the_union_in_first_occurrence_order(self):
        delivery = _build(
            init=("unavailable",),
            calls=(_call("find_path", "deadline", "unavailable"), _call("get_facts", "result_limit")),
            delivery=("source_unavailable", "deadline"),
        )

        assert delivery.coverage["reasons"] == ["unavailable", "deadline", "result_limit", "source_unavailable"]

    def test_a_later_complete_call_does_not_clear_an_earlier_incomplete_one(self):
        delivery = _build(calls=(_call("find_path", "candidate_limit"), _call("get_facts")))

        assert delivery.coverage["incomplete"] is True

    def test_a_delivery_reason_alone_makes_the_coverage_incomplete(self):
        delivery = _build(calls=(_call(),), delivery=("source_unavailable",))

        assert delivery.coverage["incomplete"] is True
        assert delivery.coverage["calls"][0]["incomplete"] is False

    def test_the_coverage_is_accepted_by_the_response_dto(self):
        delivery = _build(init=("unavailable",), calls=(_call("get_chunk_context", "result_limit"),))

        GraphCoverageResponse.model_validate(delivery.coverage)


class TestEvidenceList:
    def test_facts_become_public_dicts_the_dto_accepts_in_delivery_order(self):
        delivery = _build(facts=(make_fact(fact_id="fact-2"), make_fact(fact_id="fact-1")))

        assert [item["fact_id"] for item in delivery.evidence] == ["fact-2", "fact-1"]
        for item in delivery.evidence:
            GraphFactResponse.model_validate(item)

    def test_a_fact_is_listed_once_per_graph_handle(self):
        first = make_fact(fact_id="fact-1")

        delivery = _build(facts=(first, first, make_fact(fact_id="fact-1", graph_id="graph-other")))

        assert [(item["graph_id"], item["fact_id"]) for item in delivery.evidence] == [
            ("graph-1", "fact-1"),
            ("graph-other", "fact-1"),
        ]

    def test_the_list_is_cut_by_whole_facts_at_the_cap_and_says_output_limit(self):
        facts = tuple(make_fact(fact_id=f"fact-{index:02d}") for index in range(10))
        one = len(json.dumps(_build(facts=facts[:1]).evidence[0], separators=(",", ":")))

        delivery = _build(facts=facts, max_chars=one * 3 + 10)

        assert [item["fact_id"] for item in delivery.evidence] == ["fact-00", "fact-01", "fact-02"]
        assert delivery.coverage["reasons"] == ["output_limit"]
        assert delivery.coverage["incomplete"] is True
        assert all(item["evidence"] for item in delivery.evidence)

    def test_a_list_within_the_cap_adds_no_reason(self):
        delivery = _build(facts=(make_fact(fact_id="fact-1"),))

        assert delivery.coverage["reasons"] == []

    def test_the_delivered_facts_are_the_ones_the_list_kept(self):
        facts = tuple(make_fact(fact_id=f"fact-{index:02d}") for index in range(10))
        one = len(json.dumps(_build(facts=facts[:1]).evidence[0], separators=(",", ":")))

        delivery = _build(facts=facts, max_chars=one * 3 + 10)

        assert [fact.fact_id for fact in delivery.facts] == ["fact-00", "fact-01", "fact-02"]
        assert [item["fact_id"] for item in delivery.evidence] == [fact.fact_id for fact in delivery.facts]
