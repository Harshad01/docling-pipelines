# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The watsonx and LiteLLM adapters expose the native tool-calling port and delegate to their client."""

from unittest.mock import MagicMock, patch

from docpipe.core.adapters.litellm import LiteLLMAdapter
from docpipe.core.adapters.watsonx import WatsonXAdapter
from docpipe.core.ports.llm_tool_calling_port import LLMToolCallingPort, ToolChatReply

REPLY = ToolChatReply(content="Done.", tool_calls=())


def test_litellm_adapter_delegates_to_its_client():
    adapter = LiteLLMAdapter(model_name="gpt-4", api_key="test-key")  # pragma: allowlist secret
    with patch.object(adapter.client, "chat_with_tools", return_value=REPLY) as client_call:
        reply = adapter.chat_with_tools(messages=[{"role": "user", "content": "hi"}], tools=[], timeout=3)

    assert isinstance(adapter, LLMToolCallingPort)
    assert reply is REPLY
    client_call.assert_called_once_with(messages=[{"role": "user", "content": "hi"}], tools=[], timeout=3)


def test_watsonx_adapter_delegates_to_its_client(monkeypatch):
    monkeypatch.setattr("docpipe.integrations.watsonx.client.IAMTokenManager", MagicMock())
    adapter = WatsonXAdapter(
        model_name="ibm/granite",
        api_key="key",  # pragma: allowlist secret
        container_id="project-1",
        api_base="https://wx.test",
    )
    with patch.object(adapter.client, "chat_with_tools", return_value=REPLY) as client_call:
        reply = adapter.chat_with_tools(messages=[{"role": "user", "content": "hi"}], tools=[])

    assert isinstance(adapter, LLMToolCallingPort)
    assert reply is REPLY
    client_call.assert_called_once_with(messages=[{"role": "user", "content": "hi"}], tools=[])
