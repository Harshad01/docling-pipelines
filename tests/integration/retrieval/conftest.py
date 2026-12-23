# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Fixtures of the graph acceptance tests: an isolated data path and one graph target per backend."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import pytest

from docpipe.utils.infrastructure import DocpipeConfigLoader
from tests.integration.retrieval.acceptance_corpus import SET_SOURCES, World
from tests.integration.retrieval.graph_world import (
    GraphTarget,
    drop_neo4j_namespace,
    file_target,
    neo4j_configured,
    neo4j_target,
)

BACKENDS = ["file", "neo4j"]
NEO4J_SKIP = "set KG_TEST_NEO4J_URI, KG_TEST_NEO4J_USER and KG_TEST_NEO4J_PASSWORD to run against a live Neo4j"
NEO4J_OTHER_SKIP = "set KG_TEST_NEO4J_OTHER_URI and KG_TEST_NEO4J_OTHER_PASSWORD for the second Neo4j server"


def new_namespace() -> str:
    return f"f1-{uuid4().hex[:12]}"


@contextmanager
def graph_target(
    *, backend: str, root: Path, namespace: str | None = None, other: bool = False
) -> Iterator[GraphTarget]:
    """A graph of one backend; a Neo4j graph is removed again from the shared server afterwards."""
    namespace = namespace or new_namespace()
    if backend == "file":
        yield file_target(root=root, namespace=namespace, name=f"graph-{uuid4().hex[:6]}")
        return
    if not neo4j_configured(other=other):
        pytest.skip(NEO4J_OTHER_SKIP if other else NEO4J_SKIP)
    graph = neo4j_target(namespace=namespace, other=other)
    try:
        yield graph
    finally:
        drop_neo4j_namespace(target=graph)


@contextmanager
def isolated_data_path(*, root: Path) -> Iterator[None]:
    """Keep writer output and the config cache of one test or module away from every other one."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DOCPIPE_DATA_PATH", str(root / "data"))
        DocpipeConfigLoader.reset()
        try:
            yield
        finally:
            DocpipeConfigLoader.reset()


@pytest.fixture
def data_root(tmp_path: Path) -> Iterator[Path]:
    with isolated_data_path(root=tmp_path):
        yield tmp_path


@pytest.fixture(params=BACKENDS)
def backend(request: pytest.FixtureRequest) -> str:
    return request.param


@pytest.fixture
def target(backend: str, data_root: Path) -> Iterator[GraphTarget]:
    with graph_target(backend=backend, root=data_root) as graph:
        yield graph


@pytest.fixture
def build_world(target: GraphTarget, data_root: Path) -> Callable[..., World]:
    """Write the document sets of the given kinds (all by default) into this test's graph."""

    def build(*kinds: str) -> World:
        return World.build(root=data_root, target=target, kinds=kinds or tuple(SET_SOURCES))

    return build


@pytest.fixture(scope="module", params=BACKENDS)
def shared_world(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    """All four document sets in one graph, written once for the read-only tests of a module."""
    root = tmp_path_factory.mktemp("shared-world")
    with isolated_data_path(root=root), graph_target(backend=request.param, root=root) as graph:
        yield World.build(root=root, target=graph)
