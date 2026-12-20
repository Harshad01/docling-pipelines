# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the embedding allowlist."""

import pytest

from docpipe.core.retrieval.domain.embedding_allowlist import EmbeddingAllowlist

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
    ],
    ids=[
        "exact_entry",
        "model_not_listed",
        "wildcard_entry",
        "null_provider_uses_default",
        "provider_without_entry",
        "null_model_id_even_with_wildcard",
        "empty_model_id",
    ],
)
def test_allows(provider, model_id, expected):
    allowlist = EmbeddingAllowlist.from_config(embeddings=CONFIG)

    assert allowlist.allows(provider=provider, model_id=model_id) is expected


def test_a_null_provider_is_not_allowed_without_a_default_provider():
    allowlist = EmbeddingAllowlist.from_config(embeddings={"allowed_models": {"litellm": ["*"]}})

    assert allowlist.allows(provider=None, model_id="any/model") is False


@pytest.mark.parametrize("embeddings", [{}, {"allowed_models": None}, {"allowed_models": {}}])
def test_a_missing_allowlist_allows_nothing(embeddings):
    allowlist = EmbeddingAllowlist.from_config(embeddings=embeddings)

    assert allowlist.allows(provider="litellm", model_id="any/model") is False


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
