# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Storage contract of the graph sink. Both backends honour it identically."""

from abc import ABC, abstractmethod
from contextlib import AbstractContextManager
from typing import Any

from docpipe.core.operators.graph.domain.models import DocumentRows
from docpipe.core.operators.graph.domain.projection import EvidenceProjection, SetGrant, project_evidence

Row = dict[str, Any]


class GraphLockTimeout(RuntimeError):
    """A graph operation could not acquire its store lock in time."""


class GraphReadConflict(RuntimeError):
    """A publication committed during a graph read."""


class GraphTransaction(ABC):
    """Everything one document publication or removal does, inside one backend transaction."""

    @abstractmethod
    def delete_document(self, *, document_id: str) -> list[str] | None:
        """Remove a document with all its source-owned data and support pairs.

        Returns:
            The name keys of its local entities, or None when the document was not stored.
        """

    @abstractmethod
    def entities_named(self, *, name_keys: list[str]) -> list[Row]:
        """Return the stored local entities with these name keys.

        Each row carries the entity columns, its document's `source_revision` and `quotes`, the
        `[{"chunk_sequence", "quote"}]` list of its located mentions.
        """

    @abstractmethod
    def support_pairs(self, *, name_keys: list[str]) -> list[Row]:
        """Return the qualifying identity pairs stored for these name keys."""

    @abstractmethod
    def write_document(self, *, rows: DocumentRows, updates: list[Row]) -> None:
        """Store a document, its children and its support pairs. Completion is stamped last."""

    @abstractmethod
    def update_resolution(self, *, updates: list[Row]) -> None:
        """Change the entity assignment of stored local entities.

        Each update has `document_id`, `local_id`, `canonical_id`, `decision` and `candidates_json`.
        """


class GraphStorePort(ABC):
    """A graph namespace in one backend."""

    @property
    @abstractmethod
    def namespace(self) -> str:
        """The namespace every read and write of this store stays inside."""

    @abstractmethod
    def document_transaction(self) -> AbstractContextManager[GraphTransaction]:
        """Hold the namespace lock and one transaction; commit on exit, roll back on an exception."""

    @abstractmethod
    def read_documents(self, *, document_ids: list[str] | None = None) -> dict[str, DocumentRows]:
        """Return the stored rows of the given documents, or of every document when no ids are given."""

    @abstractmethod
    def entities_in_chunk(self, *, document_id: str, chunk_sequence: int) -> list[Row]:
        """Return the local entities that have a stored mention in the chunk."""

    def project_evidence(self, *, caller: str, grants: list[SetGrant]) -> EvidenceProjection:
        """Return the evidence `caller` may see through the trusted `grants`. Both backends apply the same rule."""
        document_ids = sorted({document_id for grant in grants for document_id in grant.documents})
        try:
            stored = self.read_documents(document_ids=document_ids)
        except GraphReadConflict:
            stored = {}
        return project_evidence(stored=stored, caller=caller, grants=grants)

    @abstractmethod
    def close(self) -> None:
        """Release the connection."""
