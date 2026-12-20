# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the stand-in retrieval config reader."""

import pytest

from docpipe.core.retrieval.application.retrieval_config import RetrievalConfig
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader


@pytest.fixture(autouse=True)
def _restore_config():
    DocpipeConfigLoader.reset()
    yield
    DocpipeConfigLoader.reset()


def test_blocks_are_empty_without_a_retrieval_section():
    DocpipeConfigLoader._config = {}

    config = RetrievalConfig.load()

    assert config.graph_stores == {}
    assert config.embeddings == {}


def test_blocks_are_read_from_the_retrieval_section():
    graph_stores = {"neo4j": {"default": {"uri": "bolt://db:7687"}}}
    embeddings = {"default_provider": "litellm", "allowed_models": {"litellm": ["*"]}}
    DocpipeConfigLoader._config = {"retrieval": {"graph_stores": graph_stores, "embeddings": embeddings}}

    config = RetrievalConfig.load()

    assert config.graph_stores == graph_stores
    assert config.embeddings == embeddings


def test_null_blocks_read_as_empty():
    DocpipeConfigLoader._config = {"retrieval": {"enabled": True, "graph_stores": None, "embeddings": None}}

    config = RetrievalConfig.load()

    assert config.graph_stores == {}
    assert config.embeddings == {}
