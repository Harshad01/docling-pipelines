# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The public graph fields of the agent response: exact shapes, nullable values and coverage rules."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from pydantic import ValidationError

from docpipe.api.dto.retrieval_agent_mapper import RetrievalAgentMapper
from docpipe.api.dto.retrieval_dto import (
    AgentAdditionalInfoResponse,
    AgentBudgetResponse,
    AgentSearchResponse,
    GraphChunkItemResponse,
    GraphCoverageResponse,
    GraphFactResponse,
    GraphPathItemResponse,
    VectorResultResponse,
)
from docpipe.core.operators.graph.domain.read_contract import ChunkItem, PathItem, PathStep
from docpipe.core.retrieval.application.evidence_assembly import graph_fact_to_public_dict, path_item_to_public_dict
from docpipe.core.retrieval.application.graph_payloads import chunk_item_to_dict
from tests.unit.core.operators.graph.domain.boundary_fixtures import make_evidence, make_fact

DESIGN_FIXTURE_FACT: dict[str, Any] = {
    "graph_id": "graph-target",
    "fact_id": "fact-accepted",
    "document_id": "document-open",
    "statement": "Acme supplies Northwind.",
    "predicate": "supplies",
    "roles": [
        {"role": "supplier", "entity_id": "entity-supplier"},
        {"role": "buyer", "entity_id": "entity-buyer"},
    ],
    "attributes_json": (
        '{"literals":{},"time":null,"diagnostics":{"rejected_roles":[],"value_checks":[],"conflicting_proposals":[]}}'
    ),
    "anchor_kind": "entity",
    "anchor_id": "entity-supplier",
    "sources": ["open_llm"],
    "evidence": [
        {
            "document_id": "document-open",
            "chunk_sequence_number": 0,
            "quote": "Acme supplies Northwind.",
            "quote_start": 0,
            "quote_end": 24,
            "source_refs": [],
            "pages": None,
            "source_text": "Acme supplies Northwind.",
            "document_name": None,
            "document_location": None,
        }
    ],
}
DESIGN_FIXTURE_COVERAGE: dict[str, Any] = {
    "incomplete": True,
    "reasons": ["fanout_limit"],
    "calls": [
        {"graph_id": "graph-target", "tool": "get_facts", "incomplete": False, "reasons": []},
        {"graph_id": "graph-target", "tool": "find_path", "incomplete": True, "reasons": ["fanout_limit"]},
    ],
}
BUDGET = AgentBudgetResponse(
    llm_calls=1,
    max_llm_calls=8,
    tool_calls=1,
    max_tool_calls=12,
    input_tokens=1,
    output_tokens=1,
    elapsed_ms=1,
    max_elapsed_ms=120000,
)


def _info(*, evidence: list[dict[str, Any]], coverage: dict[str, Any]) -> AgentAdditionalInfoResponse:
    return AgentAdditionalInfoResponse(
        agent_trace=[], agent_budget=BUDGET, graph_evidence=evidence, graph_coverage=coverage
    )


def _fixture_fact(**changes: Any) -> dict[str, Any]:
    return {**copy.deepcopy(DESIGN_FIXTURE_FACT), **changes}


class TestFixtureRoundTrip:
    def test_the_graph_only_partial_fixture_serializes_exactly(self):
        info = _info(evidence=[DESIGN_FIXTURE_FACT], coverage=DESIGN_FIXTURE_COVERAGE)

        body = info.model_dump(mode="json")

        assert body["graph_evidence"] == [DESIGN_FIXTURE_FACT]
        assert body["graph_coverage"] == DESIGN_FIXTURE_COVERAGE

    def test_a_graph_only_response_is_partial_with_no_results(self):
        response = AgentSearchResponse(
            request_id="q-1",
            generated_text=None,
            results=[],
            status="partial",
            execution_time=5,
            additional_info=_info(evidence=[DESIGN_FIXTURE_FACT], coverage=DESIGN_FIXTURE_COVERAGE),
        )

        assert response.results == []
        assert response.additional_info.graph_evidence[0].fact_id == "fact-accepted"

    def test_complete_empty_coverage_and_failed_initialization_coverage_are_valid(self):
        _info(evidence=[], coverage={"incomplete": False, "reasons": [], "calls": []})
        _info(evidence=[], coverage={"incomplete": True, "reasons": ["unavailable"], "calls": []})

    def test_several_evidence_entries_keep_their_own_pages_and_offsets(self):
        second = {
            **DESIGN_FIXTURE_FACT["evidence"][0],
            "chunk_sequence_number": 4,
            "pages": [2, 3],
            "quote_start": None,
        }
        fact = _fixture_fact(evidence=[DESIGN_FIXTURE_FACT["evidence"][0], second])

        dumped = GraphFactResponse.model_validate(fact).model_dump(mode="json")

        assert [entry["pages"] for entry in dumped["evidence"]] == [None, [2, 3]]
        assert dumped["evidence"][1]["quote_start"] is None

    def test_the_real_builders_produce_dicts_the_dto_accepts_unchanged(self):
        fact = make_fact(fact_id="fact-1", evidence=(make_evidence(pages=(1,)), make_evidence(chunk_sequence_number=3)))
        built = graph_fact_to_public_dict(fact=fact)

        assert GraphFactResponse.model_validate(built).model_dump(mode="json") == built


class TestExactShapes:
    @pytest.mark.parametrize("missing", sorted(DESIGN_FIXTURE_FACT))
    def test_every_fact_key_is_required(self, missing):
        fact = _fixture_fact()
        del fact[missing]

        with pytest.raises(ValidationError):
            GraphFactResponse.model_validate(fact)

    @pytest.mark.parametrize("missing", sorted(DESIGN_FIXTURE_FACT["evidence"][0]))
    def test_every_evidence_key_is_required_even_when_nullable(self, missing):
        entry = dict(DESIGN_FIXTURE_FACT["evidence"][0])
        del entry[missing]

        with pytest.raises(ValidationError):
            GraphFactResponse.model_validate(_fixture_fact(evidence=[entry]))

    def test_an_unlisted_key_is_refused_on_facts_roles_evidence_and_coverage(self):
        with pytest.raises(ValidationError):
            GraphFactResponse.model_validate(_fixture_fact(extra="x"))
        with pytest.raises(ValidationError):
            GraphFactResponse.model_validate(_fixture_fact(roles=[{"role": "a", "entity_id": "b", "x": 1}]))
        with pytest.raises(ValidationError):
            GraphFactResponse.model_validate(
                _fixture_fact(evidence=[{**DESIGN_FIXTURE_FACT["evidence"][0], "bbox": [0, 0]}])
            )
        with pytest.raises(ValidationError):
            GraphCoverageResponse.model_validate({**DESIGN_FIXTURE_COVERAGE, "extra": 1})

    @pytest.mark.parametrize(
        "changes",
        [
            {"evidence": []},
            {"anchor_kind": "literal"},
            {"sources": ["web"]},
        ],
        ids=["no_evidence", "unknown_anchor_kind", "unknown_source"],
    )
    def test_a_fact_without_evidence_or_with_unknown_enums_is_refused(self, changes):
        with pytest.raises(ValidationError):
            GraphFactResponse.model_validate(_fixture_fact(**changes))

    @pytest.mark.parametrize("pages", [[], [1, 1], [True]], ids=["empty_list", "duplicate", "boolean"])
    def test_pages_are_null_or_a_nonempty_list_of_distinct_integers(self, pages):
        entry = {**DESIGN_FIXTURE_FACT["evidence"][0], "pages": pages}

        with pytest.raises(ValidationError):
            GraphFactResponse.model_validate(_fixture_fact(evidence=[entry]))

    def test_facts_are_unique_by_graph_id_and_fact_id(self):
        with pytest.raises(ValidationError):
            _info(evidence=[DESIGN_FIXTURE_FACT, copy.deepcopy(DESIGN_FIXTURE_FACT)], coverage=DESIGN_FIXTURE_COVERAGE)

    def test_the_same_fact_id_under_two_handles_is_two_facts(self):
        other = _fixture_fact(graph_id="graph-other")

        _info(evidence=[DESIGN_FIXTURE_FACT, other], coverage=DESIGN_FIXTURE_COVERAGE)


class TestCoverageEnums:
    @pytest.mark.parametrize("tool", ["find_entities", "expand_entity", "find_path", "get_facts", "get_chunk_context"])
    def test_each_of_the_five_graph_tools_is_a_coverage_tool(self, tool):
        coverage = {
            "incomplete": False,
            "reasons": [],
            "calls": [{"graph_id": "g", "tool": tool, "incomplete": False, "reasons": []}],
        }

        assert GraphCoverageResponse.model_validate(coverage).calls[0].tool == tool

    @pytest.mark.parametrize("tool", ["vector_search", "describe_library", "run_cypher"])
    def test_any_other_tool_is_refused(self, tool):
        coverage = {
            "incomplete": False,
            "reasons": [],
            "calls": [{"graph_id": "g", "tool": tool, "incomplete": False, "reasons": []}],
        }

        with pytest.raises(ValidationError):
            GraphCoverageResponse.model_validate(coverage)

    @pytest.mark.parametrize(
        "reason",
        [
            "result_limit",
            "fanout_limit",
            "candidate_limit",
            "output_limit",
            "deadline",
            "unavailable",
            "source_unavailable",
        ],
    )
    def test_the_seven_reason_codes_are_accepted(self, reason):
        GraphCoverageResponse.model_validate({"incomplete": True, "reasons": [reason], "calls": []})

    def test_an_eighth_reason_is_refused(self):
        with pytest.raises(ValidationError):
            GraphCoverageResponse.model_validate(
                {"incomplete": True, "reasons": ["embedding_model_not_allowed"], "calls": []}
            )


class TestIncompleteCoveragePropagates:
    @staticmethod
    def _response(*, status: str, coverage: dict[str, Any]) -> AgentSearchResponse:
        return AgentSearchResponse(
            request_id="q-1",
            generated_text="Answer.",
            results=[],
            status=status,
            execution_time=1,
            additional_info=_info(evidence=[], coverage=coverage),
        )

    def test_incomplete_coverage_cannot_come_with_status_success(self):
        with pytest.raises(ValidationError):
            self._response(status="success", coverage=DESIGN_FIXTURE_COVERAGE)

    def test_complete_coverage_may_be_success_and_incomplete_may_be_partial_or_error(self):
        complete = {"incomplete": False, "reasons": [], "calls": []}
        self._response(status="success", coverage=complete)
        self._response(status="partial", coverage=DESIGN_FIXTURE_COVERAGE)
        self._response(status="error", coverage=DESIGN_FIXTURE_COVERAGE)

    def test_coverage_is_incomplete_exactly_when_it_has_reasons(self):
        with pytest.raises(ValidationError):
            GraphCoverageResponse.model_validate({"incomplete": True, "reasons": [], "calls": []})
        with pytest.raises(ValidationError):
            GraphCoverageResponse.model_validate({"incomplete": False, "reasons": ["deadline"], "calls": []})

    def test_a_graph_result_item_source_is_not_accepted(self):
        with pytest.raises(ValidationError):
            VectorResultResponse.model_validate(
                {"source": "graph", "data": [], "metadata": {"document_set_id": "set-1"}}
            )


class TestToolOutputDtos:
    def test_a_chunk_item_with_facts_and_entities_round_trips(self):
        item = ChunkItem(
            document_id="doc-a",
            chunk_sequence_number=2,
            seed=False,
            facts=(make_fact(fact_id="fact-1"),),
            entity_ids=("entity-1",),
        )
        built = chunk_item_to_dict(item=item)

        assert GraphChunkItemResponse.model_validate(built).model_dump(mode="json") == built

    def test_a_chunk_item_needs_exactly_its_five_keys(self):
        with pytest.raises(ValidationError):
            GraphChunkItemResponse.model_validate({"document_id": "d", "chunk_sequence_number": 0, "seed": True})

    def test_a_two_fact_path_round_trips(self):
        first, second = make_fact(fact_id="fact-1"), make_fact(fact_id="fact-2")
        path = PathItem(
            entity_ids=("a", "b", "c"),
            steps=(
                PathStep(from_entity_id="a", from_role="supplier", fact=first, to_role="buyer", to_entity_id="b"),
                PathStep(from_entity_id="b", from_role="buyer", fact=second, to_role="supplier", to_entity_id="c"),
            ),
        )
        built = path_item_to_public_dict(path=path)

        assert GraphPathItemResponse.model_validate(built).model_dump(mode="json") == built


class TestMapper:
    def test_the_mapper_keeps_the_baseline_arm_free_of_graph_keys(self):
        from tests.unit.api.routes.test_retrieval_agent_routes import finished_result

        response = RetrievalAgentMapper.to_response(query_id="q-1", result=finished_result(), run_ms=3)

        assert set(response.model_dump(mode="json")["additional_info"]) == {"agent_trace", "agent_budget"}

    def test_the_mapper_types_the_graph_fields_of_the_graph_arm(self):
        from docpipe.core.retrieval.domain.agent_run import AgentRunStatus
        from tests.unit.api.routes.test_retrieval_agent_routes import finished_result

        result = finished_result(
            status=AgentRunStatus.PARTIAL,
            graph_evidence=[DESIGN_FIXTURE_FACT],
            graph_coverage=DESIGN_FIXTURE_COVERAGE,
        )

        response = RetrievalAgentMapper.to_response(query_id="q-1", result=result, run_ms=3)

        assert isinstance(response.additional_info.graph_evidence[0], GraphFactResponse)
        assert isinstance(response.additional_info.graph_coverage, GraphCoverageResponse)
