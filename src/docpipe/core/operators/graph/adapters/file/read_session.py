# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""State of one graph read call: bounded fetches, the record budget and the deadline."""

from __future__ import annotations

import threading
from typing import Any

import duckdb

from docpipe.core.operators.graph.adapters.file.read_sql import Query, scope_clause, with_scope
from docpipe.core.operators.graph.domain.ports.graph_read import ChunkBindingVerifier
from docpipe.core.operators.graph.domain.read_contract import (
    CallDeadline,
    ReadScope,
    ReasonCode,
    RecordBudget,
    merge_reasons,
)
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

Row = dict[str, Any]


class ReadStop(Exception):
    """The call cannot read further: its deadline, budget or backend ended it."""

    def __init__(self, *, reason: ReasonCode) -> None:
        super().__init__(reason)
        self.reason = reason


class ReadSession:
    """One call's cursor, scope, budget and deadline.

    Every graph row fetched is charged once. A fetch that would pass the budget stops the call, and a
    deadline interrupts a running query, so no read outlives the call.
    """

    def __init__(
        self,
        *,
        cursor: duckdb.DuckDBPyConnection,
        scope: ReadScope,
        verifier: ChunkBindingVerifier,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> None:
        self.scope = scope
        self.verifier = verifier
        self.deadline = deadline
        self.budget = budget
        self._cursor = cursor
        self._exact_scope = scope_clause(scope=scope, exact_revision=True)
        self._authorized_scope = scope_clause(scope=scope, exact_revision=False)
        self._reasons: list[ReasonCode] = []

    @property
    def reasons(self) -> tuple[ReasonCode, ...]:
        """Reasons noted so far, in first-occurrence order."""
        return merge_reasons(self._reasons)

    def note(self, reason: ReasonCode) -> None:
        """Record why the call is incomplete."""
        self._reasons.append(reason)

    def fetch(self, *, body: Query, limit: int | None = None, authorized_only: bool = False) -> list[Row]:
        """Run a scoped query, charging each returned row.

        `limit` caps the rows asked for. The fetch never asks for more than one row beyond the budget, so
        a call needing exactly the budget completes and one more row stops it with `candidate_limit`.
        """
        if self.deadline.expired():
            raise ReadStop(reason="deadline")
        scope_query = self._authorized_scope if authorized_only else self._exact_scope
        room = self.budget.remaining + 1
        rows = self._execute(
            query=with_scope(scope_query=scope_query, body=body), limit=room if limit is None else min(limit, room)
        )
        if len(rows) > self.budget.remaining:
            self.budget.charge(rows=self.budget.remaining)
            raise ReadStop(reason="candidate_limit")
        self.budget.charge(rows=len(rows))
        return rows

    def _execute(self, *, query: Query, limit: int) -> list[Row]:
        """Run one statement with a timer that interrupts it at the deadline."""
        timer = threading.Timer(self.deadline.remaining(), self._cursor.interrupt)
        timer.start()
        try:
            cursor = self._cursor.execute(f"{query.sql} LIMIT {int(limit)}", list(query.params))  # nosec B608
            names = [column[0] for column in cursor.description]
            return [dict(zip(names, values, strict=True)) for values in cursor.fetchall()]
        except duckdb.InterruptException as error:
            raise ReadStop(reason="deadline") from error
        except duckdb.Error as error:
            logger.warning("Graph file read failed: %s", type(error).__name__)
            raise ReadStop(reason="unavailable") from error
        finally:
            timer.cancel()
