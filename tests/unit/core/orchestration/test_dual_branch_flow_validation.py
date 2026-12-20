# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Flow validation of the dual-branch vector and graph sample flow and its graph-specific rules.

``kg_extract`` is registered by a separate change, so on a build without it every flow with an extractor reports
that operator as unavailable. The tests ignore exactly that error and assert on all the others.
"""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from docpipe.lib.docpipe_flow_manager import DocpipeFlowManager

_SAMPLE = Path(__file__).resolve().parents[4] / "sample_flows" / "graph" / "dual_branch_vector_and_graph.json"
_SECRET_HOST = "bolt://secret-host.internal:7687"  # pragma: allowlist secret


@pytest.fixture(autouse=True)
def _sample_credentials(monkeypatch):
    for name in ("OPENSEARCH_USERNAME", "OPENSEARCH_PASSWORD", "NEO4J_PASSWORD"):
        monkeypatch.setenv(name, "set-for-validation")


@pytest.fixture
def sample() -> dict[str, Any]:
    return json.loads(_SAMPLE.read_text(encoding="utf-8"))


@pytest.fixture
def validate(tmp_path):
    def _validate(flow: dict[str, Any]) -> list[str]:
        """Return the validation errors of a flow, without the one for a missing kg_extract operator."""
        flow_file = tmp_path / "flow.json"
        flow_file.write_text(json.dumps(flow), encoding="utf-8")
        errors = DocpipeFlowManager(flow_file=str(flow_file)).validate()["errors"]
        return [error for error in errors if not ("OPERATOR_NOT_AVAILABLE" in error and "'kg_extract'" in error)]

    return _validate


def _node(flow: dict[str, Any], *, name: str) -> dict[str, Any]:
    return next(node for node in flow["flow"] if node["name"] == name)


def _add_second_graph_sink(flow: dict[str, Any]) -> None:
    """Feed a second graph store from the same extractor and join it with the others."""
    second_sink = copy.deepcopy(_node(flow, name="store_graph"))
    second_sink["name"] = "store_graph_copy"
    second_sink["config"]["namespace"] = "sample-library-copy"
    flow["flow"].append(second_sink)
    join = _node(flow, name="join_branches")
    join["depends_on"].append("store_graph_copy")
    join["config"]["input_links"].append({"link_name": "store_graph_copy"})


class TestSampleFlow:
    def test_sample_has_no_error_other_than_the_extractor_availability(self, sample, validate):
        assert validate(sample) == []

    def test_branches_join_before_the_terminal_document_set(self, sample):
        join = _node(sample, name="join_branches")
        terminal = _node(sample, name="store_documents")

        assert (join["config"]["merge_type"], join["config"]["column_option"]) == ("columns", "inner_join")
        assert join["depends_on"] == ["store_vectors", "store_graph"]
        assert terminal["type"] == "document_set"
        assert terminal["depends_on"] == ["join_branches"]
        assert all("store_documents" not in node.get("depends_on", []) for node in sample["flow"])


class TestSingleExtractor:
    def test_second_extractor_is_rejected_and_named(self, sample, validate):
        sample["flow"].insert(
            7, {"type": "kg_extract", "name": "extract_again", "config": {}, "depends_on": ["extract_knowledge"]}
        )
        _node(sample, name="store_graph")["depends_on"] = ["extract_again"]

        errors = validate(sample)

        assert len(errors) == 1
        assert "MULTIPLE_KG_EXTRACT" in errors[0]
        assert "extract_again" in errors[0]

    def test_one_extractor_feeding_two_sinks_is_accepted(self, sample, validate):
        _add_second_graph_sink(sample)

        assert validate(sample) == []

    def test_flow_without_an_extractor_is_accepted(self, sample, validate):
        sample["flow"] = [node for node in sample["flow"] if node["type"] != "kg_extract"]
        _node(sample, name="store_graph")["depends_on"] = ["branch_vector_and_graph.graph_branch"]

        assert validate(sample) == []

    def test_disabled_validation_skips_the_check(self, sample, validate):
        sample["flow"].insert(7, {"type": "kg_extract", "name": "extract_again", "config": {}})
        sample["global_config"]["disable_validation"] = True

        assert validate(sample) == []


class TestGraphConnectionLabel:
    @pytest.mark.parametrize("label", [_SECRET_HOST, "${NEO4J_HOST}", "vault://neo4j/host", "", "-leading-dash"])
    def test_a_bad_label_is_rejected_without_echoing_it(self, sample, validate, label):
        _node(sample, name="store_graph")["config"]["connection"] = label

        errors = validate(sample)

        assert len(errors) == 1
        assert "connection" in errors[0]
        assert "store_graph" in errors[0]
        assert not label or label not in errors[0]

    @pytest.mark.parametrize("label", ["neo4j-prod.eu_1", None])
    def test_a_valid_or_missing_label_is_accepted(self, sample, validate, label):
        _node(sample, name="store_graph")["config"]["connection"] = label

        assert validate(sample) == []

    def test_disabled_validation_lets_a_bad_label_through(self, sample, validate):
        _node(sample, name="store_graph")["config"]["connection"] = _SECRET_HOST
        sample["global_config"]["disable_validation"] = True

        assert validate(sample) == []
