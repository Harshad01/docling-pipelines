# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Request and result of one interim retrieval agent run.

The run itself is injected into the host as an ``AgentRunCallback``; these types are the
whole contract between the host and the run.
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class AgentRunStatus(StrEnum):
    """Outcome of a finished run."""

    SUCCESS = "success"
    PARTIAL = "partial"
    ERROR = "error"


@dataclass(frozen=True)
class AgentRunRequest:
    """What the caller asked for, already validated and bound to its owner."""

    owner: str
    document_library_id: str
    query: str
    limit: int


@dataclass(frozen=True)
class VectorHit:
    """One vector hit. ``text`` and ``document_name`` are None when the index row does not carry them."""

    document_id: str
    text: str | None
    score: float
    document_name: str | None = None


@dataclass(frozen=True)
class VectorResult:
    """The hits that came from one document set."""

    document_set_id: str
    hits: Sequence[VectorHit]


@dataclass(frozen=True)
class AgentTraceStep:
    """One tool call, without names, arguments or text."""

    step: int
    tool: str
    item_count: int
    incomplete: bool
    duration_ms: int


@dataclass(frozen=True)
class AgentBudget:
    """What the run spent and what it was allowed to spend."""

    llm_calls: int
    max_llm_calls: int
    tool_calls: int
    max_tool_calls: int
    input_tokens: int
    output_tokens: int
    elapsed_ms: int
    max_elapsed_ms: int


@dataclass(frozen=True)
class AgentRunResult:
    """Finished run.

    ``graph_evidence`` and ``graph_coverage`` stay None in the baseline arm, which is how the
    response omits them. The graph arm always sets both, even when no graph tool ran.
    """

    generated_text: str | None
    results: Sequence[VectorResult]
    status: AgentRunStatus
    trace: Sequence[AgentTraceStep]
    budget: AgentBudget
    graph_evidence: Sequence[Mapping[str, Any]] | None = None
    graph_coverage: Mapping[str, Any] | None = None


AgentRunCallback = Callable[[AgentRunRequest], Awaitable[AgentRunResult]]
