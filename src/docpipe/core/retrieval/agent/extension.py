# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The one seam through which the graph arm adds to the baseline agent.

The baseline arm runs with no extension. An extension starts one ``ExtensionRun`` per request. The run adds
tools and a prompt fragment, may stop the final answer from being asked for, and has the last word on what is
delivered. The model, embeddings, base prompts, budgets and sources stay the same in both arms. Every step
that reads sources gets a deadline made from the time the run has left.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.retrieval.agent.agent_loop import ToolRecord
from docpipe.core.retrieval.agent.agent_tool import AgentTool
from docpipe.core.retrieval.domain.agent_run import AgentRunRequest


@dataclass(frozen=True, kw_only=True)
class ExtensionDelivery:
    """What the extension hands back for the response.

    ``citable_*`` add to the documents the baseline tools returned, for the citation guard.
    ``graph_evidence`` and ``graph_coverage`` stay None unless the extension has graph fields to report.
    """

    answer: str | None
    incomplete: bool
    citable_document_ids: frozenset[str] = frozenset()
    citable_chunks: frozenset[tuple[str, int]] = frozenset()
    graph_evidence: Sequence[dict[str, object]] | None = None
    graph_coverage: dict[str, object] | None = None


@dataclass(kw_only=True)
class ExtensionRun:
    """State of one run. The defaults add nothing, so a subclass overrides only what it needs.

    ``tools``, ``before_synthesis`` and ``finish`` block, so the host calls them in worker threads.
    ``seconds`` is how long a check may take. It can cover several reads, each with its own call deadline.
    """

    prompt_fragment: str | None = None

    def tools(self, *, baseline: Sequence[AgentTool]) -> Sequence[AgentTool]:
        """The tools the model sees, given the baseline ones. An extension may wrap a baseline tool."""
        return baseline

    def before_synthesis(self, *, records: Sequence[ToolRecord], seconds: float) -> bool:
        """False skips the final answer call, for example when delivered evidence is no longer valid."""
        return True

    def finish(
        self, *, answer: str | None, records: Sequence[ToolRecord], incomplete: bool, seconds: float
    ) -> ExtensionDelivery:
        """Check the finished loop and return what is delivered."""
        return ExtensionDelivery(answer=answer, incomplete=incomplete)

    def close(self) -> None:
        """Release what the run holds. Called once, also when the run is cancelled."""


@dataclass(frozen=True, kw_only=True)
class AgentExtension:
    """Starts the per-run state of an extension. The deadline bounds what the start may read."""

    start_run: Callable[[AgentRunRequest, CallDeadline], ExtensionRun]
