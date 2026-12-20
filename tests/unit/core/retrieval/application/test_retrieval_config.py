# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the stand-in retrieval config reader."""

import logging

import pytest

from docpipe.core.retrieval.application.retrieval_config import RetrievalConfig
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader
from tests.unit.core.retrieval.config_shapes import NOT_A_MAPPING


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


@pytest.mark.parametrize("section", ["graph_stores", "embeddings"])
@pytest.mark.parametrize("value", NOT_A_MAPPING)
def test_a_block_that_is_not_a_mapping_reads_as_empty(*, section, value, caplog):
    DocpipeConfigLoader._config = {"retrieval": {section: value}}

    with caplog.at_level(logging.WARNING):
        config = RetrievalConfig.load()

    assert config.graph_stores == {}
    assert config.embeddings == {}
    assert f"retrieval.{section}" in caplog.text
    assert "leaked" not in caplog.text


@pytest.mark.parametrize("value", [["leaked-list-item"], "leaked-text", 7, True], ids=["list", "str", "int", "bool"])
def test_a_retrieval_section_that_is_not_a_mapping_reads_as_empty(*, value, caplog):
    DocpipeConfigLoader._config = {"retrieval": value}

    with caplog.at_level(logging.WARNING):
        config = RetrievalConfig.load()

    assert config.graph_stores == {}
    assert config.embeddings == {}
    assert "retrieval in the server configuration" in caplog.text
    assert "leaked" not in caplog.text


def test_the_repr_hides_the_raw_settings():
    DocpipeConfigLoader._config = {
        "retrieval": {"graph_stores": {"neo4j": {"uri": "bolt://db:7687"}}, "embeddings": {"default_provider": "x"}}
    }

    assert "bolt://db:7687" not in repr(RetrievalConfig.load())
