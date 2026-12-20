# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Flow validation of kg_extract: the JSON-production advisory, its settings and the shipped sample flow."""

import copy
import json
from collections import Counter
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from docpipe.core.assets.flows.application.services.validation_service import ValidationService
from docpipe.core.orchestration.flow_validator import FlowValidator, ValidateStepResults
from docpipe.exceptions.error_messages import ValidationCodeMessages

SAMPLE_FLOW = Path(__file__).resolve().parents[4] / "sample_flows" / "operators" / "kg_extract.json"
WARNING = ValidationCodeMessages.KG_EXTRACT_JSON_NOT_CONFIRMED.name


def node(node_id: str, operator: str, *, after: tuple[str, ...] = (), config: dict[str, Any] | None = None) -> dict:
    return {
        "id": node_id,
        "name": node_id,
        "operator": operator,
        "config": config or {},
        "input_edges": [{"node_id_ref": parent} for parent in after],
        "output_edges": [],
    }


def extract(node_id: str, *, formats: list[str] | None, after: tuple[str, ...] = ("ingest",)) -> dict:
    provider_config = {} if formats is None else {"additional_formats": formats}
    return node(
        node_id,
        "extract_operator",
        after=after,
        config={"text_extraction": {"provider": "docling_serve", "provider_config": provider_config}},
    )


def warnings_of(*dag: dict) -> list:
    results = ValidateStepResults(available_features={}, errors=[], warnings=[])
    FlowValidator._validate_kg_extract_json_production(dag=list(dag), validate_results=results)
    assert results.errors == []
    return results.warnings


class TestJsonProduction:
    def test_every_contributing_path_requesting_json_gives_no_warning(self):
        dag = [
            node("ingest", "ingest_source"),
            extract("a", formats=["markdown", "json"]),
            extract("b", formats=["json"]),
            node("merge", "merge", after=("a", "b")),
            node("kg", "kg_extract", after=("merge",)),
        ]

        assert warnings_of(*dag) == []

    @pytest.mark.parametrize("formats", [None, [], ["markdown", "html"]])
    def test_an_extract_node_without_json_gives_a_warning_on_the_kg_node(self, formats):
        dag = [node("ingest", "ingest_source"), extract("a", formats=formats), node("kg", "kg_extract", after=("a",))]

        (warning,) = warnings_of(*dag)

        assert warning.node_id == "kg" and warning.message_code == WARNING

    def test_one_path_without_json_is_enough_for_a_warning(self):
        dag = [
            node("ingest", "ingest_source"),
            extract("a", formats=["json"]),
            extract("b", formats=["markdown"]),
            node("merge", "merge", after=("a", "b")),
            node("kg", "kg_extract", after=("merge",)),
        ]

        assert len(warnings_of(*dag)) == 1

    def test_visits_grow_with_the_edges_not_with_the_paths_of_a_fork_join_graph(self):
        dag = [extract("producer", formats=["json"], after=())]
        previous = "producer"
        for number in range(12):
            dag += [
                node(f"a{number}", "merge", after=(previous,)),
                node(f"b{number}", "merge", after=(previous,)),
                node(f"join{number}", "merge", after=(f"a{number}", f"b{number}")),
            ]
            previous = f"join{number}"
        dag.append(node("kg", "kg_extract", after=(previous,)))
        visits: Counter[str] = Counter()
        original = FlowValidator._json_confirmed

        def counting(**arguments):
            visits[arguments["node"]["id"]] += 1
            return original(**arguments)

        with patch.object(FlowValidator, "_json_confirmed", staticmethod(counting)):
            assert warnings_of(*dag) == []

        # One visit per edge plus the start: linear in the graph, not one per path (4,096 here).
        assert sum(visits.values()) == 1 + sum(len(item["input_edges"]) for item in dag)

    def test_a_json_extract_branch_merged_with_an_unconfirmed_chunk_producer_warns(self):
        dag = [
            node("ingest", "ingest_source"),
            extract("a", formats=["json"]),
            node("outside", "custom_chunker", after=("ingest",)),
            node("merge", "merge", after=("a", "outside")),
            node("kg", "kg_extract", after=("merge",)),
        ]

        (warning,) = warnings_of(*dag)

        assert warning.node_id == "kg"

    def test_a_json_extract_before_a_second_node_still_confirms_the_path(self):
        dag = [
            node("ingest", "ingest_source"),
            extract("a", formats=["json"]),
            node("chunk", "chunker", after=("a",)),
            node("kg", "kg_extract", after=("chunk",)),
        ]

        assert warnings_of(*dag) == []

    def test_a_declared_content_json_feature_alone_does_not_prove_production(self):
        dag = [node("ingest", "ingest_source"), extract("a", formats=None), node("kg", "kg_extract", after=("a",))]
        dag[1]["features"] = ["content_json"]

        assert len(warnings_of(*dag)) == 1

    def test_an_external_source_without_an_extract_node_is_unconfirmed(self):
        dag = [node("ingest", "ingest_source"), node("kg", "kg_extract", after=("ingest",))]

        assert len(warnings_of(*dag)) == 1

    def test_a_flow_without_kg_extract_gets_no_warning(self):
        assert warnings_of(node("ingest", "ingest_source"), extract("a", formats=None, after=("ingest",))) == []


@pytest.fixture
def flow() -> dict[str, Any]:
    return json.loads(SAMPLE_FLOW.read_text())


def validate(flow_definition: dict[str, Any]) -> dict[str, Any]:
    return ValidationService().validate_flow(flow_definition=flow_definition, is_elyra=False)


def assert_only_the_storage_advisory(result: dict[str, Any]) -> None:
    """The sample ends at kg_extract on purpose, so validation warns only that no storage operator follows."""
    assert result["status"] == "SUCCEEDED_WITH_WARNINGS", result.get("errors")
    assert [item["message_code"] for item in result["warnings"]] == ["GENERATE_OUTPUT_MISSING"]


def kg_node(flow_definition: dict[str, Any]) -> dict[str, Any]:
    return next(item for item in flow_definition["flow"] if item["type"] == "kg_extract")


class TestSampleFlow:
    def test_the_shipped_sample_has_no_errors_and_no_json_warning(self, flow):
        result = validate(flow)

        assert_only_the_storage_advisory(result)

    @pytest.mark.parametrize("provider", ["docling_serve", "docling_library"])
    def test_requested_json_on_either_extract_provider_clears_the_warning(self, flow, provider):
        extract_config = next(item for item in flow["flow"] if item["type"] == "extract_operator")["config"]
        extract_config["text_extraction"]["provider"] = provider
        if provider == "docling_library":
            del extract_config["text_extraction"]["provider_config"]["base_url"]

        result = validate(flow)

        assert_only_the_storage_advisory(result)

    def test_dropping_json_from_the_extract_node_warns_without_failing(self, flow):
        config = next(item for item in flow["flow"] if item["type"] == "extract_operator")["config"]
        del config["text_extraction"]["provider_config"]["additional_formats"]

        result = validate(flow)

        assert result["status"] == "SUCCEEDED_WITH_WARNINGS"
        assert WARNING in json.dumps(result.get("warnings"))

    @pytest.mark.parametrize("missing", ["provider", "model_name"])
    def test_a_missing_required_setting_fails_validation(self, flow, missing):
        del kg_node(flow)["config"][missing]

        result = validate(flow)

        assert result["status"] == "FAILED"
        assert missing in json.dumps(result.get("errors"))

    @pytest.mark.parametrize(
        ("setting", "value"),
        [
            ("provider", "bedrock"),
            ("model_name", ""),
            ("context_chars", -1),
            ("context_chars", 1.5),
            ("context_chars", True),
            ("max_output_tokens", 0),
            ("temperature", 1.5),
            ("temperature", -0.1),
            ("temperature", float("nan")),
            ("temperature", "warm"),
            ("batch_chars", 0),
            ("chunks_column", ""),
            ("entities_column", 3),
            ("document_type_column", None),
        ],
    )
    def test_an_out_of_range_setting_fails_validation_and_names_the_setting(self, flow, setting, value):
        kg_node(flow)["config"][setting] = value

        result = validate(copy.deepcopy(flow))

        assert result["status"] == "FAILED"
        assert setting in json.dumps(result.get("errors"))

    @pytest.mark.parametrize(
        "obsolete",
        [
            "mode",
            "from_entities",
            "schema_path",
            "template",
            "templates",
            "skip_known_chunks",
            "max_chunk_failures",
            "nli",
            "pair_gap",
            "repair_model",
            "estimate_only",
            "caption_model",
            "graph_connection",
        ],
    )
    def test_an_obsolete_setting_is_rejected_by_name(self, flow, obsolete):
        kg_node(flow)["config"][obsolete] = "anything"

        result = validate(flow)

        assert result["status"] == "FAILED"
        assert obsolete in json.dumps(result.get("errors"))

    def test_a_key_the_framework_adds_is_not_rejected(self, flow):
        kg_node(flow)["config"]["job_id"] = "job-1"

        assert_only_the_storage_advisory(validate(flow))
