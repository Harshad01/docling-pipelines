# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Run `ingest_source -> extract_operator -> chunker -> graph_store` through the real orchestrator.

Each run is a separate `docling-pipelines` process in its own working directory, so the incremental-processing
metadata of one test never reaches another. The Neo4j variants run only when a test server is configured.
"""

import json
import os
import subprocess
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from docpipe.core.operators.graph.adapters.file.adapter import FileGraphStore
from docpipe.core.operators.graph.domain.ports.graph_store import GraphStorePort

REPO_ROOT = Path(__file__).resolve().parents[4]
NEO4J_ENV = ("KG_TEST_NEO4J_URI", "KG_TEST_NEO4J_USER", "KG_TEST_NEO4J_PASSWORD")
# The command-line entry point, with an optional failure injected into one stage, named by GRAPH_TEST_FAIL as
# `<stage>:<document name>`. `delete` fails every graph deletion, `graph` fails the graph write of the document, `document_set` fails its upsert.
ENTRY_POINT = """
import os
import sys

spec = os.environ.get("GRAPH_TEST_FAIL")
if spec:
    stage, target = spec.split(":", 1)
    if stage == "delete":
        from docpipe.core.operators.graph.application.publisher import DocumentPublisher

        def delete(self, *, document_id):
            raise RuntimeError("injected delete failure")

        DocumentPublisher.delete = delete
    elif stage == "graph":
        from docpipe.core.operators.graph.application.publisher import DocumentPublisher

        real_publish = DocumentPublisher.publish

        def publish(self, *, document, timers):
            if document.name == target:
                raise RuntimeError("injected upsert failure")
            return real_publish(self, document=document, timers=timers)

        DocumentPublisher.publish = publish
    else:
        from docpipe.core.operators.document_sets.document_set_operator import DocumentSetOperator

        real_transform = DocumentSetOperator.transform

        def transform(self, table, file_name=None):
            tables, metadata = real_transform(self, table, file_name)
            for row in table.to_pylist():
                if row["name"] == target:
                    self.record_failed_document(
                        metadata=metadata, doc_id=row["id"], doc_name=row["name"], reason="injected upsert failure"
                    )
            return tables, metadata

        DocumentSetOperator.transform = transform

from docpipe.cli.docpipe_cli import main

sys.exit(main())
"""


class FlowRig:
    """A working directory with documents, a flow and a graph, run through the command line."""

    def __init__(self, *, root: Path, backend: str, micro_batching: bool) -> None:
        self.root = root
        self.backend = backend
        self.namespace = f"ns-{uuid.uuid4().hex}"
        self.docs = root / "docs"
        self.docs.mkdir()
        self.micro_batching = micro_batching
        self.max_files: int | None = None
        self.document_set = False
        self.inject: str | None = None
        self.clock = 1_700_000_000

    def write(self, name: str, text: str) -> None:
        path = self.docs / name
        path.write_text(text)
        # Fixed, increasing modification times keep the source revision contract deterministic.
        self.clock += 100
        os.utime(path, (self.clock, self.clock))

    def run(self) -> subprocess.CompletedProcess:
        flow_file = self.root / "flow.json"
        flow_file.write_text(json.dumps(self._flow()))
        env = {**os.environ, "DOCPIPE_CONFIG_PATH": str(REPO_ROOT / "docling-pipelines-config.yaml")}
        env.pop("GRAPH_TEST_FAIL", None)
        if self.inject:
            env["GRAPH_TEST_FAIL"] = self.inject
        return subprocess.run(
            [sys.executable, "-c", ENTRY_POINT, "--flow-file", str(flow_file)],
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )

    def stored(self) -> dict[str, str]:
        """Return the stored documents and the text of their first chunk."""
        store = self.open_store()
        try:
            return {doc: rows.chunks[0]["text"] for doc, rows in store.read_documents().items()}
        finally:
            store.close()

    def stamps(self) -> dict[str, str]:
        """Return the completion stamp of each stored document, by document name."""
        store = self.open_store()
        try:
            return {rows.document["name"]: rows.document["completed_at"] for rows in store.read_documents().values()}
        finally:
            store.close()

    def open_store(self) -> GraphStorePort:
        if self.backend == "file":
            return FileGraphStore(storage_path=str(self.root / "graph.duckdb"), namespace=self.namespace)
        from docpipe.core.operators.graph.adapters.neo4j.adapter import Neo4jGraphStore

        return Neo4jGraphStore(
            uri=os.environ["KG_TEST_NEO4J_URI"],
            username=os.environ["KG_TEST_NEO4J_USER"],
            password=os.environ["KG_TEST_NEO4J_PASSWORD"],
            namespace=self.namespace,
        )

    def _flow(self) -> dict:
        ingest: dict = {
            "provider": "filesystem",
            "provider_config": {"paths": [str(self.docs)]},
            "include_filter": "txt",
        }
        if self.max_files is not None:
            ingest["max_files"] = self.max_files
        if self.backend == "file":
            graph = {"provider": "file", "provider_config": {"storage_path": str(self.root / "graph.duckdb")}}
        else:
            graph = {
                "provider": "neo4j",
                "provider_config": {
                    "uri": os.environ["KG_TEST_NEO4J_URI"],
                    "username": os.environ["KG_TEST_NEO4J_USER"],
                    "password": "${KG_TEST_NEO4J_PASSWORD}",
                },
            }
        nodes = [
            {"type": "ingest_source", "name": "ingest", "config": ingest},
            {
                "type": "extract_operator",
                "name": "extract",
                "config": {
                    "text_extraction": {"provider": "docling_library", "doc_column": "content"},
                    "entity_extraction": {"provider": "none"},
                },
                "depends_on": ["ingest"],
            },
            {
                "type": "chunker",
                "name": "chunk",
                "config": {"chunk_type": "simple", "chunk_size": 512, "chunk_overlap": 50},
                "depends_on": ["extract"],
            },
            {
                "type": "graph_store",
                "name": "store",
                "config": {"namespace": self.namespace, **graph},
                "depends_on": ["chunk"],
            },
        ]
        if self.document_set:
            nodes.append(
                {
                    "type": "document_set",
                    "name": "docset",
                    "config": {
                        "document_set_name": f"set_{self.namespace.replace('-', '_')}",
                        "data_backend": "duckdb",
                    },
                    "depends_on": ["store"],
                }
            )
        return {
            "flow_name": f"graph-store-{self.namespace}",
            "global_config": {
                "doc_column": "content",
                "storage": "in-memory",
                "execute_type": "local",
                "force_ingest": False,
                "retain_deleted_docs": False,
                "enable_micro_batching": self.micro_batching,
            },
            "flow": nodes,
        }


@pytest.fixture(params=["file", "neo4j"])
def backend(request) -> Iterator[str]:
    if request.param == "neo4j":
        if not all(os.environ.get(name) for name in NEO4J_ENV):
            pytest.skip("No Neo4j test server configured (KG_TEST_NEO4J_URI, _USER, _PASSWORD)")
        pytest.importorskip("neo4j")
    return request.param


@pytest.fixture(params=[True, False], ids=["micro-batching", "no-batching"])
def rig(request, backend, tmp_path) -> Iterator[FlowRig]:
    rig = FlowRig(root=tmp_path, backend=backend, micro_batching=request.param)
    yield rig
    if backend == "neo4j":
        from neo4j import GraphDatabase

        with GraphDatabase.driver(
            os.environ["KG_TEST_NEO4J_URI"],
            auth=(os.environ["KG_TEST_NEO4J_USER"], os.environ["KG_TEST_NEO4J_PASSWORD"]),
        ) as driver:
            driver.execute_query("MATCH (n {namespace: $ns}) DETACH DELETE n", ns=rig.namespace)


def succeeded(result: subprocess.CompletedProcess) -> None:
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]


def test_incremental_edit_delete_and_reappearance_keep_the_graph_in_step(rig):
    rig.write("a.txt", "Alpha document about Acme Corp.\n")
    rig.write("b.txt", "Beta document about Beta Holdings.\n")
    succeeded(rig.run())
    first = rig.stored()
    assert sorted(first.values()) == ["Alpha document about Acme Corp.", "Beta document about Beta Holdings."]

    # One document is edited and the other disappears: replacement and a deletion-only cleanup in one run.
    rig.write("a.txt", "Alpha document edited.\n")
    (rig.docs / "b.txt").unlink()
    succeeded(rig.run())
    assert sorted(rig.stored().values()) == ["Alpha document edited."]

    # The deleted document comes back as new input.
    rig.write("b.txt", "Beta document about Beta Holdings.\n")
    succeeded(rig.run())
    assert sorted(rig.stored().values()) == ["Alpha document edited.", "Beta document about Beta Holdings."]


def test_deletion_only_run_removes_the_document_without_any_new_input(rig):
    rig.write("a.txt", "Alpha document about Acme Corp.\n")
    rig.write("b.txt", "Beta document about Beta Holdings.\n")
    succeeded(rig.run())

    (rig.docs / "b.txt").unlink()
    result = rig.run()

    succeeded(result)
    assert sorted(rig.stored().values()) == ["Alpha document about Acme Corp."]
    # A second identical run has nothing left to delete and must not fail.
    succeeded(rig.run())
    assert sorted(rig.stored().values()) == ["Alpha document about Acme Corp."]


def test_a_bounded_listing_leaves_unlisted_documents_in_the_graph(rig):
    rig.write("a.txt", "Alpha document about Acme Corp.\n")
    rig.write("b.txt", "Beta document about Beta Holdings.\n")
    succeeded(rig.run())

    rig.max_files = 1
    succeeded(rig.run())

    assert len(rig.stored()) == 2


class TestFailedUpsertsAreRetried:
    """A document that fails after or in the graph write is not saved as processed, so the next run repairs it."""

    def test_a_failed_graph_write_leaves_the_document_out_until_the_rerun(self, rig):
        rig.write("a.txt", "Alpha document about Acme Corp.\n")
        rig.write("b.txt", "Beta document about Beta Holdings.\n")
        rig.inject = "graph:a.txt"
        rig.run()
        assert sorted(rig.stored().values()) == ["Beta document about Beta Holdings."]
        untouched = rig.stamps()["b.txt"]

        rig.inject = None
        succeeded(rig.run())

        assert sorted(rig.stored().values()) == [
            "Alpha document about Acme Corp.",
            "Beta document about Beta Holdings.",
        ]
        assert rig.stamps()["b.txt"] == untouched

    def test_a_failed_document_set_upsert_makes_only_that_document_run_again(self, rig):
        rig.document_set = True
        rig.write("a.txt", "Alpha document about Acme Corp.\n")
        rig.write("b.txt", "Beta document about Beta Holdings.\n")
        rig.inject = "document_set:a.txt"
        rig.run()
        first = rig.stamps()
        assert set(first) == {"a.txt", "b.txt"}

        rig.inject = None
        succeeded(rig.run())

        second = rig.stamps()
        assert second["a.txt"] != first["a.txt"]
        assert second["b.txt"] == first["b.txt"]


def test_a_failed_cleanup_fails_the_run_and_the_next_run_still_deletes(rig):
    rig.write("a.txt", "Alpha document about Acme Corp.\n")
    rig.write("b.txt", "Beta document about Beta Holdings.\n")
    succeeded(rig.run())
    (rig.docs / "b.txt").unlink()

    rig.inject = "delete:-"
    failed = rig.run()

    assert "status=Failed" in failed.stdout + failed.stderr
    assert len(rig.stored()) == 2
    # The soft-delete mark was reverted rather than purged, so the document is found missing again.
    rig.inject = None
    succeeded(rig.run())
    assert sorted(rig.stored().values()) == ["Alpha document about Acme Corp."]
