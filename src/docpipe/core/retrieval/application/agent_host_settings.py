# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Settings of the interim retrieval agent host, read from the ``retrieval`` config block."""

from dataclasses import dataclass
from typing import Any

from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader

DEFAULT_LIMIT = 10
DEFAULT_MAX_PENDING_JOBS = 100
DEFAULT_MAX_CONCURRENT_RUNS = 4


@dataclass(frozen=True)
class RetrievalAgentSettings:
    """Switches and limits of the agent routes.

    The routes are on only when both ``retrieval.enabled`` and ``retrieval.agent.enabled`` are true.
    """

    enabled: bool
    default_limit: int
    max_pending_jobs: int
    max_concurrent_runs: int

    @classmethod
    def load(cls) -> "RetrievalAgentSettings":
        """Read the settings through ``DocpipeConfigLoader``.

        Raises:
            ValueError: If a limit is not a positive integer.
        """
        retrieval = DocpipeConfigLoader.get(key="retrieval", default={})
        agent = retrieval.get("agent") or {}
        queue = retrieval.get("async_queue") or {}
        return cls(
            enabled=retrieval.get("enabled") is True and agent.get("enabled") is True,
            default_limit=cls._positive_int(value=retrieval.get("default_limit"), default=DEFAULT_LIMIT),
            max_pending_jobs=cls._positive_int(value=queue.get("max_depth"), default=DEFAULT_MAX_PENDING_JOBS),
            max_concurrent_runs=cls._positive_int(
                value=agent.get("max_concurrent_runs"), default=DEFAULT_MAX_CONCURRENT_RUNS
            ),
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
