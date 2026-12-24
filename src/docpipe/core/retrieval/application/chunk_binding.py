# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Chunk binding proof: a graph chunk is usable only when a caller-authorised attachment holds the same text."""

from __future__ import annotations

from collections.abc import Sequence

from docpipe.core.operators.graph.domain.ports.graph_read import GraphChunk
from docpipe.core.operators.graph.domain.ports.source_chunk_read import (
    ChunkEvidence,
    SourceChunkReadPort,
    SourceReadError,
    SourceRow,
)
from docpipe.core.operators.graph.domain.projection import ACL_PROTECTED, ACL_UNPROTECTED, SetGrant
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ChunkRef, ReadScope, SourceGrant
from docpipe.core.retrieval.application.caller_access import caller_is_listed

_KNOWN_ACL_STATES = (ACL_PROTECTED, ACL_UNPROTECTED)


class AttachmentChunkBinding:
    """Proves graph chunks against each set's own current attachment, one set at a time.

    The attachment row, not the copy stored in the graph, is the access authority: a protected set
    grants only when the row's current ``allowed_users`` lists the caller. The reader selects the chunk
    column only for a row this check accepts, and checks the row that carries the text a second time.
    """

    def __init__(self, *, caller: str, reader: SourceChunkReadPort, reserved_principals: frozenset[str]) -> None:
        self._caller = caller
        self._reader = reader
        self._reserved_principals = reserved_principals

    def prove_chunk_evidence(
        self,
        *,
        grant: SetGrant,
        document_id: str,
        source_revision: str,
        chunk_sequence_number: int,
        graph_text: str | None,
        deadline: CallDeadline,
    ) -> tuple[SourceGrant, ChunkEvidence] | None:
        """Return the proved grant and attachment evidence, or None when this set does not prove the chunk."""
        if not graph_text or grant.acl_state not in _KNOWN_ACL_STATES:
            return None
        if grant.documents.get(document_id) != source_revision or deadline.expired():
            return None
        try:
            evidence = self._reader.read_authorized_chunk_evidence(
                set_id=grant.set_id,
                document_id=document_id,
                chunk_sequence_number=chunk_sequence_number,
                is_authorized=lambda row: self._authorizes(
                    row=row, acl_state=grant.acl_state, source_revision=source_revision
                ),
                deadline=deadline,
            )
        except SourceReadError:
            return None
        if evidence is None or evidence.text != graph_text or deadline.expired():
            return None
        return SourceGrant(set_id=grant.set_id, document_id=document_id, source_revision=source_revision), evidence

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
        """Return the proved grant and attachment text, or None when this set does not prove the chunk."""
        proved = self.prove_chunk_evidence(
            grant=grant,
            document_id=document_id,
            source_revision=source_revision,
            chunk_sequence_number=chunk_sequence_number,
            graph_text=graph_text,
            deadline=deadline,
        )
        return None if proved is None else (proved[0], proved[1].text)

    def prove_chunks(
        self, *, grant: SetGrant, chunks: Sequence[GraphChunk], deadline: CallDeadline
    ) -> dict[ChunkRef, tuple[SourceGrant, str]]:
        """Return the proved grant and attachment text of every chunk this set proves."""
        proved = self.prove_chunks_evidence(grant=grant, chunks=chunks, deadline=deadline)
        return {ref: (source, evidence.text) for ref, (source, evidence) in proved.items()}

    def prove_chunks_evidence(
        self, *, grant: SetGrant, chunks: Sequence[GraphChunk], deadline: CallDeadline
    ) -> dict[ChunkRef, tuple[SourceGrant, ChunkEvidence]]:
        """Prove many chunks of one set with one read; a chunk this set does not prove is left out."""
        if grant.acl_state not in _KNOWN_ACL_STATES:
            return {}
        # Callers can ask for one chunk with different texts, so every asked text is kept.
        texts: dict[ChunkRef, set[str]] = {}
        revisions: dict[str, str] = {}
        for chunk in chunks:
            document_id = chunk.ref.document_id
            if chunk.text and grant.documents.get(document_id) == chunk.source_revision:
                texts.setdefault(chunk.ref, set()).add(chunk.text)
                revisions[document_id] = chunk.source_revision
        if not texts or deadline.expired():
            return {}
        try:
            read = self._reader.read_authorized_chunks(
                set_id=grant.set_id,
                chunks=list(texts),
                is_authorized=lambda document_id, row: self._authorizes(
                    row=row, acl_state=grant.acl_state, source_revision=revisions[document_id]
                ),
                deadline=deadline,
            )
        except SourceReadError:
            return {}
        if deadline.expired():
            return {}
        proved = {}
        for ref, evidence in read.items():
            if evidence.text not in texts[ref]:
                continue
            source = SourceGrant(
                set_id=grant.set_id, document_id=ref.document_id, source_revision=revisions[ref.document_id]
            )
            proved[ref] = (source, evidence)
        return proved

    def granting_sets(
        self,
        *,
        scope: ReadScope,
        document_id: str,
        source_revision: str,
        chunk_sequence_number: int,
        graph_text: str | None,
        deadline: CallDeadline,
    ) -> tuple[SourceGrant, ...]:
        """Return the grant of every set whose own attachment proves the chunk, in scope order."""
        granted: list[SourceGrant] = []
        for grant in scope.active_grants:
            proved = self.prove_chunk(
                grant=grant,
                document_id=document_id,
                source_revision=source_revision,
                chunk_sequence_number=chunk_sequence_number,
                graph_text=graph_text,
                deadline=deadline,
            )
            if proved is not None:
                granted.append(proved[0])
        return tuple(granted)

    def _authorizes(self, *, row: SourceRow, acl_state: str, source_revision: str) -> bool:
        """The row must still hold the proved revision and, when protected, still list the caller."""
        if row.revision != source_revision:
            return False
        if acl_state != ACL_PROTECTED:
            return True
        return caller_is_listed(
            caller=self._caller, allowed_users=row.allowed_users, reserved_principals=self._reserved_principals
        )
