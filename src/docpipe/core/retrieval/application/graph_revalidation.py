# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Checks delivered graph evidence against the library as it is now.

Revalidation reads again instead of trusting what a call returned earlier: membership, revisions and ACLs
come from a fresh resolution, each fact is read by ID through the same scoped reader, its evidence is proved
again and its role IDs are projected again. A fact whose roles, anchor or evidence list differ is lost, and
so is a fact that cannot be read at all, because evidence that cannot be verified is not delivered.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import batched

from docpipe.core.operators.graph.domain.ports.graph_read import ChunkBindingVerifier
from docpipe.core.operators.graph.domain.read_contract import (
    MAX_FACT_IDS_INPUT,
    MAX_FIND_ENTITIES_LIMIT,
    CallDeadline,
    EntityItem,
    FactIds,
    GraphFact,
    GraphId,
    RecordBudget,
)
from docpipe.core.retrieval.application.evidence_assembly import EvidenceAssemblyService
from docpipe.core.retrieval.application.graph_current_targets import CurrentTarget, CurrentTargets
from docpipe.core.retrieval.application.graph_handles import GraphHandleTable
from docpipe.core.retrieval.application.graph_ledger import EntityLookup
from docpipe.core.retrieval.application.graph_target_resolution import GraphTargetResolver
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

type FactKey = tuple[str, str]


@dataclass(frozen=True, kw_only=True)
class Revalidated:
    """The facts that still hold, the keys that do not and whether any entity lookup no longer holds."""

    surviving: dict[FactKey, GraphFact]
    lost: set[FactKey]
    lost_lookups: bool = False

    @property
    def has_losses(self) -> bool:
        """True when any fact or entity lookup no longer holds."""
        return bool(self.lost) or self.lost_lookups


class GraphRevalidator:
    """Revalidates the facts and entity lookups a run delivered."""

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
        self, *, facts: Mapping[FactKey, GraphFact], lookups: Sequence[EntityLookup], deadline: CallDeadline
    ) -> Revalidated:
        """Re-read every delivered fact and lookup within ``deadline`` against one fresh resolution."""
        current = CurrentTargets(
            handles=self._handles,
            resolver=self._resolver,
            library_id=self._library_id,
            caller=self._caller,
            deadline=deadline,
        )
        by_graph: dict[str, list[GraphFact]] = {}
        for fact in facts.values():
            by_graph.setdefault(fact.graph_id, []).append(fact)
        surviving: dict[FactKey, GraphFact] = {}
        for graph_id, delivered in by_graph.items():
            fresh = self._fresh_facts(
                current=current.get(graph_id=graph_id), graph_id=graph_id, delivered=delivered, deadline=deadline
            )
            for fact in delivered:
                key = (fact.graph_id, fact.fact_id)
                if self._unchanged(delivered=fact, fresh=fresh.get(key)):
                    surviving[key] = fact
        lost = {key for key in facts if key not in surviving}
        lost_lookups = any(
            not self._lookup_holds(lookup=lookup, current=current.get(graph_id=lookup.graph_id), deadline=deadline)
            for lookup in lookups
        )
        return Revalidated(surviving=surviving, lost=lost, lost_lookups=lost_lookups)

    def _fresh_facts(
        self, *, current: CurrentTarget | None, graph_id: str, delivered: list[GraphFact], deadline: CallDeadline
    ) -> dict[FactKey, GraphFact]:
        """The delivered facts as the store and the sources show them now; empty when they cannot be read."""
        if current is None:
            return {}
        fresh: dict[FactKey, GraphFact] = {}
        for batch in batched((fact.fact_id for fact in delivered), MAX_FACT_IDS_INPUT):
            try:
                read = current.reader.get_facts(
                    graph_id=GraphId(graph_id),
                    scope=current.scope,
                    selector=FactIds(batch),
                    verifier=self._verifier,
                    deadline=deadline,
                    budget=RecordBudget(),
                )
                assembled = self._assembly.assemble_facts(
                    facts=read.items, scope=current.scope, deadline=deadline, max_chars=None
                )
            except Exception as exc:
                logger.warning("Graph evidence could not be revalidated: %s", type(exc).__name__)
                continue
            fresh.update({(item.fact.graph_id, item.fact.fact_id): item.fact for item in assembled.facts})
        return fresh

    @staticmethod
    def _unchanged(*, delivered: GraphFact, fresh: GraphFact | None) -> bool:
        """Same roles, same anchor and the same evidence entries in the same order."""
        return (
            fresh is not None
            and fresh.roles == delivered.roles
            and fresh.anchor_id == delivered.anchor_id
            and GraphRevalidator._evidence_keys(fact=fresh) == GraphRevalidator._evidence_keys(fact=delivered)
        )

    @staticmethod
    def _evidence_keys(*, fact: GraphFact) -> list[tuple[str, int, str, int | None, int | None]]:
        """The identity of each evidence entry, in order."""
        return [
            (entry.document_id, entry.chunk_sequence_number, entry.quote, entry.quote_start, entry.quote_end)
            for entry in fact.evidence
        ]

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

    @staticmethod
    def _entity_holds(*, delivered: EntityItem, fresh: EntityItem | None) -> bool:
        """A delivered entity is still found with at least its aliases and sources."""
        return (
            fresh is not None
            and set(delivered.matched_aliases) <= set(fresh.matched_aliases)
            and set(delivered.sources) <= set(fresh.sources)
        )
