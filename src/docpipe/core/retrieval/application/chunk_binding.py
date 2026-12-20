# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Chunk binding proof: a graph chunk is usable only when a caller-authorised attachment holds the same text."""

from __future__ import annotations

from docpipe.core.operators.graph.domain.ports.source_chunk_read import SourceChunkReadPort, SourceReadError
from docpipe.core.operators.graph.domain.projection import ACL_PROTECTED, ACL_UNPROTECTED, SetGrant
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ReadScope, SourceGrant

_KNOWN_ACL_STATES = (ACL_PROTECTED, ACL_UNPROTECTED)


class AttachmentChunkBinding:
    """Proves graph chunks against each set's own current attachment, one chunk and one set at a time.

    The attachment row, not the copy stored in the graph, is the access authority: a protected set
    grants only when the row's current ``allowed_users`` lists the caller, and the chunk text of a
    denied set is never read.
    """

    def __init__(self, *, caller: str, reader: SourceChunkReadPort, reserved_principals: frozenset[str]) -> None:
        self._caller = caller
        self._reader = reader
        self._reserved_principals = reserved_principals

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
        if not graph_text or grant.acl_state not in _KNOWN_ACL_STATES:
            return None
        if grant.documents.get(document_id) != source_revision or deadline.expired():
            return None
        try:
            row = self._reader.read_source_row(set_id=grant.set_id, document_id=document_id, deadline=deadline)
            if row is None or row.revision != source_revision:
                return None
            if grant.acl_state == ACL_PROTECTED and not self._caller_listed(allowed_users=row.allowed_users):
                return None
            text = self._reader.read_chunk_text(
                set_id=grant.set_id,
                document_id=document_id,
                chunk_sequence_number=chunk_sequence_number,
                deadline=deadline,
            )
        except SourceReadError:
            return None
        if text != graph_text:
            return None
        return SourceGrant(set_id=grant.set_id, document_id=document_id, source_revision=source_revision), text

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

    def _caller_listed(self, *, allowed_users: tuple[str, ...] | None) -> bool:
        """An empty or missing list denies, and so does a reserved principal even when listed."""
        if not allowed_users:
            return False
        return self._caller in allowed_users and self._caller not in self._reserved_principals
