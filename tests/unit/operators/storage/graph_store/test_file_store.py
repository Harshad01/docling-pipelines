# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Behaviour specific to the local file backend and the store factory."""

import sys

import pytest

from docpipe.core.operators.graph.adapters.file.adapter import FileGraphStore
from docpipe.core.operators.graph.factories import graph_store_factory
from docpipe.core.operators.graph.factories.graph_store_factory import create_graph_store
from tests.unit.operators.storage.graph_store.conftest import Graph
from tests.unit.operators.storage.graph_store.graph_documents import KeywordEmbedder, document_row


def test_a_published_document_survives_closing_and_reopening_the_file(tmp_path):
    path = str(tmp_path / "graph.duckdb")
    first = FileGraphStore(storage_path=path, namespace="library")
    Graph(store=first, embedder=KeywordEmbedder([])).publish(document_row("d1", ("a", "b"), semantic=False))
    first.close()

    reopened = FileGraphStore(storage_path=path, namespace="library")
    try:
        stored = reopened.read_documents()["d1"]
    finally:
        reopened.close()

    assert [chunk["text"] for chunk in stored.chunks] == ["a", "b"]
    assert stored.document["completed_at"] is not None


def test_two_paths_to_one_file_share_one_connection_and_one_lock(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    relative = FileGraphStore(storage_path="graph.duckdb", namespace="library")
    absolute = FileGraphStore(storage_path=str(tmp_path / "graph.duckdb"), namespace="library")
    try:
        assert relative._shared is absolute._shared
        assert relative._namespace_lock is absolute._namespace_lock
    finally:
        relative.close()
        absolute.close()


def test_closing_one_user_keeps_the_shared_connection_open_for_the_other(tmp_path):
    path = str(tmp_path / "graph.duckdb")
    first = FileGraphStore(storage_path=path, namespace="library")
    second = FileGraphStore(storage_path=path, namespace="library")

    first.close()
    Graph(store=second, embedder=KeywordEmbedder([])).publish(document_row("d1", semantic=False))
    second.close()

    assert second.namespace == "library"


def test_the_file_provider_needs_no_neo4j_driver(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "neo4j", None)

    store = create_graph_store(
        provider="file", provider_config={"storage_path": str(tmp_path / "graph.duckdb")}, namespace="library"
    )
    store.close()


def test_the_neo4j_provider_without_the_driver_names_the_graph_extra(monkeypatch):
    monkeypatch.setattr(graph_store_factory, "neo4j_driver_installed", lambda: False)

    with pytest.raises(ValueError, match=r"\[graph\]"):
        create_graph_store(
            provider="neo4j",
            provider_config={"uri": "bolt://host:7687", "username": "u", "password": "p"},
            namespace="library",
        )


def test_an_unknown_provider_is_refused(tmp_path):
    with pytest.raises(ValueError, match="Unknown graph provider"):
        create_graph_store(provider="sqlite", provider_config={}, namespace="library")
