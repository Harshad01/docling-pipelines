# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Run-scoped graph handles: opaque IDs that map to one target and the reader opened for it."""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field

from docpipe.core.operators.graph.domain.ports.graph_read import GraphReadPort
from docpipe.core.operators.graph.domain.read_contract import GraphId
from docpipe.core.retrieval.application.graph_target_resolution import GraphTargetKey


@dataclass(frozen=True, kw_only=True)
class GraphBinding:
    """What a handle stands for: the target, the sets that contributed at issue time and the open reader.

    Nothing here is printed: a repr in a log line or an exception would carry connection and set names.
    """

    key: GraphTargetKey = field(repr=False)
    member_set_ids: tuple[str, ...] = field(repr=False)
    reader: GraphReadPort = field(repr=False)


class GraphHandleTable:
    """The handles of one run. Another run's table does not know them, so they cannot be reused or guessed."""

    def __init__(self) -> None:
        self._bindings: dict[GraphId, GraphBinding] = {}

    def issue(self, *, binding: GraphBinding) -> GraphId:
        """Bind a new random handle that names nothing about the target."""
        graph_id = GraphId(f"graph-{secrets.token_hex(8)}")
        self._bindings[graph_id] = binding
        return graph_id

    def binding(self, *, graph_id: str) -> GraphBinding | None:
        """The binding of a handle issued by this table, else None."""
        return self._bindings.get(GraphId(graph_id))

    def graph_ids(self) -> tuple[GraphId, ...]:
        """Handles in the order they were issued."""
        return tuple(self._bindings)

    def issued(self) -> tuple[tuple[GraphId, GraphBinding], ...]:
        """Every handle with its binding, in the order they were issued."""
        return tuple(self._bindings.items())

    def close(self) -> None:
        """Release every reader."""
        for binding in self._bindings.values():
            binding.reader.close()
