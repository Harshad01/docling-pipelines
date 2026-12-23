# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""What a run's graph calls produced: the facts, chunks, entity lookups and one coverage entry per call."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field

from docpipe.core.operators.graph.domain.read_contract import EntityItem, GraphFact, GraphToolName, ReasonCode


@dataclass(frozen=True, kw_only=True)
class GraphCall:
    """One graph call that reached a handle. reasons is empty when the call was complete."""

    graph_id: str
    tool: GraphToolName
    reasons: tuple[ReasonCode, ...]

    @property
    def incomplete(self) -> bool:
        """True when the call reported at least one reason."""
        return bool(self.reasons)


@dataclass(frozen=True, kw_only=True)
class ChunkReference:
    """A chunk a ``get_chunk_context`` call delivered, as seed or as neighbour, for revalidation."""

    graph_id: str
    document_id: str
    chunk_sequence_number: int
    entity_ids: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class EntityLookup:
    """A delivered ``find_entities`` result with the question that produced it, for revalidation only."""

    graph_id: str
    name: str
    entity_type: str | None
    items: tuple[EntityItem, ...]


@dataclass
class GraphLedger:
    """Thread-safe record of one run. Tool calls run in worker threads, so every write takes the lock."""

    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _calls: list[GraphCall] = field(default_factory=list, init=False)
    _facts: dict[tuple[str, str], GraphFact] = field(default_factory=dict, init=False)
    _chunks: dict[ChunkReference, None] = field(default_factory=dict, init=False)
    _lookups: list[EntityLookup] = field(default_factory=list, init=False)
    _closed: bool = field(default=False, init=False)

    def record(
        self,
        *,
        call: GraphCall,
        facts: tuple[GraphFact, ...] = (),
        chunks: tuple[ChunkReference, ...] = (),
        lookup: EntityLookup | None = None,
    ) -> None:
        """Add one finished call. A call that finishes after the run was closed is dropped."""
        with self._lock:
            if self._closed:
                return
            self._calls.append(call)
            for fact in facts:
                self._facts.setdefault((fact.graph_id, fact.fact_id), fact)
            for chunk in chunks:
                self._chunks.setdefault(chunk)
            if lookup is not None:
                self._lookups.append(lookup)

    def close(self) -> None:
        """Stop accepting calls: a worker thread that outlived its timeout must not change a delivered result."""
        with self._lock:
            self._closed = True

    def calls(self) -> tuple[GraphCall, ...]:
        """The finished calls in order."""
        with self._lock:
            return tuple(self._calls)

    def facts(self) -> dict[tuple[str, str], GraphFact]:
        """Every fact produced, keyed by (graph_id, fact_id) in first-seen order."""
        with self._lock:
            return dict(self._facts)

    def chunks(self) -> tuple[ChunkReference, ...]:
        """Every chunk delivered, once each, in first-seen order."""
        with self._lock:
            return tuple(self._chunks)

    def lookups(self) -> tuple[EntityLookup, ...]:
        """The delivered entity lookups in order."""
        with self._lock:
            return tuple(self._lookups)
