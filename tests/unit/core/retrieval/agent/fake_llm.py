# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""A scripted chat model and tool builders for the agent loop tests."""

import json
import threading
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, ConfigDict

from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.ports.llm_tool_calling_port import LLMToolCallingPort, ToolCall, ToolChatReply
from docpipe.core.retrieval.agent.agent_tool import AgentTool, ToolOutcome
from docpipe.core.retrieval.application.agent_host_settings import AgentLimits


def call(name: str, *, arguments: dict[str, Any] | str | None = None, call_id: str | None = None) -> ToolCall:
    raw = arguments if isinstance(arguments, str) else json.dumps(arguments or {})
    return ToolCall(id=call_id or f"call-{name}", name=name, arguments=raw)


def asks(*calls: ToolCall, input_tokens: int = 10, output_tokens: int = 2) -> ToolChatReply:
    return ToolChatReply(content=None, tool_calls=calls, input_tokens=input_tokens, output_tokens=output_tokens)


def says(text: str | None, *, input_tokens: int = 10, output_tokens: int = 5) -> ToolChatReply:
    return ToolChatReply(content=text, tool_calls=(), input_tokens=input_tokens, output_tokens=output_tokens)


class ScriptedLLM(LLMToolCallingPort):
    """Plays the replies in order and records the messages and tools of every request.

    A reply that is an exception is raised. After the script ends it keeps repeating ``fallback``.
    """

    def __init__(self, *replies: ToolChatReply | Exception, fallback: ToolChatReply | None = None) -> None:
        self._replies = list(replies)
        self._fallback = fallback
        self.requests: list[dict[str, Any]] = []
        self.on_call: Callable[[], None] | None = None

    def chat_with_tools(self, *, messages, tools, **kwargs):
        self.requests.append({"messages": messages, "tools": tools, "kwargs": kwargs})
        reply = self._replies.pop(0) if self._replies else self._fallback
        if self.on_call is not None:
            self.on_call()
        if reply is None:
            raise AssertionError("the script ran out of replies")
        if isinstance(reply, Exception):
            raise reply
        return reply

    @property
    def calls(self) -> int:
        return len(self.requests)


def looks_then(answer: str) -> ScriptedLLM:
    """A model that calls ``describe_library`` and then answers."""
    return ScriptedLLM(asks(call("describe_library")), says(answer))


class NoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class OneArgument(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    query: str


class FakeTool:
    """An agent tool that returns ``outcome`` (or calls it with the arguments) and records every call."""

    def __init__(
        self,
        name: str = "vector_search",
        *,
        outcome: ToolOutcome | Callable[..., ToolOutcome] | None = None,
        takes_query: bool = False,
    ) -> None:
        self.name = name
        self.calls: list[Any] = []
        self._outcome = outcome
        self.agent_tool = AgentTool.typed(
            name=name,
            description=f"the {name} tool",
            arguments=OneArgument if takes_query else NoArguments,
            handler=self._handle,
        )

    def _handle(self, *, arguments: Any, deadline: CallDeadline) -> ToolOutcome:
        self.calls.append(arguments)
        if callable(self._outcome):
            return self._outcome(arguments=arguments, deadline=deadline)
        return self._outcome or ToolOutcome(items=[hit_item("d1")])


def hit_item(document_id: str, *, text: str = "passage", score: float = 1.0, set_id: str = "set-1") -> dict[str, Any]:
    return {"document_set_id": set_id, "document_id": document_id, "text": text, "score": score}


def limits(**overrides: int) -> AgentLimits:
    defaults = {
        "max_llm_calls": 8,
        "max_tool_calls": 12,
        "max_elapsed_ms": 120_000,
        "max_tool_result_chars": 8_000,
        "max_synthesis_chars": 30_000,
        "synthesis_reserve_ms": 15_000,
    }
    return AgentLimits(**{**defaults, **overrides})


class Gate:
    """Blocks a fake model call until the test opens it."""

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.open = threading.Event()

    def __call__(self) -> None:
        self.entered.set()
        self.open.wait(timeout=5)


def change_before_the_answer(llm: ScriptedLLM, change: Callable[[], Any]) -> None:
    """Run ``change`` after the first tool results and before the model answers."""
    llm.on_call = lambda: change() if llm.calls == 2 else None
