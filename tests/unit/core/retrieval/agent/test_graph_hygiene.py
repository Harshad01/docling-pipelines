# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Nothing private reaches what a model, a trace, a log or an error message can show."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict

import pytest

from docpipe.core.operators.graph.domain.read_contract import EntityItem, GraphToolName, ReadEnvelope
from docpipe.core.retrieval.agent.graph_call_executor import GraphCallResult
from tests.unit.core.retrieval.application.graph_run_fakes import GraphWorld

PRIVATE_VALUES = (
    "private-host",
    "other-host",
    "secret-value",
    "secret-two",
    "/private/path",
    "bolt://",
    "set-open",
    "set-prot",
)
ARGUMENTS: dict[GraphToolName, dict] = {
    "find_entities": {"name": "acme"},
    "expand_entity": {"entity_id": "entity-1"},
    "find_path": {"start_entity_id": "a", "end_entity_id": "c"},
    "get_facts": {"document_id": "doc-open"},
    "get_chunk_context": {"chunks": [{"document_id": "doc-open", "chunk_sequence_number": 0}]},
}


def _text(result: GraphCallResult) -> str:
    return json.dumps(asdict(result), default=str)


def _assert_clean(*, text: str) -> None:
    for value in PRIVATE_VALUES:
        assert value not in text


class TestNothingPrivateIsDelivered:
    @pytest.mark.parametrize("tool", sorted(ARGUMENTS))
    def test_a_successful_call_shows_no_connection_value_namespace_or_set_id(self, tool, caplog):
        world = GraphWorld()
        world.reader.responses["get_facts"] = ReadEnvelope(items=(world.fact(fact_id="fact-1"),), incomplete=False)
        world.reader.responses["find_entities"] = ReadEnvelope(
            items=(EntityItem(entity_id="entity-1", name="Acme", entity_type=None),), incomplete=False
        )

        with caplog.at_level(logging.DEBUG):
            result = world.run(tool=tool, **ARGUMENTS[tool])

        _assert_clean(text=_text(result))
        _assert_clean(text=caplog.text)
        _assert_clean(text=repr(world.ledger.calls()) + repr(world.handle))

    @pytest.mark.parametrize("tool", sorted(ARGUMENTS))
    def test_a_failing_store_shows_no_exception_text_in_result_or_logs(self, tool, caplog):
        world = GraphWorld()
        world.reader.errors[tool] = RuntimeError("bolt://private-host:7687 user=svc password=secret-value")

        with caplog.at_level(logging.DEBUG):
            result = world.run(tool=tool, **ARGUMENTS[tool])

        assert result.reasons == ("unavailable",)
        _assert_clean(text=_text(result))
        _assert_clean(text=caplog.text)
        assert "svc" not in _text(result) + caplog.text

    def test_the_binding_of_a_handle_never_prints_its_reader_or_connection(self):
        world = GraphWorld()

        text = repr(world.handles.binding(graph_id=world.handle))

        assert "FakeGraphReader" not in text
        _assert_clean(text=text)


class TestRawArgumentsAreNotEchoed:
    SENTINEL = "RAW-ARGUMENT-SENTINEL-7731"

    @pytest.mark.parametrize(
        ("tool", "arguments"),
        [
            ("find_entities", {"name": "acme", "password": SENTINEL}),
            ("get_facts", {"document_id": "doc-open", "cypher": SENTINEL}),
            ("find_path", {"start_entity_id": SENTINEL, "end_entity_id": SENTINEL}),
            ("get_chunk_context", {"chunks": SENTINEL}),
            ("expand_entity", {"entity_id": 5, "note": SENTINEL}),
        ],
    )
    def test_a_refused_call_returns_a_fixed_code_without_the_argument_values(self, tool, arguments, caplog):
        world = GraphWorld()

        with caplog.at_level(logging.DEBUG):
            result = world.run(tool=tool, **arguments)

        assert result.error == "invalid_arguments"
        assert self.SENTINEL not in _text(result)
        assert self.SENTINEL not in caplog.text

    def test_a_fabricated_handle_is_not_echoed_back_or_logged(self, caplog):
        world = GraphWorld()
        with caplog.at_level(logging.DEBUG):
            result = world.executor.execute(
                tool="get_facts",
                raw_arguments={"graph_id": self.SENTINEL, "document_id": "doc-open"},
                deadline=_deadline(),
            )

        assert result.error == "unknown_graph"
        assert self.SENTINEL not in _text(result) + caplog.text


def _deadline():
    from docpipe.core.operators.graph.domain.read_contract import CallDeadline

    return CallDeadline.start()
