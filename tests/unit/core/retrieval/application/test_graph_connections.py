# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the graph connection map."""

import logging

import pytest

from docpipe.core.retrieval.application.graph_connections import GraphConnectionMap
from tests.unit.core.retrieval.config_shapes import NOT_A_MAPPING

NEO4J_DEFAULT = {"uri": "bolt://default-db:7687", "database": "neo4j"}
NEO4J_ANALYTICS = {"uri": "bolt://analytics-db:7687", "database": "analytics"}
PASSWORD_VALUE = "s3cret-value"  # pragma: allowlist secret
NESTED = {"neo4j": {"default": NEO4J_DEFAULT, "analytics": NEO4J_ANALYTICS}}


@pytest.mark.parametrize("connection", [None, "default"], ids=["omitted_or_null", "explicit_default"])
def test_omitted_null_and_explicit_default_resolve_to_the_default_entry(connection):
    connections = GraphConnectionMap(graph_stores=NESTED)

    resolved = connections.resolve(backend="neo4j", connection=connection)

    assert resolved is not None
    assert resolved.name == "default"
    assert resolved.settings == NEO4J_DEFAULT


def test_a_mapped_label_resolves_to_its_own_entry():
    connections = GraphConnectionMap(graph_stores=NESTED)

    resolved = connections.resolve(backend="neo4j", connection="analytics")

    assert resolved is not None
    assert resolved.name == "analytics"
    assert resolved.settings == NEO4J_ANALYTICS


def test_an_unmapped_label_is_unavailable_and_never_falls_back_to_default():
    connections = GraphConnectionMap(graph_stores=NESTED)

    assert connections.resolve(backend="neo4j", connection="finance") is None


def test_a_flat_block_is_the_default_connection():
    connections = GraphConnectionMap(graph_stores={"neo4j": NEO4J_DEFAULT})

    resolved = connections.resolve(backend="neo4j", connection=None)

    assert resolved is not None
    assert resolved.name == "default"
    assert resolved.settings == NEO4J_DEFAULT


def test_a_flat_block_does_not_answer_a_named_label():
    connections = GraphConnectionMap(graph_stores={"neo4j": NEO4J_DEFAULT})

    assert connections.resolve(backend="neo4j", connection="analytics") is None


def test_a_nested_block_without_default_does_not_answer_an_omitted_connection():
    connections = GraphConnectionMap(graph_stores={"neo4j": {"analytics": NEO4J_ANALYTICS}})

    assert connections.resolve(backend="neo4j", connection=None) is None


def test_an_unconfigured_backend_is_unavailable():
    connections = GraphConnectionMap(graph_stores=NESTED)

    assert connections.resolve(backend="file", connection=None) is None


@pytest.mark.parametrize(
    "block",
    [
        {"uri": "bolt://db:7687", "analytics": {"uri": "bolt://analytics-db:7687"}},
        {"bad name": {"uri": "bolt://db:7687"}},
        {"-leading-dash": {"uri": "bolt://db:7687"}},
        {"default": {"uri": "bolt://db:7687"}, "x" * 65: {"uri": "bolt://other:7687"}},
        {},
        None,
        "bolt://db:7687",
    ],
    ids=["mixed", "space_in_name", "leading_dash", "name_too_long", "empty", "null", "not_a_mapping"],
)
def test_a_malformed_backend_block_has_no_connections(block):
    connections = GraphConnectionMap(graph_stores={"neo4j": block})

    assert connections.resolve(backend="neo4j", connection=None) is None


def test_a_file_connection_takes_its_storage_path_from_server_configuration():
    storage = {"file": {"default": {"storage_path": "/srv/graphs/kb.duckdb"}}}
    connections = GraphConnectionMap(graph_stores=storage)

    resolved = connections.resolve(backend="file", connection=None)

    assert resolved is not None
    assert resolved.settings["storage_path"] == "/srv/graphs/kb.duckdb"


def test_credential_references_are_expanded(monkeypatch):
    monkeypatch.setenv("GRAPH_TEST_NEO4J_PASSWORD", PASSWORD_VALUE)
    block = {"neo4j": {"default": {"uri": "bolt://db:7687", "password": "${GRAPH_TEST_NEO4J_PASSWORD}", "pool": 5}}}
    connections = GraphConnectionMap(graph_stores=block)

    resolved = connections.resolve(backend="neo4j", connection=None)

    assert resolved is not None
    assert resolved.settings == {"uri": "bolt://db:7687", "password": PASSWORD_VALUE, "pool": 5}


@pytest.mark.parametrize(
    "literal", ["GRAPH_TEST_DB", "$GRAPH_TEST_DB", "prefix-${GRAPH_TEST_DB}", "${GRAPH_TEST_DB}-${GRAPH_TEST_DB}"]
)
def test_only_a_whole_braced_reference_is_expanded(*, literal, monkeypatch):
    monkeypatch.setenv("GRAPH_TEST_DB", "another-database")
    connections = GraphConnectionMap(graph_stores={"neo4j": {"uri": "bolt://db:7687", "database": literal}})

    resolved = connections.resolve(backend="neo4j", connection=None)

    assert resolved is not None
    assert resolved.settings["database"] == literal


def test_a_braced_reference_is_expanded_even_when_the_name_is_lowercase(monkeypatch):
    monkeypatch.setenv("graph_test_db", "from-environment")
    connections = GraphConnectionMap(graph_stores={"neo4j": {"database": "${graph_test_db}"}})

    resolved = connections.resolve(backend="neo4j", connection=None)

    assert resolved is not None
    assert resolved.settings["database"] == "from-environment"


def test_debug_logs_do_not_repeat_the_connection_label_from_the_card(*, monkeypatch, caplog):
    monkeypatch.delenv("GRAPH_TEST_UNSET_PASSWORD", raising=False)
    block = {"neo4j": {"mapped-label": {"password": "${GRAPH_TEST_UNSET_PASSWORD}"}}}
    connections = GraphConnectionMap(graph_stores=block)

    with caplog.at_level(logging.DEBUG, logger="docpipe"):
        connections.resolve(backend="neo4j", connection="unmapped-card-label")
        connections.resolve(backend="neo4j", connection="mapped-label")

    assert "unmapped-card-label" not in caplog.text
    assert "mapped-label" not in caplog.text


def test_an_unset_credential_reference_is_unavailable_without_leaking_other_credentials(*, monkeypatch, caplog):
    monkeypatch.delenv("GRAPH_TEST_UNSET_USER", raising=False)
    monkeypatch.setenv("GRAPH_TEST_NEO4J_PASSWORD", PASSWORD_VALUE)
    block = {
        "neo4j": {
            "default": {"user": "${GRAPH_TEST_UNSET_USER}", "password": "${GRAPH_TEST_NEO4J_PASSWORD}"},
            "analytics": NEO4J_ANALYTICS,
        }
    }
    connections = GraphConnectionMap(graph_stores=block)

    with caplog.at_level(logging.DEBUG, logger="docpipe"):
        resolved = connections.resolve(backend="neo4j", connection=None)

    assert resolved is None
    assert PASSWORD_VALUE not in caplog.text
    assert connections.resolve(backend="neo4j", connection="analytics") is not None


def test_a_failed_credential_does_not_fall_back_to_another_connection(monkeypatch):
    monkeypatch.delenv("GRAPH_TEST_UNSET_PASSWORD", raising=False)
    block = {
        "neo4j": {
            "default": NEO4J_DEFAULT,
            "analytics": {"uri": "bolt://analytics-db:7687", "password": "${GRAPH_TEST_UNSET_PASSWORD}"},
        }
    }
    connections = GraphConnectionMap(graph_stores=block)

    assert connections.resolve(backend="neo4j", connection="analytics") is None


def test_the_repr_of_a_connection_hides_its_settings(monkeypatch):
    monkeypatch.setenv("GRAPH_TEST_NEO4J_PASSWORD", PASSWORD_VALUE)
    block = {"neo4j": {"uri": "bolt://db:7687", "password": "${GRAPH_TEST_NEO4J_PASSWORD}"}}

    resolved = GraphConnectionMap(graph_stores=block).resolve(backend="neo4j", connection=None)

    assert PASSWORD_VALUE not in repr(resolved)
    assert "bolt://db:7687" not in repr(resolved)


@pytest.mark.parametrize("graph_stores", NOT_A_MAPPING)
def test_a_graph_stores_section_that_is_not_a_mapping_has_no_connections(*, graph_stores, caplog):
    with caplog.at_level(logging.WARNING):
        connections = GraphConnectionMap(graph_stores=graph_stores)

    assert connections.resolve(backend="neo4j", connection=None) is None
    assert "retrieval.graph_stores" in caplog.text
    assert "leaked" not in caplog.text
