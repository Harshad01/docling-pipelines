# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the embedding allowlist."""

import logging

import pytest

from docpipe.core.retrieval.domain.embedding_allowlist import EmbeddingAllowlist
from tests.unit.core.retrieval.config_shapes import NOT_A_MAPPING

CONFIG = {
    "default_provider": "litellm",
    "allowed_models": {"watsonx": ["ibm/slate-125m"], "litellm": ["*"]},
}


@pytest.mark.parametrize(
    ("provider", "model_id", "expected"),
    [
        ("watsonx", "ibm/slate-125m", True),
        ("watsonx", "ibm/other", False),
        ("litellm", "any/model", True),
        (None, "any/model", True),
        ("huggingface", "any/model", False),
        ("litellm", None, False),
        ("litellm", "", False),
        ("", "any/model", False),
    ],
    ids=[
        "exact_entry",
        "model_not_listed",
        "wildcard_entry",
        "null_provider_uses_default",
        "provider_without_entry",
        "null_model_id_even_with_wildcard",
        "empty_model_id",
        "empty_provider_is_not_null",
    ],
)
def test_allows(*, provider, model_id, expected):
    allowlist = EmbeddingAllowlist.from_config(embeddings=CONFIG)

    assert allowlist.allows(provider=provider, model_id=model_id) is expected


def test_a_null_provider_is_not_allowed_without_a_default_provider():
    allowlist = EmbeddingAllowlist.from_config(embeddings={"allowed_models": {"litellm": ["*"]}})

    assert allowlist.allows(provider=None, model_id="any/model") is False


@pytest.mark.parametrize("embeddings", [{}, {"allowed_models": None}, {"allowed_models": {}}])
def test_a_missing_allowlist_allows_nothing(embeddings):
    allowlist = EmbeddingAllowlist.from_config(embeddings=embeddings)

    assert allowlist.allows(provider="litellm", model_id="any/model") is False


@pytest.mark.parametrize("embeddings", NOT_A_MAPPING)
def test_an_embeddings_section_that_is_not_a_mapping_allows_nothing(*, embeddings, caplog):
    with caplog.at_level(logging.WARNING):
        allowlist = EmbeddingAllowlist.from_config(embeddings=embeddings)

    assert allowlist.allows(provider="litellm", model_id="any/model") is False
    assert "retrieval.embeddings" in caplog.text
    assert "leaked" not in caplog.text


@pytest.mark.parametrize(
    "allowed_models",
    [[], "", 0, False],
    ids=["empty_list", "empty_str", "zero", "false"],
)
def test_a_wrong_type_falsey_allowlist_is_rejected_not_read_as_absent(allowed_models):
    with pytest.raises(ValueError, match=r"retrieval\.embeddings\.allowed_models"):
        EmbeddingAllowlist.from_config(embeddings={"allowed_models": allowed_models})


@pytest.mark.parametrize(
    "embeddings",
    [
        {"allowed_models": ["litellm"]},
        {"allowed_models": {"litellm": "*"}},
        {"allowed_models": {"litellm": [1]}},
        {"allowed_models": {"litellm": None}},
        {"default_provider": 3},
    ],
    ids=["not_a_map", "models_not_a_list", "model_not_a_string", "null_models", "default_provider_not_a_string"],
)
def test_a_malformed_block_is_rejected(embeddings):
    with pytest.raises(ValueError, match=r"retrieval\.embeddings"):
        EmbeddingAllowlist.from_config(embeddings=embeddings)


def test_an_empty_provider_is_allowed_only_when_the_allowlist_names_it():
    allowlist = EmbeddingAllowlist.from_config(
        embeddings={"default_provider": "litellm", "allowed_models": {"litellm": ["*"], "": ["local/model"]}}
    )

    assert allowlist.allows(provider="", model_id="local/model") is True
    assert allowlist.allows(provider="", model_id="any/model") is False
