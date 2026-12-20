# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for ``WatsonXClient.chat_with_tools``. The REST client is a mock, so no request leaves the process."""

from unittest.mock import MagicMock, patch

import pytest

from docpipe.exceptions.docpipe_exceptions import ConfigurationError, ExternalServiceError
from docpipe.integrations.watsonx.client import WatsonXClient

TOOLS = [{"type": "function", "function": {"name": "vector_search", "description": "d", "parameters": {}}}]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr("docpipe.integrations.watsonx.client.IAMTokenManager", MagicMock())
    return WatsonXClient(
        model_name="ibm/granite",
        api_key="key",  # pragma: allowlist secret
        container_id="project-1",
        api_base="https://wx.test",
        timeout=60,
    )


def rest_client_returning(*, message, usage=None):
    rest_client = MagicMock()
    rest_client.call_rest_json.return_value = {"choices": [{"message": message}], "usage": usage or {}}
    return rest_client


def sent_payload(rest_client):
    return rest_client.call_rest_json.call_args.kwargs["json_data"]


class TestChatWithTools:
    def test_sends_tools_and_returns_the_tool_calls(self, client):
        rest_client = rest_client_returning(
            message={
                "tool_calls": [
                    {"id": "c1", "type": "function", "function": {"name": "vector_search", "arguments": "{}"}}
                ]
            },
            usage={"prompt_tokens": 9, "completion_tokens": 3},
        )
        with patch.object(client, "_get_rest_client", return_value=rest_client):
            reply = client.chat_with_tools([{"role": "user", "content": "hi"}], TOOLS)

        assert sent_payload(rest_client)["tools"] == TOOLS
        assert [(c.id, c.name, c.arguments) for c in reply.tool_calls] == [("c1", "vector_search", "{}")]
        assert (reply.input_tokens, reply.output_tokens) == (9, 3)

    def test_tool_answers_keep_their_call_id_and_user_text_uses_the_content_array(self, client):
        rest_client = rest_client_returning(message={"content": "Done."})
        messages = [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function"}]},
            {"role": "tool", "tool_call_id": "c1", "content": "{}"},
        ]
        with patch.object(client, "_get_rest_client", return_value=rest_client):
            client.chat_with_tools(messages, TOOLS)

        sent = sent_payload(rest_client)["messages"]
        assert sent[0] == {"role": "user", "content": [{"type": "text", "text": "hi"}]}
        assert sent[2] == {"role": "tool", "tool_call_id": "c1", "content": "{}"}

    def test_empty_tool_list_sends_no_tools(self, client):
        rest_client = rest_client_returning(message={"content": "Done."})
        with patch.object(client, "_get_rest_client", return_value=rest_client):
            reply = client.chat_with_tools([{"role": "user", "content": "hi"}], [])

        assert "tools" not in sent_payload(rest_client)
        assert (reply.content, reply.tool_calls) == ("Done.", ())

    def test_timeout_can_only_lower_the_client_time_limit(self, client):
        rest_client = rest_client_returning(message={"content": "x"})
        with patch.object(client, "_get_rest_client", return_value=rest_client):
            client.chat_with_tools([{"role": "user", "content": "hi"}], [], timeout=5)
            client.chat_with_tools([{"role": "user", "content": "hi"}], [], timeout=600)

        limits = [call.kwargs["json_data"]["time_limit"] for call in rest_client.call_rest_json.call_args_list]
        assert limits == [5000, 60000]

    def test_failure_is_one_request_without_retry_and_hides_the_provider_text(self, client):
        rest_client = MagicMock()
        rest_client.call_rest_json.side_effect = RuntimeError("secret host http://internal")
        with patch.object(client, "_get_rest_client", return_value=rest_client):
            with pytest.raises(ExternalServiceError) as raised:
                client.chat_with_tools([{"role": "user", "content": "hi"}], TOOLS)

        assert rest_client.call_rest_json.call_count == 1
        assert "internal" not in str(raised.value)

    def test_empty_messages_are_refused(self, client):
        with pytest.raises(ConfigurationError, match="non-empty list"):
            client.chat_with_tools([], TOOLS)
