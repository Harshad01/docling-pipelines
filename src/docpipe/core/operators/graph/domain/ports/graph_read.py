# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Read-side port signatures implemented by both file (DuckDB) and Neo4j graph adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from docpipe.core.operators.graph.domain.projection import SetGrant
from docpipe.core.operators.graph.domain.read_contract import (
    DEFAULT_CHUNK_NEIGHBORS,
    DEFAULT_EXPAND_ENTITY_LIMIT,
    DEFAULT_FIND_ENTITIES_LIMIT,
    DEFAULT_FIND_PATH_LIMIT,
    MAX_FACT_SEARCH_LIMIT,
    CallDeadline,
    ChunkItem,
    ChunkRef,
    EntityId,
    EntityItem,
    FactSelector,
    GraphFact,
    GraphId,
    PathItem,
    ReadEnvelope,
    ReadScope,
    RecordBudget,
    SourceGrant,
)


@dataclass(frozen=True, kw_only=True)
class GraphChunk:
    """A stored graph chunk whose text needs a proof."""

    ref: ChunkRef
    source_revision: str
    text: str | None


class ChunkBindingVerifier(Protocol):
    """Proves a graph chunk's text matches the caller-authorized attachment chunk."""

    def prove_chunk(
        self,
        *,
        grant: SetGrant,
        document_id: str,
        source_revision: str,
        chunk_sequence_number: int,
        graph_text: str | None,
        deadline: CallDeadline,
    ) -> tuple[SourceGrant, str] | None:
        """Return the proved ``SourceGrant`` and attachment chunk text, or None when binding fails.

        Adapters must still charge the fetched graph row against the call's
        ``RecordBudget`` even when this returns None.
        """

    def prove_chunks(
        self, *, grant: SetGrant, chunks: Sequence[GraphChunk], deadline: CallDeadline
    ) -> dict[ChunkRef, tuple[SourceGrant, str]]:
        """Prove many chunks of one set by the rules of ``prove_chunk``; an unproved chunk is left out."""
        found = {}
        for chunk in chunks:
            proof = self.prove_chunk(
                grant=grant,
                document_id=chunk.ref.document_id,
                source_revision=chunk.source_revision,
                chunk_sequence_number=chunk.ref.chunk_sequence_number,
                graph_text=chunk.text,
                deadline=deadline,
            )
            if proof is not None:
                found[chunk.ref] = proof
        return found


class GraphReadPort(ABC):
    """Bounded, read-only, scope-filtered graph queries shared by file and Neo4j backends."""

    @abstractmethod
    def has_authorized_completed_document(
        self,
        *,
        scope: ReadScope,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> ReadEnvelope[bool]:
        """Probe whether the namespace holds at least one completed document authorized for ``scope``."""

    @abstractmethod
    def find_entities(
        self,
        *,
        graph_id: GraphId,
        scope: ReadScope,
        name: str,
        entity_type: str | None = None,
        limit: int = DEFAULT_FIND_ENTITIES_LIMIT,
        verifier: ChunkBindingVerifier,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> ReadEnvelope[EntityItem]:
        """Look up distinct visible entities by literal normalized name/alias substring."""

    @abstractmethod
    def expand_entity(
        self,
        *,
        graph_id: GraphId,
        scope: ReadScope,
        entity_id: EntityId,
        relation: str | None = None,
        limit: int = DEFAULT_EXPAND_ENTITY_LIMIT,
        verifier: ChunkBindingVerifier,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> ReadEnvelope[GraphFact]:
        """Return accepted grounded facts involving ``entity_id`` within ``scope``."""

    @abstractmethod
    def find_path(
        self,
        *,
        graph_id: GraphId,
        scope: ReadScope,
        start_entity_id: EntityId,
        end_entity_id: EntityId,
        limit: int = DEFAULT_FIND_PATH_LIMIT,
        verifier: ChunkBindingVerifier,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> ReadEnvelope[PathItem]:
        """Find visible Entity-role-Fact-role-Entity paths of at most two distinct facts."""

    @abstractmethod
    def get_facts(
        self,
        *,
        graph_id: GraphId,
        scope: ReadScope,
        selector: FactSelector,
        verifier: ChunkBindingVerifier,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> ReadEnvelope[GraphFact]:
        """Return accepted grounded facts selected by ``FactIds`` or owning ``DocumentId``."""

    @abstractmethod
    def search_facts(
        self,
        *,
        graph_id: GraphId,
        scope: ReadScope,
        query: str,
        document_id: str | None = None,
        limit: int = MAX_FACT_SEARCH_LIMIT,
        verifier: ChunkBindingVerifier,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> ReadEnvelope[GraphFact]:
        """Return the accepted grounded facts that best match the words of ``query``, best first.

        More matches than ``limit`` do not make the result incomplete.
        """

    @abstractmethod
    def get_chunk_context(
        self,
        *,
        graph_id: GraphId,
        scope: ReadScope,
        chunks: tuple[ChunkRef, ...],
        neighbors: int = DEFAULT_CHUNK_NEIGHBORS,
        verifier: ChunkBindingVerifier,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> ReadEnvelope[ChunkItem]:
        """Read seed chunks and up to ``neighbors`` same-document, same-revision neighbours."""

    @abstractmethod
    def close(self) -> None:
        """Release underlying read-only resources."""
