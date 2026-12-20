# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Behaviour specific to the local file backend and the store factory."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from docpipe.core.operators.graph.adapters import locks
from docpipe.core.operators.graph.adapters.file.adapter import FileGraphStore
from docpipe.core.operators.graph.domain.projection import SetGrant
from docpipe.core.operators.graph.factories import graph_store_factory
from docpipe.core.operators.graph.factories.graph_store_factory import create_graph_store
from tests.unit.operators.storage.graph_store.conftest import Graph
from tests.unit.operators.storage.graph_store.graph_documents import KeywordEmbedder, document_row, fact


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


def test_file_reader_waits_for_an_uncommitted_writer_and_sees_committed_state(tmp_path, monkeypatch):
    path = str(tmp_path / "graph.duckdb")
    writer_store = FileGraphStore(storage_path=path, namespace="library")
    reader_store = FileGraphStore(storage_path=path, namespace="library")
    try:
        writer = Graph(store=writer_store, embedder=KeywordEmbedder([]))
        writer.publish(document_row("d1", allowed_users=["ann"], facts=[fact("d1", "f1", "old fact")]))
        old_revision = reader_store.read_documents()["d1"].document["source_revision"]
        grant = SetGrant(set_id="s", acl_state="protected", documents={"d1": old_revision})

        with writer_store.document_transaction() as transaction:
            transaction_type = type(transaction)
        real_write = transaction_type.write_document
        writer_paused, release_writer, reader_done = Event(), Event(), Event()

        def pause_before_commit(self, **kwargs):
            real_write(self, **kwargs)
            writer_paused.set()
            assert release_writer.wait(timeout=5)

        monkeypatch.setattr(transaction_type, "write_document", pause_before_commit)

        def read_after_writer():
            try:
                return reader_store.project_evidence(caller="ann", grants=[grant])
            finally:
                reader_done.set()

        with ThreadPoolExecutor(max_workers=2) as pool:
            write_future = pool.submit(
                writer.publish, document_row("d1", allowed_users=["bob"], facts=[fact("d1", "f2", "new fact")])
            )
            assert writer_paused.wait(timeout=5)
            read_future = pool.submit(read_after_writer)
            assert not reader_done.wait(timeout=0.1)
            release_writer.set()
            write_future.result(timeout=5)
            observed = read_future.result(timeout=5)

        assert observed.documents == observed.facts == []
        assert observed.incomplete_coverage is False
        current = reader_store.read_documents()["d1"]
        assert json.loads(current.document["allowed_users"]) == ["bob"]
        assert [row["statement"] for row in current.facts] == ["new fact"]
    finally:
        writer_store.close()
        reader_store.close()


@pytest.mark.parametrize("read_op", ["read_documents", "entities_in_chunk"])
def test_file_reads_time_out_when_the_connection_lock_is_held(tmp_path, monkeypatch, read_op):
    path = str(tmp_path / "graph.duckdb")
    holder_store = FileGraphStore(storage_path=path, namespace="writer")
    reader_store = FileGraphStore(storage_path=path, namespace="reader")
    monkeypatch.setattr(locks, "LOCK_TIMEOUT_SECONDS", 0.05)
    holding, release = Event(), Event()

    def hold_writer():
        with holder_store.document_transaction():
            holding.set()
            release.wait(timeout=5)

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            writer = pool.submit(hold_writer)
            assert holding.wait(timeout=5)
            try:
                with pytest.raises(locks.GraphLockTimeout):
                    if read_op == "read_documents":
                        reader_store.read_documents()
                    else:
                        reader_store.entities_in_chunk(document_id="d1", chunk_sequence=0)
            finally:
                release.set()
                writer.result(timeout=5)
    finally:
        holder_store.close()
        reader_store.close()
