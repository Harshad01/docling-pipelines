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


@pytest.mark.parametrize(
    ("section", "named_in_log"),
    [
        (None, "retrieval in the server configuration"),
        ("graph_stores", "retrieval.graph_stores"),
        ("embeddings", "retrieval.embeddings"),
    ],
    ids=["retrieval", "graph_stores", "embeddings"],
)
@pytest.mark.parametrize("value", NOT_A_MAPPING)
def test_a_section_that_is_not_a_mapping_reads_as_empty(*, section, named_in_log, value, caplog):
    DocpipeConfigLoader._config = {"retrieval": value if section is None else {section: value}}

    with caplog.at_level(logging.WARNING, logger="docpipe"):
        config = RetrievalConfig.load()

    assert config.graph_stores == {}
    assert config.embeddings == {}
    # DocpipeConfigLoader already swaps a falsey retrieval root for its default, so no shape warning follows.
    warned = section is not None or bool(value)
    assert (named_in_log in caplog.text) is warned
    assert "leaked" not in caplog.text


def test_the_repr_hides_the_raw_settings():
    DocpipeConfigLoader._config = {
        "retrieval": {"graph_stores": {"neo4j": {"uri": "bolt://db:7687"}}, "embeddings": {"default_provider": "x"}}
    }

    assert "bolt://db:7687" not in repr(RetrievalConfig.load())


def test_vector_stores_and_llm_blocks_are_read_and_default_to_empty():
    DocpipeConfigLoader._config = {
        "retrieval": {"vector_stores": {"opensearch": {"host": "h"}}, "llm": {"provider": "litellm"}}
    }

    config = RetrievalConfig.load()

    assert config.vector_stores == {"opensearch": {"host": "h"}}
    assert config.llm == {"provider": "litellm"}

    DocpipeConfigLoader._config = {}
    assert (RetrievalConfig.load().vector_stores, RetrievalConfig.load().llm) == ({}, {})
