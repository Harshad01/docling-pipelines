# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""What revalidated graph evidence makes citable, and which facts and chunks the records delivered."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from docpipe.core.operators.graph.domain.read_contract import GRAPH_TOOL_NAMES
from docpipe.core.retrieval.agent.agent_loop import ToolRecord
from docpipe.core.retrieval.application.graph_revalidation import Revalidated

# The key that wraps a fact in a search result and keeps it apart from the passages.
FACT_KEY = "fact"

_GET_CHUNK_CONTEXT = "get_chunk_context"
# A library search delivers facts next to its passages.
_FACT_TOOLS = frozenset({*GRAPH_TOOL_NAMES, "vector_search"})


@dataclass(frozen=True, kw_only=True)
class GraphCitations:
    """Document IDs and ``(document_id, chunk_sequence_number)`` pairs that revalidated evidence supports."""

    document_ids: set[str] = field(default_factory=set)
    chunks: set[tuple[str, int]] = field(default_factory=set)

    @classmethod
    def from_revalidated(cls, *, checked: Revalidated) -> GraphCitations:
        """Take the sources of the facts, entity lookups and chunks that still hold.

        Nothing is read from the tool records, so a graph record the checks did not cover cannot make
        anything citable.
        """
        citations = cls()
        for fact in checked.surviving.values():
            for entry in fact.evidence:
                citations._add(document_id=entry.document_id, sequence=entry.chunk_sequence_number)
        for lookup in checked.held_lookups:
            for entity in lookup.items:
                for source in (*entity.sources, *entity.matched_aliases):
                    citations._add(document_id=source.document_id, sequence=source.chunk_sequence_number)
        for chunk in checked.surviving_chunks:
            citations._add(document_id=chunk.document_id, sequence=chunk.chunk_sequence_number)
        return citations

    def _add(self, *, document_id: str, sequence: int) -> None:
        """Make one document and one of its chunks citable."""
        self.document_ids.add(document_id)
        self.chunks.add((document_id, sequence))


def delivered_fact_keys(*, records: Sequence[ToolRecord]) -> list[tuple[str, str]]:
    """The ``(graph_id, fact_id)`` of every fact the graph tools and searches delivered, once each, in delivery order."""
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
        if record.tool in _FACT_TOOLS:
            walk(record.items)
    return list(keys)


def delivered_chunk_pairs(*, records: Sequence[ToolRecord]) -> set[tuple[str, int]]:
    """The ``(document_id, chunk_sequence_number)`` of every chunk item the model was shown."""
    return {
        (item["document_id"], item["chunk_sequence_number"])
        for record in records
        if record.tool == _GET_CHUNK_CONTEXT
        for item in record.items
    }
