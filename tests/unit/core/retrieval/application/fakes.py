# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""In-memory stand-ins for the membership and source read ports, shared by the retrieval application tests."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from docpipe.core.assets.common.domain.models.attachment_ref import AttachmentRef
from docpipe.core.assets.common.domain.ports.attachment_repository import AttachmentRepository
from docpipe.core.operators.graph.domain.ports.library_membership import (
    LibraryMembershipPort,
    MemberDocument,
    MembershipLimitExceededError,
    MembershipUnavailableError,
)
from docpipe.core.operators.graph.domain.ports.source_chunk_read import (
    ChunkEvidence,
    SourceChunkReadPort,
    SourceReadError,
    SourceRow,
)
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
    pages: tuple[tuple[int, ...] | None, ...] | None = None
    document_name: str | None = None
    document_location: str | None = None


class FakeSourceStore(LibraryMembershipPort, SourceChunkReadPort):
    """Holds attachment rows per set and records every read so tests can prove what was never touched."""

    def __init__(self) -> None:
        self.sets: dict[str, dict[str, FakeDocument]] = {}
        self.broken_sets: set[str] = set()
        self.unlistable_sets: set[str] = set()
        self.unreadable_rows: set[tuple[str, str]] = set()
        self.inventory_calls: list[str] = []
        self.count_calls: list[str] = []
        self.users_requested: dict[str, bool] = {}
        self.reads: list[tuple[str, str]] = []
        self.chunk_reads: list[tuple[str, str, int]] = []
        self.on_read: Callable[[], None] | None = None

    def add(self, *, set_id: str, document_id: str, document: FakeDocument) -> None:
        self.sets.setdefault(set_id, {})[document_id] = document

    def list_revisions(
        self, *, set_id: str, max_documents: int, include_allowed_users: bool, deadline: CallDeadline
    ) -> dict[str, MemberDocument]:
        self.inventory_calls.append(set_id)
        self.users_requested[set_id] = include_allowed_users
        documents = self._readable_set(set_id=set_id)
        if set_id in self.unlistable_sets:
            raise MembershipUnavailableError("revisions cannot be listed")
        if len(documents) > max_documents:
            raise MembershipLimitExceededError("too many documents")
        return {
            doc_id: MemberDocument(
                revision=_revision(doc.doc_hash), allowed_users=doc.users if include_allowed_users else None
            )
            for doc_id, doc in documents.items()
        }

    def count_documents(self, *, set_id: str, deadline: CallDeadline) -> int:
        self.count_calls.append(set_id)
        return len(self._readable_set(set_id=set_id))

    def read_authorized_chunk(
        self,
        *,
        set_id: str,
        document_id: str,
        chunk_sequence_number: int,
        is_authorized: Callable[[SourceRow], bool],
        deadline: CallDeadline,
    ) -> str | None:
        evidence = self.read_authorized_chunk_evidence(
            set_id=set_id,
            document_id=document_id,
            chunk_sequence_number=chunk_sequence_number,
            is_authorized=is_authorized,
            deadline=deadline,
        )
        return None if evidence is None else evidence.text

    def read_authorized_chunk_evidence(
        self,
        *,
        set_id: str,
        document_id: str,
        chunk_sequence_number: int,
        is_authorized: Callable[[SourceRow], bool],
        deadline: CallDeadline,
    ) -> ChunkEvidence | None:
        self.reads.append((set_id, document_id))
        if self.on_read is not None:
            self.on_read()
        if (set_id, document_id) in self.unreadable_rows:
            raise SourceReadError("unreadable")
        document = self.sets.get(set_id, {}).get(document_id)
        if document is None or not is_authorized(
            SourceRow(revision=_revision(document.doc_hash), allowed_users=document.users)
        ):
            return None
        self.chunk_reads.append((set_id, document_id, chunk_sequence_number))
        if not 0 <= chunk_sequence_number < len(document.chunks):
            return None
        pages = (
            document.pages[chunk_sequence_number]
            if document.pages is not None and chunk_sequence_number < len(document.pages)
            else None
        )
        return ChunkEvidence(
            text=document.chunks[chunk_sequence_number],
            pages=pages,
            document_name=document.document_name,
            document_location=document.document_location,
        )

    def chunk_read_sets(self) -> set[str]:
        return {set_id for set_id, _, _ in self.chunk_reads}

    def _readable_set(self, *, set_id: str) -> dict[str, FakeDocument]:
        if self.on_read is not None:
            self.on_read()
        if set_id in self.broken_sets or set_id not in self.sets:
            raise MembershipUnavailableError("unreadable")
        return self.sets[set_id]


def expire_now(*, deadline: CallDeadline) -> None:
    """Make the deadline reach its end, as if the wall clock ran out during a read."""
    object.__setattr__(deadline, "expires_at", 0.0)


def _revision(doc_hash: str | None) -> str | None:
    return None if doc_hash is None else f"content:{doc_hash}"


def make_grant(*, set_id: str, acl_state: str, documents: dict[str, str | None] | None = None) -> SetGrant:
    return SetGrant(set_id=set_id, acl_state=acl_state, documents=documents or {})


def make_scope(*grants: SetGrant, caller: str = CALLER) -> ReadScope:
    return ReadScope(library_id="library-1", caller=caller, namespace=NAMESPACE, grants=tuple(grants))
