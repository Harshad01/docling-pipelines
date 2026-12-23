# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Settings of the interim retrieval agent host, read from the ``retrieval`` config block."""

from dataclasses import dataclass, field, fields
from typing import Any

from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader

DEFAULT_LIMIT = 10
DEFAULT_MAX_PENDING_JOBS = 100
DEFAULT_MAX_CONCURRENT_RUNS = 4


@dataclass(frozen=True)
class AgentLimits:
    """What one run may spend. The last LLM call and ``synthesis_reserve_ms`` are kept for the final answer."""

    max_llm_calls: int = 16
    max_tool_calls: int = 24
    max_elapsed_ms: int = 120_000
    max_tool_result_chars: int = 8_000
    max_synthesis_chars: int = 30_000
    synthesis_reserve_ms: int = 15_000

    def __post_init__(self) -> None:
        if self.synthesis_reserve_ms >= self.max_elapsed_ms:
            msg = "synthesis_reserve_ms must be smaller than max_elapsed_ms, or the agent could never explore"
            raise ValueError(msg)


@dataclass(frozen=True)
class RetrievalAgentSettings:
    """Switches and limits of the agent routes and the budgets of one run.

    The routes are on only when both ``retrieval.enabled`` and ``retrieval.agent.enabled`` are true.
    ``retrieval.agent.graph_tools`` selects the graph arm and is off unless it is exactly true.
    """

    enabled: bool
    default_limit: int
    max_pending_jobs: int
    max_concurrent_runs: int
    limits: AgentLimits = field(default_factory=AgentLimits)
    graph_tools: bool = False

    @classmethod
    def load(cls) -> "RetrievalAgentSettings":
        """Read the settings through ``DocpipeConfigLoader``.

        Raises:
            ValueError: If a limit is not a positive integer.
        """
        retrieval = DocpipeConfigLoader.get(key="retrieval", default={})
        if not isinstance(retrieval, dict):
            return cls(
                enabled=False,
                default_limit=DEFAULT_LIMIT,
                max_pending_jobs=DEFAULT_MAX_PENDING_JOBS,
                max_concurrent_runs=DEFAULT_MAX_CONCURRENT_RUNS,
            )
        agent = retrieval.get("agent")
        queue = retrieval.get("async_queue")
        agent_dict = agent if isinstance(agent, dict) else {}
        queue_dict = queue if isinstance(queue, dict) else {}
        is_enabled = (
            retrieval.get("enabled") is True
            and isinstance(agent, dict)
            and agent.get("enabled") is True
            and (queue is None or isinstance(queue, dict))
        )
        return cls(
            enabled=is_enabled,
            default_limit=cls._positive_int(value=retrieval.get("default_limit"), default=DEFAULT_LIMIT),
            max_pending_jobs=cls._positive_int(value=queue_dict.get("max_depth"), default=DEFAULT_MAX_PENDING_JOBS),
            max_concurrent_runs=cls._positive_int(
                value=agent_dict.get("max_concurrent_runs"), default=DEFAULT_MAX_CONCURRENT_RUNS
            ),
            limits=cls._load_limits(agent=agent_dict),
            graph_tools=agent_dict.get("graph_tools") is True,
        )

    @classmethod
    def _load_limits(cls, *, agent: dict[str, Any]) -> AgentLimits:
        """Read the run budgets from ``retrieval.agent``; an unset key keeps its default."""
        defaults = AgentLimits()
        return AgentLimits(
            **{
                name: cls._positive_int(value=agent.get(name), default=getattr(defaults, name))
                for name in (limit.name for limit in fields(AgentLimits))
            }
        )

    @staticmethod
    def _positive_int(*, value: Any, default: int) -> int:
        """Return the configured limit, the default when unset, or raise on a bad value."""
        if value is None:
            return default
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            msg = "A retrieval limit must be a positive integer"
            raise ValueError(msg)
        return value
