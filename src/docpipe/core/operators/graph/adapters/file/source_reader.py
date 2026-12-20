# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Document rows, chunk rows and chunk binding proofs of one read call, each fetched and proved once."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from docpipe.core.operators.graph.adapters.file.read_session import ReadSession, Row
from docpipe.core.operators.graph.adapters.file.read_sql import chunk_by_key, documents_by_id
from docpipe.core.operators.graph.domain.ports.graph_read import ChunkBindingVerifier
from docpipe.core.operators.graph.domain.projection import ACL_UNPROTECTED, SetGrant
from docpipe.core.operators.graph.domain.read_contract import SourceGrant


@dataclass(frozen=True, kw_only=True)
class DocumentInfo:
    """An authorized stored document and the grants that serve exactly its stored revision.

    No grants means the caller may read the document but no set serves its stored revision.
    """

    document_id: str
    name: str
    source_revision: str
    grants: tuple[SetGrant, ...]


@dataclass(frozen=True, kw_only=True)
class ProvenChunk:
    """A graph chunk whose text equals the chunk of an authorized attachment."""

    document: DocumentInfo
    sequence: int
    source_text: str
    pages: tuple[int, ...] | None
    grant: SourceGrant


class SourceReader:
    """Reads documents and chunks through the call's scope and proves each chunk binding once."""

    def __init__(self, *, session: ReadSession, verifier: ChunkBindingVerifier) -> None:
        self._session = session
        self._verifier = verifier
        self._documents: dict[str, DocumentInfo | None] = {}
        self._chunk_rows: dict[tuple[str, int], Row | None] = {}
        self._proofs: dict[tuple[str, int], ProvenChunk | None] = {}

    def documents(self, *, document_ids: list[str]) -> dict[str, DocumentInfo | None]:
        """Return each authorized document by ID, or None when the caller may not read it."""
        missing = sorted({document_id for document_id in document_ids if document_id not in self._documents})
        if missing:
            rows = self._session.fetch(body=documents_by_id(document_ids=missing), authorized_only=True)
            found = {row["document_id"]: self._document_info(row=row) for row in rows}
            self._documents.update({document_id: found.get(document_id) for document_id in missing})
        return {document_id: self._documents[document_id] for document_id in document_ids}

    def chunk_row(self, *, document_id: str, sequence: int) -> Row | None:
        """Return the stored chunk of a document served at its stored revision, or None."""
        key = (document_id, sequence)
        if key not in self._chunk_rows:
            rows = self._session.fetch(body=chunk_by_key(document_id=document_id, sequence=sequence))
            self._chunk_rows[key] = rows[0] if rows else None
        return self._chunk_rows[key]

    def proven_chunk(self, *, document_id: str, sequence: int) -> ProvenChunk | None:
        """Prove a chunk binding, or return None and note `source_unavailable`."""
        key = (document_id, sequence)
        if key not in self._proofs:
            self._proofs[key] = self._prove(document_id=document_id, sequence=sequence)
            if self._proofs[key] is None:
                self._session.note("source_unavailable")
        return self._proofs[key]

    def _prove(self, *, document_id: str, sequence: int) -> ProvenChunk | None:
        document = self.documents(document_ids=[document_id])[document_id]
        row = self.chunk_row(document_id=document_id, sequence=sequence) if document and document.grants else None
        if document is None or row is None:
            return None
        for grant in document.grants:
            proof = self._verifier.prove_chunk(
                grant=grant,
                document_id=document_id,
                source_revision=document.source_revision,
                chunk_sequence_number=sequence,
                graph_text=row["text"],
                deadline=self._session.deadline,
            )
            if proof is not None:
                source_grant, source_text = proof
                return ProvenChunk(
                    document=document,
                    sequence=sequence,
                    source_text=source_text,
                    pages=_pages_of(structure_json=row["structure_json"]),
                    grant=source_grant,
                )
        return None

    def _document_info(self, *, row: Row) -> DocumentInfo:
        scope = self._session.scope
        allowed = None if row["allowed_users"] is None else json.loads(row["allowed_users"])
        grants = tuple(
            sorted(
                (
                    grant
                    for grant in scope.active_grants
                    if grant.documents.get(row["document_id"]) == row["source_revision"]
                    and (grant.acl_state == ACL_UNPROTECTED or (allowed is not None and scope.caller in allowed))
                ),
                key=lambda grant: grant.set_id,
            )
        )
        return DocumentInfo(
            document_id=row["document_id"], name=row["name"], source_revision=row["source_revision"], grants=grants
        )


def _pages_of(*, structure_json: str | None) -> tuple[int, ...] | None:
    """Native page numbers recorded for a chunk, in order without duplicates, or None when unknown."""
    if structure_json is None:
        return None
    structure: Any = json.loads(structure_json)
    page_numbers = sorted({page["page_no"] for page in structure.get("pages") or [] if "page_no" in page})
    return tuple(page_numbers) or None
