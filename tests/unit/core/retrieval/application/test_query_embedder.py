# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the query embedder: adapter reuse and credential expansion."""

import pytest

from docpipe.core.retrieval.application.query_embedder import QueryEmbedder


class RecordingAdapter:
    def generate_embeddings(self, *, text: str) -> list[float]:
        return [float(len(text))]


class AdapterFactory:
    def __init__(self) -> None:
        self.created: list[dict] = []

    def __call__(self, **kwargs):
        self.created.append(kwargs)
        return RecordingAdapter()


def test_the_adapter_is_built_once_per_provider_and_model_with_expanded_credentials(monkeypatch):
    monkeypatch.setenv("EMBED_KEY", "secret-from-env")
    factory = AdapterFactory()
    embedder = QueryEmbedder(
        providers={"litellm": {"api_base": "http://llm.test", "api_key": "${EMBED_KEY}"}}, create_adapter=factory
    )

    first = embedder.embed(provider="litellm", model_id="embed-1", text="abc")
    second = embedder.embed(provider="litellm", model_id="embed-1", text="abcd")
    embedder.embed(provider="litellm", model_id="embed-2", text="abc")

    assert (first, second) == ([3.0], [4.0])
    assert [call["model_id"] for call in factory.created] == ["embed-1", "embed-2"]
    expanded = {"api_base": "http://llm.test", "api_key": "secret-from-env"}  # pragma: allowlist secret
    assert factory.created[0]["provider_config"] == expanded


def test_an_unset_credential_reference_fails_instead_of_using_the_literal(monkeypatch):
    monkeypatch.delenv("MISSING_KEY", raising=False)
    embedder = QueryEmbedder(providers={"litellm": {"api_key": "${MISSING_KEY}"}}, create_adapter=AdapterFactory())

    with pytest.raises(ValueError):
        embedder.embed(provider="litellm", model_id="embed-1", text="abc")


def test_a_provider_without_a_block_gets_an_empty_config():
    factory = AdapterFactory()

    QueryEmbedder(providers=None, create_adapter=factory).embed(provider="litellm", model_id="embed-1", text="abc")

    assert factory.created[0]["provider_config"] == {}
