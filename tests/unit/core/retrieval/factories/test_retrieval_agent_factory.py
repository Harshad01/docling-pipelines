# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the retrieval agent factory: when the agent is built and when it stays off."""

import logging
from unittest.mock import MagicMock

import pytest

from docpipe.core.adapters.llm_adapter_factory import LLMAdapterFactory
from docpipe.core.retrieval.agent.agent_runner import RetrievalAgentRunner
from docpipe.core.retrieval.agent.extension import AgentExtension, ExtensionRun
from docpipe.core.retrieval.factories.retrieval_agent_factory import RetrievalAgentFactory
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader
from tests.unit.core.retrieval.agent.fake_llm import ScriptedLLM
from tests.unit.core.retrieval.vector_fakes import FakeResolver

RETRIEVAL = {
    "enabled": True,
    "agent": {"enabled": True, "max_llm_calls": 5},
    "llm": {"provider": "litellm", "model_id": "chat-1", "provider_config": {"api_key": "${AGENT_LLM_KEY}"}},
    "vector_stores": {"opensearch": {"host": "search.internal"}},
    "embeddings": {"default_provider": "litellm", "allowed_models": {"litellm": ["embed-1"]}},
}


@pytest.fixture(autouse=True)
def _config(monkeypatch):
    monkeypatch.setenv("AGENT_LLM_KEY", "key-from-env")
    DocpipeConfigLoader.reset()
    yield
    DocpipeConfigLoader.reset()


@pytest.fixture
def create_adapter(monkeypatch):
    adapter = ScriptedLLM()
    factory = MagicMock(return_value=adapter)
    monkeypatch.setattr(LLMAdapterFactory, "create_inference_adapter", factory)
    factory.adapter = adapter
    return factory


def create(*, retrieval=RETRIEVAL, extension=None, resolver_factory=None):
    DocpipeConfigLoader._config = {} if retrieval is None else {"retrieval": retrieval}
    return RetrievalAgentFactory.create(
        resolver_factory=resolver_factory or (lambda: FakeResolver()),
        reserved_principals=frozenset({"<local-principal>"}),
        extension=extension,
    )


def test_a_configured_agent_is_built_with_the_expanded_provider_config_and_the_configured_budgets(create_adapter):
    runner = create()

    assert isinstance(runner, RetrievalAgentRunner)
    create_adapter.assert_called_once_with(
        provider="litellm", model_id="chat-1", provider_config={"api_key": "key-from-env"}
    )
    assert runner._limits.max_llm_calls == 5


def test_the_extension_is_passed_to_the_runner(create_adapter):
    extension = AgentExtension(start_run=lambda request, deadline: ExtensionRun())

    assert create(extension=extension)._extension is extension


@pytest.mark.parametrize(
    "retrieval",
    [
        pytest.param(None, id="no-retrieval-block"),
        pytest.param({**RETRIEVAL, "enabled": False}, id="retrieval-off"),
        pytest.param({**RETRIEVAL, "agent": {"enabled": False}}, id="agent-off"),
    ],
)
def test_a_disabled_agent_is_not_built_and_touches_nothing(create_adapter, retrieval):
    resolver_factory = MagicMock()

    assert create(retrieval=retrieval, resolver_factory=resolver_factory) is None
    create_adapter.assert_not_called()
    resolver_factory.assert_not_called()


@pytest.mark.parametrize("llm", [{}, {"provider": "litellm"}, {"model_id": "chat-1"}, {"provider": "", "model_id": ""}])
def test_an_agent_without_a_model_stays_off(create_adapter, llm, caplog):
    with caplog.at_level(logging.WARNING):
        assert create(retrieval={**RETRIEVAL, "llm": llm}) is None

    create_adapter.assert_not_called()


def test_a_model_adapter_that_cannot_call_tools_keeps_the_agent_off(monkeypatch):
    monkeypatch.setattr(LLMAdapterFactory, "create_inference_adapter", MagicMock(return_value=object()))

    assert create() is None


def test_an_unset_credential_reference_keeps_the_agent_off_without_leaking_it(create_adapter, monkeypatch, caplog):
    monkeypatch.delenv("AGENT_LLM_KEY")

    with caplog.at_level(logging.DEBUG):
        assert create() is None

    assert "AGENT_LLM_KEY" not in caplog.text
    create_adapter.assert_not_called()


def test_a_failing_build_stays_off_and_logs_only_the_error_type(create_adapter, caplog):
    def broken():
        raise RuntimeError("password=hunter2")

    with caplog.at_level(logging.DEBUG):
        assert create(resolver_factory=broken) is None

    assert "RuntimeError" in caplog.text
    assert "hunter2" not in caplog.text
