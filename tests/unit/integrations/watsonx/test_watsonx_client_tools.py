# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for ``WatsonXClient.chat_with_tools``.

``requests.Session.request`` is patched, below the retrying ``RestClient``, so each test counts the real
provider requests and no request leaves the process.
"""

import inspect
import json
import logging
from unittest.mock import MagicMock, patch

import pytest
import requests

from docpipe.exceptions.docpipe_exceptions import ConfigurationError, ExternalServiceError
from docpipe.integrations.watsonx.client import WatsonXClient

TOOLS = [{"type": "function", "function": {"name": "vector_search", "description": "d", "parameters": {}}}]
USER_HI = [{"role": "user", "content": "hi"}]
SESSION_REQUEST = "requests.Session.request"


@pytest.fixture
def client(monkeypatch):
    token_manager = MagicMock()
    token_manager.return_value.get_token.return_value = "iam-token"
    monkeypatch.setattr("docpipe.integrations.watsonx.client.IAMTokenManager", token_manager)
    return WatsonXClient(
        model_name="ibm/granite",
        api_key="key",  # pragma: allowlist secret
        container_id="project-1",
        api_base="https://wx.test",
        timeout=60,
    )


def provider_reply(*, message, usage=None) -> requests.Response:
    response = requests.Response()
    response.status_code = 200
    response._content = json.dumps({"choices": [{"message": message}], "usage": usage or {}}).encode()
    return response


def sent_payload(request) -> dict:
    return request.call_args.kwargs["json"]


class TestChatWithTools:
    def test_sends_tools_and_returns_the_tool_calls(self, client):
        reply_message = {
            "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "vector_search", "arguments": "{}"}}]
        }
        reply = provider_reply(message=reply_message, usage={"prompt_tokens": 9, "completion_tokens": 3})
        with patch(SESSION_REQUEST, autospec=True, return_value=reply) as request:
            result = client.chat_with_tools(messages=USER_HI, tools=TOOLS)

        assert sent_payload(request)["tools"] == TOOLS
        assert [(c.id, c.name, c.arguments) for c in result.tool_calls] == [("c1", "vector_search", "{}")]
        assert (result.input_tokens, result.output_tokens) == (9, 3)

    def test_tool_answers_keep_their_call_id_and_user_text_uses_the_content_array(self, client):
        messages = [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function"}]},
            {"role": "tool", "tool_call_id": "c1", "content": "{}"},
        ]
        with patch(SESSION_REQUEST, autospec=True, return_value=provider_reply(message={"content": "Done."})) as request:
            client.chat_with_tools(messages=messages, tools=TOOLS)

        sent = sent_payload(request)["messages"]
        assert sent[0] == {"role": "user", "content": [{"type": "text", "text": "hi"}]}
        assert sent[2] == {"role": "tool", "tool_call_id": "c1", "content": "{}"}

    def test_empty_tool_list_sends_no_tools(self, client):
        with patch(SESSION_REQUEST, autospec=True, return_value=provider_reply(message={"content": "Done."})) as request:
            result = client.chat_with_tools(messages=USER_HI, tools=[])

        assert "tools" not in sent_payload(request)
        assert (result.content, result.tool_calls) == ("Done.", ())

    def test_timeout_can_only_lower_the_client_limit_and_bounds_the_http_call(self, client):
        with patch(SESSION_REQUEST, autospec=True, return_value=provider_reply(message={"content": "x"})) as request:
            for timeout in (5, 600, 2.2):
                client.chat_with_tools(messages=USER_HI, tools=[], timeout=timeout)

        sent = [(call.kwargs["json"]["time_limit"], call.kwargs["timeout"]) for call in request.call_args_list]
        assert sent == [(5000, 5), (60000, 60), (2200, 3)]

    def test_a_refused_connection_makes_one_provider_request_and_hides_the_provider_text(self, client):
        refused = requests.exceptions.ConnectionError("secret host http://internal")
        with patch(SESSION_REQUEST, autospec=True, side_effect=refused) as request:
            with pytest.raises(ExternalServiceError) as raised:
                client.chat_with_tools(messages=USER_HI, tools=TOOLS)

        assert request.call_count == 1
        assert "internal" not in str(raised.value)

    def test_a_server_error_is_not_retried_either(self, client):
        failing = requests.Response()
        failing.status_code = 503
        with patch(SESSION_REQUEST, autospec=True, return_value=failing) as request:
            with pytest.raises(ExternalServiceError):
                client.chat_with_tools(messages=USER_HI, tools=TOOLS)

        assert request.call_count == 1

    def test_no_host_and_no_prompt_or_tool_text_reach_the_logs(self, client, caplog):
        messages = [
            {"role": "user", "content": "confidential question"},
            {"role": "tool", "tool_call_id": "c1", "content": "confidential passage"},
        ]
        with caplog.at_level(logging.DEBUG):
            with patch(SESSION_REQUEST, autospec=True, return_value=provider_reply(message={"content": "x"})):
                client.chat_with_tools(messages=messages, tools=TOOLS)

        logged = "\n".join(record.getMessage() for record in caplog.records)
        assert "wx.test" not in logged
        assert "confidential" not in logged

    def test_empty_messages_are_refused(self, client):
        with pytest.raises(ConfigurationError, match="non-empty list"):
            client.chat_with_tools(messages=[], tools=TOOLS)

    def test_messages_and_tools_are_keyword_only(self, client):
        parameters = inspect.signature(client.chat_with_tools).parameters

        assert parameters["messages"].kind is inspect.Parameter.KEYWORD_ONLY
        assert parameters["tools"].kind is inspect.Parameter.KEYWORD_ONLY
