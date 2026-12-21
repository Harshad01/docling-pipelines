# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The reader opener maps a mapped connection to a read-only backend reader and never creates a store."""

from pathlib import Path

import duckdb
import pytest

from docpipe.core.operators.graph.adapters.file.graph_reader import FileGraphReader
from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.retrieval.application.graph_connections import GraphConnection
from docpipe.core.retrieval.application.graph_target_initializer import GraphTargetInitializer
from docpipe.core.retrieval.factories.graph_reader_factory import open_graph_reader
from tests.unit.core.retrieval.application.fakes import CALLER, FakeDocument, FakeSourceStore
from tests.unit.core.retrieval.application.graph_run_fakes import (
    LIBRARY,
    FixedResolver,
    derivative,
    graph_store,
    make_resolver,
)


def _connection(*, backend: str, **settings: str) -> GraphConnection:
    return GraphConnection(backend=backend, name="default", settings=settings)


def test_a_file_connection_opens_the_existing_file_read_only(tmp_path: Path):
    path = tmp_path / "graph.duckdb"
    duckdb.connect(str(path)).close()

    reader = open_graph_reader(connection=_connection(backend="file", storage_path=str(path)), namespace="kb")

    assert isinstance(reader, FileGraphReader)
    reader.close()


def test_a_missing_file_is_not_created(tmp_path: Path):
    path = tmp_path / "missing.duckdb"

    with pytest.raises(FileNotFoundError):
        open_graph_reader(connection=_connection(backend="file", storage_path=str(path)), namespace="kb")

    assert not path.exists()


@pytest.mark.parametrize(
    "connection",
    [
        _connection(backend="file"),
        _connection(backend="neo4j", uri="bolt://h:7687"),
        _connection(backend="unknown"),
    ],
    ids=["file_without_path", "neo4j_without_credentials", "unknown_backend"],
)
def test_an_unusable_connection_is_refused_without_echoing_its_settings(connection):
    with pytest.raises(ValueError) as refused:
        open_graph_reader(connection=connection, namespace="kb")

    assert "bolt://h:7687" not in str(refused.value)


def test_a_file_held_open_by_a_writer_in_this_process_makes_the_target_unavailable(tmp_path: Path):
    path = tmp_path / "graph.duckdb"
    writer = duckdb.connect(str(path))
    store = FakeSourceStore()
    store.add(set_id="set-open", document_id="doc-a", document=FakeDocument("h1"))
    initializer = GraphTargetInitializer(
        resolver=make_resolver(
            resolver=FixedResolver(derivative("set-open", graph_store(backend="file"))),
            store=store,
            graph_stores={"file": {"default": {"storage_path": str(path)}}},
        ),
        open_reader=open_graph_reader,
    )

    try:
        initialization = initializer.initialize(library_id=LIBRARY, caller=CALLER, deadline=CallDeadline.start())
    finally:
        writer.close()

    assert initialization.handles.graph_ids() == ()
    assert initialization.reasons == ("unavailable",)
