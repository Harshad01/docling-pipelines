# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Exact recovery of a chunk's text from a vector index, under the chunk binding proof.

A vector hit never replaces graph or attachment text. The index is read only for a chunk whose binding is
already proved, and only when the target documents every identity field. There is no similarity search and
no unfiltered read: anything not provable is withheld as ``unavailable`` or ``source_unavailable``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from docpipe.core.assets.derivatives.domain.models.derivative import VectorStoreDerivative
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.graph.domain.projection import ACL_PROTECTED, SetGrant
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ReadEnvelope, ReasonCode, SourceGrant
from docpipe.core.retrieval.application.chunk_binding import AttachmentChunkBinding
from docpipe.core.retrieval.domain.ports.vector_chunk_read import (
    AclFilter,
    ExactChunkFields,
    ExactChunkRequest,
    VectorChunkReadPort,
    VectorReadError,
)
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()


@dataclass(frozen=True, kw_only=True)
class ChunkIdentityFields:
    """Index fields that document a chunk's original sequence number, revision and set scope.

    None means the target does not document that field. The column mapping of a vector store carries none of
    the three, so they come from whoever documents the index.
    """

    chunk_sequence_number: str | None = None
    revision: str | None = None
    set_scope: str | None = None


@dataclass(frozen=True, kw_only=True)
class HydratedChunk:
    """Chunk text read from the vector index, with the grant that proved its binding."""

    grant: SourceGrant
    text: str


@dataclass(frozen=True, kw_only=True)
class _ExactTarget:
    """A vector store that can be read exactly: its reader, its documented fields and its ACL field."""

    reader: VectorChunkReadPort
    fields: ExactChunkFields
    acl_field: str | None


class VectorChunkHydration:
    """Reads one chunk from a vector index only by exact documented identity and only after its binding is proved."""

    def __init__(
        self, *, caller: str, binding: AttachmentChunkBinding, readers: Mapping[str, VectorChunkReadPort]
    ) -> None:
        self._caller = caller
        self._binding = binding
        self._readers = readers

    def hydrate(
        self,
        *,
        store: VectorStoreDerivative,
        identity: ChunkIdentityFields,
        grant: SetGrant,
        document_id: str,
        source_revision: str,
        chunk_sequence_number: int,
        graph_text: str | None,
        deadline: CallDeadline,
    ) -> ReadEnvelope[HydratedChunk]:
        """Return the hydrated chunk, or an empty envelope carrying why it is withheld.

        ``unavailable``: the target is unmapped, has no usable reader, cannot filter a protected set, or failed.
        ``source_unavailable``: the binding is unproved, or the index holds no row or a different text.
        """
        protected = grant.acl_state == ACL_PROTECTED
        target = self._exact_target(store=store, identity=identity, protected=protected)
        if target is None:
            return self._withheld(reason="unavailable")

        proved = self._binding.prove_chunk(
            grant=grant,
            document_id=document_id,
            source_revision=source_revision,
            chunk_sequence_number=chunk_sequence_number,
            graph_text=graph_text,
            deadline=deadline,
        )
        if proved is None:
            return self._withheld(reason="source_unavailable")
        source_grant, attachment_text = proved

        request = ExactChunkRequest(
            index=store.path,
            fields=target.fields,
            document_id=document_id,
            chunk_sequence_number=chunk_sequence_number,
            source_revision=source_grant.source_revision,
            set_id=source_grant.set_id,
            acl=AclFilter(field=target.acl_field, user=self._caller) if protected and target.acl_field else None,
        )
        try:
            vector_text = target.reader.read_exact_chunk(request=request, deadline=deadline)
        except VectorReadError:
            return self._withheld(reason="deadline" if deadline.expired() else "unavailable")
        if deadline.expired():
            return self._withheld(reason="deadline")
        if vector_text != attachment_text:
            return self._withheld(reason="source_unavailable")
        return ReadEnvelope(items=(HydratedChunk(grant=source_grant, text=vector_text),), incomplete=False)

    def _exact_target(
        self, *, store: VectorStoreDerivative, identity: ChunkIdentityFields, protected: bool
    ) -> _ExactTarget | None:
        """Return the readable target, or None when any identity field, reader or ACL capability is missing."""
        reader = self._readers.get(store.provider)
        if reader is None:
            return None
        acl_field = self._named(store.column_mapping.allowed_users)
        fields = self._documented_fields(store=store, identity=identity, acl_field=acl_field)
        if fields is None:
            return None
        if protected and (not reader.supports_acl_filter or acl_field is None):
            return None
        return _ExactTarget(reader=reader, fields=fields, acl_field=acl_field)

    @staticmethod
    def _documented_fields(
        *, store: VectorStoreDerivative, identity: ChunkIdentityFields, acl_field: str | None
    ) -> ExactChunkFields | None:
        """Combine the store's column mapping with the documented identity fields.

        Only the document key and the text field have upstream defaults, and only when no name is mapped at
        all: a blank mapped name fails closed. The document key is a document key, never a chunk primary
        key, so the chunk sequence number, revision and set scope must each be documented, and no two fields,
        the ACL field included, may share a name.
        """
        column_mapping = store.column_mapping
        document_id = VectorChunkHydration._mapped_or_default(
            name=column_mapping.document_id, default=OperatorConstants.VectorDB.DEFAULT_DOCUMENT_ID_FIELD
        )
        text = VectorChunkHydration._mapped_or_default(
            name=column_mapping.text, default=OperatorConstants.VectorDB.DEFAULT_TEXT_FIELD_NAME
        )
        chunk_sequence_number = VectorChunkHydration._named(identity.chunk_sequence_number)
        revision = VectorChunkHydration._named(identity.revision)
        set_scope = VectorChunkHydration._named(identity.set_scope)
        if (
            document_id is None
            or chunk_sequence_number is None
            or revision is None
            or set_scope is None
            or text is None
        ):
            return None
        names = [document_id, chunk_sequence_number, revision, set_scope, text]
        if acl_field is not None:
            names.append(acl_field)
        if len(set(names)) != len(names):
            return None
        return ExactChunkFields(
            document_id=document_id,
            chunk_sequence_number=chunk_sequence_number,
            revision=revision,
            set_scope=set_scope,
            text=text,
        )

    @staticmethod
    def _mapped_or_default(*, name: str | None, default: str) -> str | None:
        """The default when nothing is mapped; the trimmed name when mapped; None when the mapped name is blank."""
        return default if name is None else VectorChunkHydration._named(name)

    @staticmethod
    def _named(field_name: str | None) -> str | None:
        """Return the trimmed field name, or None when it is missing or blank."""
        return (field_name or "").strip() or None

    @staticmethod
    def _withheld(*, reason: ReasonCode) -> ReadEnvelope[HydratedChunk]:
        """An empty, incomplete envelope that carries only the reason code."""
        logger.debug("Vector chunk hydration withheld: %s", reason)
        return ReadEnvelope(items=(), incomplete=True, reasons=(reason,))
