# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""In-memory stand-ins for the membership and source read ports, shared by the retrieval application tests."""

from __future__ import annotations

from dataclasses import dataclass

from docpipe.core.assets.common.domain.models.attachment_ref import AttachmentRef
from docpipe.core.assets.common.domain.ports.attachment_repository import AttachmentRepository
from docpipe.core.operators.graph.domain.ports.library_membership import (
    LibraryMembershipPort,
    MembershipLimitExceededError,
    MembershipUnavailableError,
)
from docpipe.core.operators.graph.domain.ports.source_chunk_read import SourceChunkReadPort, SourceReadError, SourceRow
from docpipe.core.operators.graph.domain.projection import SetGrant
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ReadScope

NAMESPACE = "library-ns"
CALLER = "caller-1"
LOCAL_PRINCIPAL = "<local-principal>"


class InMemoryAttachments(AttachmentRepository):
    """Attachment references keyed by document set ID."""

    def __init__(self, *, refs: dict[str, AttachmentRef]) -> None:
        self._refs = refs

    def save(self, *, asset_id: str, data: AttachmentRef) -> None:
        self._refs[asset_id] = data

    def get(self, *, asset_id: str) -> AttachmentRef | None:
        return self._refs.get(asset_id)

    def delete(self, *, asset_id: str) -> bool:
        return self._refs.pop(asset_id, None) is not None

    def exists(self, *, asset_id: str) -> bool:
        return asset_id in self._refs


@dataclass
class FakeDocument:
    doc_hash: str | None
    users: tuple[str, ...] | None = None
    chunks: tuple[str, ...] = ("chunk zero",)


class FakeSourceStore(LibraryMembershipPort, SourceChunkReadPort):
    """Holds attachment rows per set and records every read so tests can prove what was never touched."""

    def __init__(self) -> None:
        self.sets: dict[str, dict[str, FakeDocument]] = {}
        self.broken_sets: set[str] = set()
        self.vanished_rows: set[tuple[str, str]] = set()
        self.unreadable_rows: set[tuple[str, str]] = set()
        self.unreadable_chunks: set[tuple[str, str]] = set()
        self.inventory_calls: list[str] = []
        self.row_reads: list[tuple[str, str]] = []
        self.chunk_reads: list[tuple[str, str, int]] = []

    def add(self, *, set_id: str, document_id: str, document: FakeDocument) -> None:
        self.sets.setdefault(set_id, {})[document_id] = document

    def list_revisions(self, *, set_id: str, max_documents: int, deadline: CallDeadline) -> dict[str, str | None]:
        self.inventory_calls.append(set_id)
        if set_id in self.broken_sets or set_id not in self.sets:
            raise MembershipUnavailableError("unreadable")
        documents = self.sets[set_id]
        if len(documents) > max_documents:
            raise MembershipLimitExceededError("too many documents")
        return {doc_id: _revision(doc.doc_hash) for doc_id, doc in documents.items()}

    def read_source_row(self, *, set_id: str, document_id: str, deadline: CallDeadline) -> SourceRow | None:
        self.row_reads.append((set_id, document_id))
        if (set_id, document_id) in self.unreadable_rows:
            raise SourceReadError("unreadable")
        document = self.sets.get(set_id, {}).get(document_id)
        if document is None or (set_id, document_id) in self.vanished_rows:
            return None
        return SourceRow(revision=_revision(document.doc_hash), allowed_users=document.users)

    def read_chunk_text(
        self, *, set_id: str, document_id: str, chunk_sequence_number: int, deadline: CallDeadline
    ) -> str | None:
        self.chunk_reads.append((set_id, document_id, chunk_sequence_number))
        if (set_id, document_id) in self.unreadable_chunks:
            raise SourceReadError("unreadable")
        document = self.sets.get(set_id, {}).get(document_id)
        if document is None or not 0 <= chunk_sequence_number < len(document.chunks):
            return None
        return document.chunks[chunk_sequence_number]

    def chunk_read_sets(self) -> set[str]:
        return {set_id for set_id, _, _ in self.chunk_reads}


def _revision(doc_hash: str | None) -> str | None:
    return None if doc_hash is None else f"content:{doc_hash}"


def make_grant(*, set_id: str, acl_state: str, documents: dict[str, str | None] | None = None) -> SetGrant:
    return SetGrant(set_id=set_id, acl_state=acl_state, documents=documents or {})


def make_scope(*grants: SetGrant, caller: str = CALLER) -> ReadScope:
    return ReadScope(library_id="library-1", caller=caller, namespace=NAMESPACE, grants=tuple(grants))
