# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Checks delivered graph evidence against the library as it is now.

Revalidation reads again instead of trusting what a call returned earlier: membership, revisions and ACLs
come from a fresh resolution, each fact is read by ID through the same scoped reader, its evidence is proved
again and its role IDs are projected again. A fact that differs in anything the model saw is lost, and
so is a fact that cannot be read at all, because evidence that cannot be verified is not delivered. Each
delivered chunk is read again on its own through the same reader, so a chunk that carries no facts is checked too.

One read is bounded by its own record budget and deadline, and a run can deliver more than one read may return.
So every read here starts with fresh limits, within the time the whole check may take.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import batched

from docpipe.core.operators.graph.domain.ports.graph_read import ChunkBindingVerifier
from docpipe.core.operators.graph.domain.read_contract import (
    MAX_FACT_IDS_INPUT,
    MAX_FIND_ENTITIES_LIMIT,
    CallDeadline,
    ChunkRef,
    EntityItem,
    FactIds,
    GraphFact,
    GraphId,
    ReasonCode,
    RecordBudget,
)
from docpipe.core.retrieval.application.evidence_assembly import EvidenceAssemblyService
from docpipe.core.retrieval.application.graph_current_targets import CurrentTarget, CurrentTargets
from docpipe.core.retrieval.application.graph_handles import GraphHandleTable
from docpipe.core.retrieval.application.graph_ledger import ChunkReference, EntityLookup
from docpipe.core.retrieval.application.graph_target_resolution import GraphTargetResolver
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

type FactKey = tuple[str, str]

_LIMIT_REASONS: frozenset[ReasonCode] = frozenset({"candidate_limit", "deadline"})


@dataclass(frozen=True, kw_only=True)
class Revalidated:
    """What still holds (facts, entity lookups, chunks) and what does not.

    ``reasons`` is set only when the time ended before everything was checked.
    """

    surviving: dict[FactKey, GraphFact]
    lost: set[FactKey]
    lost_lookups: bool = False
    held_lookups: tuple[EntityLookup, ...] = ()
    surviving_chunks: tuple[ChunkReference, ...] = ()
    lost_chunks: tuple[ChunkReference, ...] = ()
    reasons: tuple[ReasonCode, ...] = ()

    @property
    def has_losses(self) -> bool:
        """True when any fact, entity lookup or chunk no longer holds."""
        return bool(self.lost) or self.lost_lookups or bool(self.lost_chunks)


class GraphRevalidator:
    """Revalidates the facts, entity lookups and chunks a run delivered."""

    def __init__(
        self,
        *,
        handles: GraphHandleTable,
        resolver: GraphTargetResolver,
        verifier: ChunkBindingVerifier,
        assembly: EvidenceAssemblyService,
        library_id: str,
        caller: str,
    ) -> None:
        self._handles = handles
        self._resolver = resolver
        self._verifier = verifier
        self._assembly = assembly
        self._library_id = library_id
        self._caller = caller

    def revalidate(
        self,
        *,
        facts: Mapping[FactKey, GraphFact],
        lookups: Sequence[EntityLookup],
        chunks: Sequence[ChunkReference],
        seconds: float,
    ) -> Revalidated:
        """Re-read every delivered fact, lookup and chunk within ``seconds`` against one fresh resolution.

        With no time left, everything delivered is lost and the reason is ``deadline``.
        """
        ends_at = time.monotonic() + seconds

        def next_deadline() -> CallDeadline:
            return CallDeadline.start(remaining_seconds=ends_at - time.monotonic())

        if next_deadline().expired() and (facts or lookups or chunks):
            return Revalidated(
                surviving={},
                lost=set(facts),
                lost_lookups=bool(lookups),
                lost_chunks=tuple(chunks),
                reasons=("deadline",),
            )
        current = CurrentTargets(
            handles=self._handles,
            resolver=self._resolver,
            library_id=self._library_id,
            caller=self._caller,
            deadline=next_deadline(),
        )
        by_graph: dict[str, list[GraphFact]] = {}
        for fact in facts.values():
            by_graph.setdefault(fact.graph_id, []).append(fact)
        surviving: dict[FactKey, GraphFact] = {}
        for graph_id, delivered in by_graph.items():
            fresh = self._fresh_facts(
                current=current.get(graph_id=graph_id),
                graph_id=graph_id,
                delivered=delivered,
                next_deadline=next_deadline,
            )
            for fact in delivered:
                key = (fact.graph_id, fact.fact_id)
                # The whole fact is compared: a replaced document can keep the quote and change the text around it.
                if fresh.get(key) == fact:
                    surviving[key] = fact
        held_lookups = tuple(
            lookup
            for lookup in lookups
            if self._lookup_holds(
                lookup=lookup, current=current.get(graph_id=lookup.graph_id), deadline=next_deadline()
            )
        )
        surviving_chunks = tuple(
            chunk
            for chunk in chunks
            if self._chunk_holds(chunk=chunk, current=current.get(graph_id=chunk.graph_id), deadline=next_deadline())
        )
        checked = Revalidated(
            surviving=surviving,
            lost={key for key in facts if key not in surviving},
            lost_lookups=len(held_lookups) < len(lookups),
            held_lookups=held_lookups,
            surviving_chunks=surviving_chunks,
            lost_chunks=tuple(chunk for chunk in chunks if chunk not in surviving_chunks),
        )
        timed_out = checked.has_losses and next_deadline().expired()
        return replace(checked, reasons=("deadline",)) if timed_out else checked

    def _fresh_facts(
        self,
        *,
        current: CurrentTarget | None,
        graph_id: str,
        delivered: list[GraphFact],
        next_deadline: Callable[[], CallDeadline],
    ) -> dict[FactKey, GraphFact]:
        """The delivered facts as the store and the sources show them now; empty when they cannot be read."""
        if current is None:
            return {}
        fresh: dict[FactKey, GraphFact] = {}
        for batch in batched((fact.fact_id for fact in delivered), MAX_FACT_IDS_INPUT):
            missing = batch
            while missing:
                found, stopped = self._read_facts(
                    current=current, graph_id=graph_id, fact_ids=missing, next_deadline=next_deadline
                )
                fresh.update(found)
                # A read that stopped at a limit says nothing about the facts it did not reach, so go on with those.
                if not (stopped and found):
                    break
                missing = tuple(fact_id for fact_id in missing if (graph_id, fact_id) not in found)
        return fresh

    def _read_facts(
        self,
        *,
        current: CurrentTarget,
        graph_id: str,
        fact_ids: tuple[str, ...],
        next_deadline: Callable[[], CallDeadline],
    ) -> tuple[dict[FactKey, GraphFact], bool]:
        """One read of facts by ID, and whether it stopped at a limit before it reached all of them."""
        try:
            read = current.reader.get_facts(
                graph_id=GraphId(graph_id),
                scope=current.scope,
                selector=FactIds(fact_ids),
                verifier=self._verifier,
                deadline=next_deadline(),
                budget=RecordBudget(),
            )
            assembled = self._assembly.assemble_facts(
                facts=read.items, scope=current.scope, deadline=next_deadline(), max_chars=None
            )
        except Exception as exc:
            logger.warning("Graph evidence could not be revalidated: %s", type(exc).__name__)
            return {}, False
        found = {(item.fact.graph_id, item.fact.fact_id): item.fact for item in assembled.facts}
        return found, not _LIMIT_REASONS.isdisjoint((*read.reasons, *assembled.reasons))

    def _lookup_holds(self, *, lookup: EntityLookup, current: CurrentTarget | None, deadline: CallDeadline) -> bool:
        """Every delivered entity is still found with at least the aliases and sources it was delivered with."""
        if current is None:
            return False
        try:
            fresh = current.reader.find_entities(
                graph_id=GraphId(lookup.graph_id),
                scope=current.scope,
                name=lookup.name,
                entity_type=lookup.entity_type,
                limit=MAX_FIND_ENTITIES_LIMIT,
                verifier=self._verifier,
                deadline=deadline,
                budget=RecordBudget(),
            )
        except Exception as exc:
            logger.warning("A graph lookup could not be revalidated: %s", type(exc).__name__)
            return False
        found = {item.entity_id: item for item in fresh.items}
        return all(self._entity_holds(delivered=item, fresh=found.get(item.entity_id)) for item in lookup.items)

    def _chunk_holds(self, *, chunk: ChunkReference, current: CurrentTarget | None, deadline: CallDeadline) -> bool:
        """The chunk is still read and proved as the current scope allows, and still shows its entity IDs."""
        if current is None:
            return False
        ref = ChunkRef(document_id=chunk.document_id, chunk_sequence_number=chunk.chunk_sequence_number)
        try:
            # One chunk per read and no neighbours: items already listed by another chunk are not repeated.
            fresh = current.reader.get_chunk_context(
                graph_id=GraphId(chunk.graph_id),
                scope=current.scope,
                chunks=(ref,),
                neighbors=0,
                verifier=self._verifier,
                deadline=deadline,
                budget=RecordBudget(),
            )
        except Exception as exc:
            logger.warning("A graph chunk could not be revalidated: %s", type(exc).__name__)
            return False
        return any(
            item.document_id == chunk.document_id
            and item.chunk_sequence_number == chunk.chunk_sequence_number
            and set(chunk.entity_ids) <= set(item.entity_ids)
            for item in fresh.items
        )

    @staticmethod
    def _entity_holds(*, delivered: EntityItem, fresh: EntityItem | None) -> bool:
        """A delivered entity is still found with at least its aliases and sources."""
        return (
            fresh is not None
            and set(delivered.matched_aliases) <= set(fresh.matched_aliases)
            and set(delivered.sources) <= set(fresh.sources)
        )
