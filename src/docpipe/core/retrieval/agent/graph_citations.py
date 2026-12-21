# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Collects the documents and chunks the graph results of a run make citable."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from docpipe.core.operators.graph.domain.read_contract import GRAPH_TOOL_NAMES
from docpipe.core.retrieval.agent.agent_loop import ToolRecord


@dataclass(frozen=True, kw_only=True)
class GraphCitations:
    """Document IDs and ``(document_id, chunk_sequence_number)`` pairs a graph tool delivered."""

    document_ids: set[str] = field(default_factory=set)
    chunks: set[tuple[str, int]] = field(default_factory=set)

    @classmethod
    def collect(cls, *, records: Sequence[ToolRecord]) -> GraphCitations:
        """Walk the graph records and read only the ``document_id`` and ``chunk_sequence_number`` fields.

        Names, quotes and statements are never read, so text a source chunk contains cannot make
        a forged ID citable.
        """
        citations = cls()
        for record in records:
            if record.tool in GRAPH_TOOL_NAMES:
                citations._walk(node=record.items)
        return citations

    def _walk(self, *, node: Any) -> None:
        """Collect document IDs and chunk pairs from one nested node."""
        if isinstance(node, dict):
            document_id = node.get("document_id")
            if isinstance(document_id, str):
                self.document_ids.add(document_id)
                sequence = node.get("chunk_sequence_number")
                if isinstance(sequence, int) and not isinstance(sequence, bool):
                    self.chunks.add((document_id, sequence))
            self._walk_all(nodes=node.values())
        elif isinstance(node, list | tuple):
            self._walk_all(nodes=node)

    def _walk_all(self, *, nodes: Iterable[Any]) -> None:
        """Walk each node of a collection."""
        for child in nodes:
            self._walk(node=child)


def delivered_fact_keys(*, records: Sequence[ToolRecord]) -> list[tuple[str, str]]:
    """The ``(graph_id, fact_id)`` of every fact the graph records delivered, once each, in delivery order."""
    keys: dict[tuple[str, str], None] = {}

    def walk(node: Any) -> None:
        """Collect fact keys from one nested node."""
        if isinstance(node, dict):
            graph_id, fact_id = node.get("graph_id"), node.get("fact_id")
            if isinstance(graph_id, str) and isinstance(fact_id, str):
                keys.setdefault((graph_id, fact_id))
            for child in node.values():
                walk(child)
        elif isinstance(node, list | tuple):
            for child in node:
                walk(child)

    for record in records:
        if record.tool in GRAPH_TOOL_NAMES:
            walk(record.items)
    return list(keys)
