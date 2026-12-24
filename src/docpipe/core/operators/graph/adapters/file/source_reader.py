# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Document rows, chunk rows and chunk binding proofs of one read call, each fetched and proved once."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass

from docpipe.core.operators.graph.adapters.file.read_session import ReadSession, ReadStop, Row
from docpipe.core.operators.graph.adapters.file.read_sql import chunks_by_keys, documents_by_id
from docpipe.core.operators.graph.domain.chunk_pages import pages_from_structure
from docpipe.core.operators.graph.domain.ports.graph_read import ChunkBindingVerifier, GraphChunk
from docpipe.core.operators.graph.domain.projection import SetGrant
from docpipe.core.operators.graph.domain.read_contract import ChunkRef, SourceGrant


@dataclass(frozen=True, kw_only=True)
class DocumentInfo:
    """A stored document that is in scope and the grants that serve exactly its stored revision.

    No grants means the document is in scope but no set serves its stored revision.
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
        self._load_chunk_rows(keys=[(document_id, sequence)])
        return self._chunk_rows[(document_id, sequence)]

    def load_proofs(self, *, keys: Iterable[tuple[str, int]]) -> None:
        """Prove many chunk bindings together, or note `source_unavailable`; at the deadline none of them is kept."""
        wanted = [key for key in dict.fromkeys(keys) if key not in self._proofs]
        if not wanted:
            return
        documents = self.documents(document_ids=[document_id for document_id, _ in wanted])
        served = {document_id for document_id, document in documents.items() if document and document.grants}
        self._load_chunk_rows(keys=[key for key in wanted if key[0] in served])
        proofs: dict[tuple[str, int], ProvenChunk] = {}
        for grant in sorted(self._session.scope.active_grants, key=lambda grant: grant.set_id):
            proofs |= self._prove_with(grant=grant, keys=[key for key in wanted if key not in proofs])
            if self._session.deadline.expired():
                raise ReadStop(reason="deadline")
        for key in wanted:
            self._proofs[key] = proofs.get(key)
            if key not in proofs:
                self._session.note("source_unavailable")

    def proven_chunk(self, *, document_id: str, sequence: int) -> ProvenChunk | None:
        """Prove a chunk binding, or return None and note `source_unavailable`."""
        self.load_proofs(keys=[(document_id, sequence)])
        return self._proofs[(document_id, sequence)]

    def _load_chunk_rows(self, *, keys: list[tuple[str, int]]) -> None:
        """Fetch the chunk rows that this call has not read yet."""
        missing = [key for key in keys if key not in self._chunk_rows]
        if not missing:
            return
        rows = self._session.fetch(body=chunks_by_keys(keys=missing))
        self._chunk_rows.update(dict.fromkeys(missing))
        self._chunk_rows.update({(row["document_id"], row["sequence"]): row for row in rows})

    def _prove_with(self, *, grant: SetGrant, keys: list[tuple[str, int]]) -> dict[tuple[str, int], ProvenChunk]:
        """Prove the chunks whose document this set serves at the stored revision."""
        chunks = []
        for document_id, sequence in keys:
            document = self._documents[document_id]
            row = self._chunk_rows.get((document_id, sequence))
            if document is not None and row is not None and grant in document.grants:
                ref = ChunkRef(document_id=document_id, chunk_sequence_number=sequence)
                chunks.append(GraphChunk(ref=ref, source_revision=document.source_revision, text=row["text"]))
        if not chunks:
            return {}
        proved = {}
        proofs = self._verifier.prove_chunks(grant=grant, chunks=chunks, deadline=self._session.deadline)
        for ref, (source_grant, source_text) in proofs.items():
            key = (ref.document_id, ref.chunk_sequence_number)
            document, row = self._documents[ref.document_id], self._chunk_rows[key]
            assert document is not None
            assert row is not None
            proved[key] = ProvenChunk(
                document=document,
                sequence=ref.chunk_sequence_number,
                source_text=source_text,
                pages=pages_from_structure(json.loads(row["structure_json"]) if row["structure_json"] else None),
                grant=source_grant,
            )
        return proved

    def _document_info(self, *, row: Row) -> DocumentInfo:
        """Attach the grants that serve exactly the stored revision."""
        grants = tuple(
            sorted(
                (
                    grant
                    for grant in self._session.scope.active_grants
                    if grant.documents.get(row["document_id"]) == row["source_revision"]
                ),
                key=lambda grant: grant.set_id,
            )
        )
        return DocumentInfo(
            document_id=row["document_id"], name=row["name"], source_revision=row["source_revision"], grants=grants
        )
