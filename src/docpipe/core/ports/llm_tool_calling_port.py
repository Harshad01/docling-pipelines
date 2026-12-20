# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Native tool calling for chat models: tool schemas in, tool calls out.

Stand-in seam of the interim retrieval agent host. The chat adapters return message text only, so this
port adds the smallest bridge the agent loop needs. A later tool-calling port replaces this module.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ToolCall:
    """One call the model asked for. ``arguments`` is the raw JSON text, parsed and checked by the caller."""

    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class ToolChatReply:
    """One model turn: text, tool calls, or both. Token counts are 0 when the provider reports none."""

    content: str | None
    tool_calls: tuple[ToolCall, ...]
    input_tokens: int = 0
    output_tokens: int = 0

    def as_assistant_message(self) -> dict[str, Any]:
        """Return the turn as an assistant message for the next request, keeping each ``tool_call_id``."""
        message: dict[str, Any] = {"role": "assistant", "content": self.content}
        if self.tool_calls:
            message["tool_calls"] = [
                {"id": call.id, "type": "function", "function": {"name": call.name, "arguments": call.arguments}}
                for call in self.tool_calls
            ]
        return message


class LLMToolCallingPort(ABC):
    """Chat completion that can call tools.

    The answer to a tool call is a message ``{"role": "tool", "tool_call_id": <id>, "content": <text>}``.
    """

    @abstractmethod
    def chat_with_tools(
        self, *, messages: list[dict[str, Any]], tools: list[dict[str, Any]], **kwargs: Any
    ) -> ToolChatReply:
        """Run one chat turn. Exactly one provider request is made: there is no retry.

        Args:
            messages: Chat messages, including earlier assistant tool calls and their ``tool`` answers.
            tools: Function tools as ``{"type": "function", "function": {name, description, parameters}}``.
                An empty list sends no tools, so the model can only answer in text.
            **kwargs: ``timeout`` (seconds) bounds the request; other keys are provider parameters.

        Raises:
            Exception: Provider-specific errors, unchanged.
        """
        ...
