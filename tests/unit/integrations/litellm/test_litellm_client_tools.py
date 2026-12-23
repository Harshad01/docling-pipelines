# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for ``LiteLLMLLMClient.chat_with_tools``. ``litellm.completion`` is patched, so no provider is called."""

import inspect
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from docpipe.exceptions.docpipe_exceptions import ConfigurationError, ExternalServiceError
from docpipe.integrations.litellm.client import LiteLLMLLMClient

TOOLS = [{"type": "function", "function": {"name": "vector_search", "description": "d", "parameters": {}}}]
MESSAGES = [{"role": "user", "content": "hello"}]
USAGE = SimpleNamespace(prompt_tokens=11, completion_tokens=5)


def completion_reply(*, content=None, tool_calls=None, usage=USAGE):
    message = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)


def tool_call(*, call_id="call-1", name="vector_search", arguments='{"query": "x"}'):
    return SimpleNamespace(id=call_id, function=SimpleNamespace(name=name, arguments=arguments))


@pytest.fixture
def client():
    return LiteLLMLLMClient(model_name="gpt-4", api_key="test-key")  # pragma: allowlist secret


class TestChatWithTools:
    def test_sends_the_tool_schemas_and_returns_the_tool_calls(self, client):
        with patch.object(
            client.litellm, "completion", return_value=completion_reply(tool_calls=[tool_call()])
        ) as call:
            reply = client.chat_with_tools(messages=MESSAGES, tools=TOOLS, timeout=7)

        assert call.call_args.kwargs["tools"] == TOOLS
        assert call.call_args.kwargs["timeout"] == 7.0
        assert [(c.id, c.name, c.arguments) for c in reply.tool_calls] == [
            ("call-1", "vector_search", '{"query": "x"}')
        ]
        assert (reply.content, reply.input_tokens, reply.output_tokens) == (None, 11, 5)

    def test_text_answer_has_no_tool_calls(self, client):
        with patch.object(client.litellm, "completion", return_value=completion_reply(content="Done.")):
            reply = client.chat_with_tools(messages=MESSAGES, tools=TOOLS)

        assert (reply.content, reply.tool_calls) == ("Done.", ())

    def test_empty_tool_list_sends_no_tools(self, client):
        with patch.object(client.litellm, "completion", return_value=completion_reply(content="Done.")) as call:
            client.chat_with_tools(messages=MESSAGES, tools=[])

        assert "tools" not in call.call_args.kwargs

    def test_missing_usage_counts_as_zero(self, client):
        with patch.object(client.litellm, "completion", return_value=completion_reply(content="x", usage=None)):
            reply = client.chat_with_tools(messages=MESSAGES, tools=[])

        assert (reply.input_tokens, reply.output_tokens) == (0, 0)

    def test_failure_is_one_request_without_retry_and_hides_the_provider_text(self, client):
        with patch.object(
            client.litellm, "completion", side_effect=RuntimeError("secret host http://internal")
        ) as call:
            with pytest.raises(ExternalServiceError) as raised:
                client.chat_with_tools(messages=MESSAGES, tools=TOOLS)

        assert call.call_count == 1
        assert "internal" not in str(raised.value)

    def test_empty_messages_are_refused(self, client):
        with pytest.raises(ConfigurationError, match="non-empty list"):
            client.chat_with_tools(messages=[], tools=TOOLS)

    def test_messages_and_tools_are_keyword_only(self, client):
        parameters = inspect.signature(client.chat_with_tools).parameters

        assert parameters["messages"].kind is inspect.Parameter.KEYWORD_ONLY
        assert parameters["tools"].kind is inspect.Parameter.KEYWORD_ONLY

    def test_the_provider_library_is_told_not_to_retry(self, client):
        with patch.object(client.litellm, "completion", return_value=completion_reply(content="x")) as call:
            client.chat_with_tools(messages=MESSAGES, tools=[])

        assert (call.call_args.kwargs["num_retries"], call.call_args.kwargs["max_retries"]) == (0, 0)

    def test_a_retry_setting_in_the_client_config_cannot_turn_retries_back_on(self):
        client = LiteLLMLLMClient(model_name="gpt-4", api_key="test-key", num_retries=5)  # pragma: allowlist secret
        with patch.object(client.litellm, "completion", return_value=completion_reply(content="x")) as call:
            client.chat_with_tools(messages=MESSAGES, tools=[])

        assert call.call_args.kwargs["num_retries"] == 0
