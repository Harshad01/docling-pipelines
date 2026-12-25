# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The bounded tool-calling loop of the retrieval agent.

Every model call and every tool call is counted against ``AgentLimits``. There are no retries: a failed
model call ends the run. The last model call and ``synthesis_reserve_ms`` are kept for the final answer:
a model call or a tool call during exploration is cut off before the reserve, and only the final call may use it.

As long as no tool has run, nothing was read, so a text reply is not an answer. The model is reminded once.
"""

import asyncio
import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.ports.llm_tool_calling_port import LLMToolCallingPort, ToolCall, ToolChatReply
from docpipe.core.retrieval.agent.agent_tool import (
    INVALID_ARGUMENTS,
    TOOL_BUDGET_EXHAUSTED,
    UNKNOWN_TOOL,
    AgentTool,
    ToolOutcome,
)
from docpipe.core.retrieval.application.agent_host_settings import AgentLimits
from docpipe.core.retrieval.domain.agent_run import AgentBudget, AgentTraceStep
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()


@dataclass(frozen=True)
class ToolRecord:
    """What a tool delivered to the model, after trimming."""

    tool: str
    items: Sequence[Mapping[str, Any]]
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class LoopResult:
    """How the loop ended.

    ``incomplete`` is true when a tool reported it, a result was trimmed, or a budget ended exploration.
    ``answer`` is None when a model call failed or no time was left to ask for one.
    """

    answer: str | None
    records: tuple[ToolRecord, ...]
    trace: tuple[AgentTraceStep, ...]
    budget: AgentBudget
    incomplete: bool


@dataclass
class _RunState:
    """Counters of one run. Only the loop's own task touches it, so it needs no lock."""

    started_at: float
    llm_calls: int = 0
    tool_calls: int = 0
    # A call with an unknown name or bad arguments counts above, but runs no tool.
    tool_ran: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    delivered_chars: int = 0
    incomplete: bool = False
    records: list[ToolRecord] = field(default_factory=list)
    trace: list[AgentTraceStep] = field(default_factory=list)


class AgentLoop:
    """Runs the model against the tools until it answers or a budget ends exploration."""

    def __init__(
        self, *, llm: LLMToolCallingPort, limits: AgentLimits, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._llm = llm
        self._limits = limits
        self._clock = clock

    async def run(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        tool_reminder: str,
        synthesis_prompt: str,
        tools: Sequence[AgentTool],
        before_synthesis: Callable[[Sequence[ToolRecord], float], bool] | None = None,
        started_at: float | None = None,
    ) -> LoopResult:
        """Run the loop. Cancelling the task stops it at the next await, before any further call is made.

        ``before_synthesis`` runs in a worker thread with what the tools delivered and the seconds it may
        take: half of the time left, so that the answer call keeps the rest. False skips the final answer
        call and ends the run incomplete. ``started_at`` is the reading of the loop's clock when the run
        began, for a caller that spent time before the loop started.
        """
        state = _RunState(started_at=self._clock() if started_at is None else started_at)
        tools_by_name = {tool.name: tool for tool in tools}
        schemas = [tool.as_schema() for tool in tools]
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        # A turn with no text and no tool call hands over to the final answer call.
        empty_turn = False
        reminded = False
        while not empty_turn and self._may_explore(state=state):
            reply = await self._ask(
                state=state, messages=messages, schemas=schemas, seconds=self._exploration_seconds(state=state)
            )
            if reply is None:
                return self._finish(state=state, answer=None)
            messages.append(reply.as_assistant_message())
            if reply.content and not reply.tool_calls:
                if state.tool_ran:
                    return self._finish(state=state, answer=reply.content)
                if reminded or not self._may_explore(state=state):
                    break
                reminded = True
                messages.append({"role": "user", "content": tool_reminder})
                continue
            empty_turn = not reply.tool_calls
            for call in reply.tool_calls:
                messages.append(await self._answer_call(state=state, call=call, tools_by_name=tools_by_name))
        if not empty_turn or not state.tool_ran:
            state.incomplete = True
        if not self._may_synthesize(state=state):
            state.incomplete = True
            return self._finish(state=state, answer=None)
        if before_synthesis is not None:
            seconds = self._remaining_seconds(state=state) / 2
            if not await asyncio.to_thread(before_synthesis, tuple(state.records), seconds):
                state.incomplete = True
                return self._finish(state=state, answer=None)
        messages.append({"role": "user", "content": synthesis_prompt})
        reply = await self._ask(
            state=state, messages=messages, schemas=[], seconds=self._remaining_seconds(state=state)
        )
        return self._finish(state=state, answer=(reply.content or None) if reply else None)

    def _may_explore(self, *, state: _RunState) -> bool:
        """Exploration needs a spare model call, a spare tool call and time left beyond the reserve."""
        return (
            state.llm_calls < self._limits.max_llm_calls - 1
            and state.tool_calls < self._limits.max_tool_calls
            and self._elapsed_ms(state=state) < self._limits.max_elapsed_ms - self._limits.synthesis_reserve_ms
        )

    def _may_synthesize(self, *, state: _RunState) -> bool:
        """The final answer needs a model call and any time at all."""
        return (
            state.llm_calls < self._limits.max_llm_calls and self._elapsed_ms(state=state) < self._limits.max_elapsed_ms
        )

    async def _ask(
        self, *, state: _RunState, messages: list[dict[str, Any]], schemas: list[dict[str, Any]], seconds: float
    ) -> ToolChatReply | None:
        """Make one counted model call that gets ``seconds`` at most; it is never retried.

        None means the call failed. A call that used up all its time gives an empty turn instead, so exploration
        ends and the final answer is still asked for.
        """
        if seconds <= 0:
            return None
        state.llm_calls += 1
        started = self._clock()
        try:
            reply = await asyncio.wait_for(
                asyncio.to_thread(self._llm.chat_with_tools, messages=list(messages), tools=schemas, timeout=seconds),
                timeout=seconds,
            )
        except Exception as exc:
            # Only the type is logged: the message may carry a host, a model name or a credential.
            logger.error("A model call of the retrieval agent failed: %s", type(exc).__name__)
            if self._clock() - started < seconds:
                return None
            state.incomplete = True
            return ToolChatReply(content=None, tool_calls=())
        state.input_tokens += reply.input_tokens
        state.output_tokens += reply.output_tokens
        return reply

    async def _answer_call(
        self, *, state: _RunState, call: ToolCall, tools_by_name: Mapping[str, AgentTool]
    ) -> dict[str, Any]:
        """Return the ``tool`` message that pairs with ``call``. Every call gets one, run or not."""
        if state.tool_calls >= self._limits.max_tool_calls:
            state.incomplete = True
            return self._tool_message(call=call, content=ToolOutcome.failed(error=TOOL_BUDGET_EXHAUSTED).to_json())
        state.tool_calls += 1
        tool = tools_by_name.get(call.name)
        arguments = self._parse_arguments(raw=call.arguments)
        started = self._clock()
        if tool is None:
            outcome = ToolOutcome.failed(error=UNKNOWN_TOOL)
        elif arguments is None:
            outcome = ToolOutcome.failed(error=INVALID_ARGUMENTS)
        else:
            outcome = await self._execute(state=state, tool=tool, arguments=arguments)
        state.tool_ran = state.tool_ran or outcome.error is None
        delivered = self._fit(state=state, outcome=outcome)
        content = delivered.to_json()
        state.delivered_chars += len(content)
        state.incomplete = state.incomplete or delivered.incomplete
        if tool is not None:
            state.records.append(ToolRecord(tool=tool.name, items=delivered.items, reasons=delivered.reasons))
            state.trace.append(
                AgentTraceStep(
                    step=len(state.trace) + 1,
                    tool=tool.name,
                    item_count=len(delivered.items),
                    incomplete=delivered.incomplete,
                    duration_ms=int((self._clock() - started) * 1000),
                )
            )
        return self._tool_message(call=call, content=content)

    async def _execute(self, *, state: _RunState, tool: AgentTool, arguments: Mapping[str, Any]) -> ToolOutcome:
        """Run a tool in a worker thread within its deadline; a timeout or failure gives an incomplete outcome."""
        seconds = self._exploration_seconds(state=state)
        if seconds <= 0:
            return ToolOutcome(incomplete=True, reasons=("deadline",))
        deadline = CallDeadline.start(remaining_seconds=seconds)
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(tool.run, raw_arguments=arguments, deadline=deadline),
                timeout=max(deadline.remaining(), 0.001),
            )
        except TimeoutError:
            return ToolOutcome(incomplete=True, reasons=("deadline",))
        except Exception as exc:
            # Only the type is logged: the message may carry a path, a host or document text.
            logger.warning("A tool call of the retrieval agent failed: %s", type(exc).__name__)
            return ToolOutcome(incomplete=True, reasons=("unavailable",))

    def _fit(self, *, state: _RunState, outcome: ToolOutcome) -> ToolOutcome:
        """Drop whole trailing items until the result fits the per-result and the total character caps.

        A call always gets an answer, so a spent cap still delivers the empty envelope (about 60 characters).
        """
        allowed = min(self._limits.max_tool_result_chars, self._limits.max_synthesis_chars - state.delivered_chars)
        if len(outcome.to_json()) <= allowed:
            return outcome
        kept = list(outcome.items)
        while True:
            candidate = replace(
                outcome,
                items=tuple(kept),
                incomplete=True,
                reasons=tuple(dict.fromkeys((*outcome.reasons, "output_limit"))),
            )
            if not kept or len(candidate.to_json()) <= allowed:
                return candidate
            if len(kept) == 1 and "document_name" in kept[0]:
                # The only item is worth more without its name than not at all.
                kept[0] = {key: value for key, value in kept[0].items() if key != "document_name"}
            else:
                kept.pop()

    def _finish(self, *, state: _RunState, answer: str | None) -> LoopResult:
        """Freeze the counters of the run into its result."""
        return LoopResult(
            answer=answer,
            records=tuple(state.records),
            trace=tuple(state.trace),
            budget=AgentBudget(
                llm_calls=state.llm_calls,
                max_llm_calls=self._limits.max_llm_calls,
                tool_calls=state.tool_calls,
                max_tool_calls=self._limits.max_tool_calls,
                input_tokens=state.input_tokens,
                output_tokens=state.output_tokens,
                elapsed_ms=self._elapsed_ms(state=state),
                max_elapsed_ms=self._limits.max_elapsed_ms,
            ),
            incomplete=state.incomplete,
        )

    def _elapsed_ms(self, *, state: _RunState) -> int:
        """Time since the run began, which may be before the loop started."""
        return int((self._clock() - state.started_at) * 1000)

    def _remaining_seconds(self, *, state: _RunState) -> float:
        """Time left for the whole run, with the synthesis reserve."""
        return (self._limits.max_elapsed_ms - self._elapsed_ms(state=state)) / 1000

    def _exploration_seconds(self, *, state: _RunState) -> float:
        """Time left for a model or tool call during exploration, which may not touch the synthesis reserve."""
        return self._remaining_seconds(state=state) - self._limits.synthesis_reserve_ms / 1000

    @staticmethod
    def _parse_arguments(*, raw: str) -> Mapping[str, Any] | None:
        """Parse the model's JSON arguments; None when they are not a JSON object."""
        try:
            parsed = json.loads(raw)
        except (ValueError, TypeError):
            return None
        return parsed if isinstance(parsed, dict) else None

    @staticmethod
    def _tool_message(*, call: ToolCall, content: str) -> dict[str, Any]:
        """The chat message that answers ``call``."""
        return {"role": "tool", "tool_call_id": call.id, "content": content}
