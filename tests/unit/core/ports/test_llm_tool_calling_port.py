# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the native tool-calling port types."""

from docpipe.core.ports.llm_tool_calling_port import ToolCall, ToolChatReply


class TestAsAssistantMessage:
    def test_text_only_turn_has_no_tool_calls_key(self):
        message = ToolChatReply(content="The answer.", tool_calls=()).as_assistant_message()

        assert message == {"role": "assistant", "content": "The answer."}

    def test_tool_calls_keep_their_ids_for_pairing(self):
        reply = ToolChatReply(
            content=None,
            tool_calls=(ToolCall(id="call-1", name="vector_search", arguments='{"query": "x"}'),),
        )

        assert reply.as_assistant_message() == {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call-1",
                    "type": "function",
                    "function": {"name": "vector_search", "arguments": '{"query": "x"}'},
                }
            ],
        }
