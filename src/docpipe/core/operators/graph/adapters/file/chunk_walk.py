# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""`get_chunk_context`: facts and entities of seed chunks and their stored-order neighbours."""

from __future__ import annotations

from docpipe.core.operators.graph.adapters.file.fact_reader import FactReader
from docpipe.core.operators.graph.adapters.file.identity_reader import IdentityReader
from docpipe.core.operators.graph.adapters.file.read_session import ReadSession
from docpipe.core.operators.graph.adapters.file.read_sql import (
    facts_in_chunk,
    mentions_in_chunk,
    neighbour_chunks,
)
from docpipe.core.operators.graph.adapters.file.source_reader import SourceReader
from docpipe.core.operators.graph.domain.read_contract import (
    MAX_CHUNK_CONTEXT_ENTITIES,
    MAX_CHUNK_CONTEXT_FACTS,
    ChunkItem,
    ChunkRef,
    GraphFact,
)

ChunkKey = tuple[str, int]


class ChunkWalk:
    """Visits seed chunks and neighbours of one document and one revision, listing each fact and entity once."""

    def __init__(
        self, *, session: ReadSession, sources: SourceReader, identity: IdentityReader, facts: FactReader
    ) -> None:
        self._session = session
        self._sources = sources
        self._identity = identity
        self._facts = facts
        self._visited: set[ChunkKey] = set()
        self._listed_facts: set[tuple[str, str]] = set()
        self._listed_entities: set[str] = set()

    def read(self, *, refs: tuple[ChunkRef, ...], neighbors: int, out: list[ChunkItem]) -> None:
        """Append one item per visited chunk that contributes something new, in seed order."""
        for ref in dict.fromkeys(refs):
            window = self._window(ref=ref, neighbors=neighbors)
            for sequence in window:
                if (ref.document_id, sequence) in self._visited:
                    continue
                self._visited.add((ref.document_id, sequence))
                item = self._item(
                    document_id=ref.document_id, sequence=sequence, seed=sequence == ref.chunk_sequence_number
                )
                if item is not None:
                    out.append(item)

    def _window(self, *, ref: ChunkRef, neighbors: int) -> list[int]:
        """Proved sequences to visit for one seed in ascending order, or none when the seed is not visible."""
        document = self._sources.documents(document_ids=[ref.document_id])[ref.document_id]
        if document is not None and not document.grants:
            self._session.note("source_unavailable")
            return []
        if (
            document is None
            or self._sources.chunk_row(document_id=ref.document_id, sequence=ref.chunk_sequence_number) is None
        ):
            # A hidden document, a never-stored document and a missing sequence look the same.
            self._session.note("unavailable")
            return []
        seed = self._sources.proven_chunk(document_id=ref.document_id, sequence=ref.chunk_sequence_number)
        if seed is None:
            return []
        around = self._neighbours(ref=ref, neighbors=neighbors, revision=seed.document.source_revision)
        return sorted([*around, ref.chunk_sequence_number])

    def _neighbours(self, *, ref: ChunkRef, neighbors: int, revision: str) -> list[int]:
        """Proved neighbour sequences, or none when the document changed revision after the seed was read."""
        found: list[int] = []
        for after in (False, True):
            rows = self._session.fetch(
                body=neighbour_chunks(document_id=ref.document_id, sequence=ref.chunk_sequence_number, after=after),
                limit=neighbors,
                authorized_only=True,
            )
            if any(row["source_revision"] != revision for row in rows):
                self._session.note("source_unavailable")
                return []
            found.extend(
                row["sequence"]
                for row in rows
                if self._sources.proven_chunk(document_id=ref.document_id, sequence=row["sequence"]) is not None
            )
        return found

    def _item(self, *, document_id: str, sequence: int, seed: bool) -> ChunkItem | None:
        """Build the item of one visited chunk, or None when it adds nothing new."""
        facts = self._new_facts(document_id=document_id, sequence=sequence)
        entity_ids = self._new_entity_ids(document_id=document_id, sequence=sequence)
        if not facts and not entity_ids:
            return None
        return ChunkItem(
            document_id=document_id,
            chunk_sequence_number=sequence,
            seed=seed,
            facts=tuple(facts),
            entity_ids=tuple(entity_ids),
        )

    def _new_facts(self, *, document_id: str, sequence: int) -> list[GraphFact]:
        """List the chunk's facts not yet listed, up to the call-wide fact cap."""
        room = MAX_CHUNK_CONTEXT_FACTS - len(self._listed_facts)
        rows = self._session.fetch(
            body=facts_in_chunk(document_id=document_id, sequence=sequence),
            limit=room + 1 + len(self._listed_facts),
        )
        fresh = [row for row in rows if (row["document_id"], row["fact_id"]) not in self._listed_facts]
        facts: list[GraphFact] = []
        self._facts.collect(rows=fresh, limit=room, out=facts)
        self._listed_facts.update((fact.document_id, fact.fact_id) for fact in facts)
        return facts

    def _new_entity_ids(self, *, document_id: str, sequence: int) -> list[str]:
        """List the projected IDs of entities mentioned in the chunk and not yet listed."""
        mentioned: set[str] = set()
        for row in self._session.fetch(body=mentions_in_chunk(document_id=document_id, sequence=sequence)):
            view = self._identity.view(name_key=row["name_key"])
            entity_id = view.projection.entity_ids.get((document_id, row["local_id"]))
            if entity_id is not None and entity_id not in self._listed_entities:
                mentioned.add(entity_id)
        room = MAX_CHUNK_CONTEXT_ENTITIES - len(self._listed_entities)
        chosen = sorted(mentioned)[:room]
        if len(mentioned) > room:
            self._session.note("result_limit")
        self._listed_entities.update(chosen)
        return chosen
