# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Authorized chunk recovery and quote/span validation bound to the chunk binding proof."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from docpipe.core.operators.graph.domain.ports.source_chunk_read import SourceChunkReadPort, SourceReadError, SourceRow
from docpipe.core.operators.graph.domain.projection import ACL_PROTECTED, ACL_UNPROTECTED, SetGrant
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ChunkRef, ReasonCode, SourceGrant
from docpipe.core.retrieval.application.caller_access import caller_is_listed

_KNOWN_ACL_STATES = (ACL_PROTECTED, ACL_UNPROTECTED)
_UNAVAILABLE: ReasonCode = "source_unavailable"


@dataclass(frozen=True, kw_only=True)
class RecoveredChunk:
    """Authorized attachment chunk text and nullable citation provenance for one proved binding."""

    grant: SourceGrant
    chunk_sequence_number: int
    text: str
    pages: tuple[int, ...] | None
    document_name: str | None
    document_location: str | None


@dataclass(frozen=True, kw_only=True)
class RecoveredEvidence:
    """Citation-ready evidence validated against the proved attachment chunk."""

    grant: SourceGrant
    chunk_sequence_number: int
    quote: str
    quote_start: int | None
    quote_end: int | None
    source_text: str
    pages: tuple[int, ...] | None
    document_name: str | None
    document_location: str | None


@dataclass(frozen=True, kw_only=True)
class RecoveryResult[T]:
    """Outcome of a source recovery attempt; every failure carries a bounded reason code."""

    value: T | None = None
    reason: ReasonCode | None = None

    def __post_init__(self) -> None:
        if (self.value is None) != (self.reason is not None):
            raise ValueError("value must be None if and only if reason is set")


def normalize_whitespace_only(*, text: str) -> str:
    """Collapse Unicode spaces (category Zs) and whitespace runs into single ASCII spaces.

    Preserves character case to match the extraction contract's whitespace-only quote check.
    """
    spaced = "".join(" " if char.isspace() or unicodedata.category(char) == "Zs" else char for char in text)
    return " ".join(spaced.split())


class SourceRecoveryService:
    """Recovers exact chunk text, citation provenance and validated quotes after proving chunk binding.

    Quote and offset checks run strictly after the attachment row passes revision, ACL and exact-text
    proof, so a matching quote under an unproved or revoked revision is always omitted.
    """

    def __init__(self, *, caller: str, reader: SourceChunkReadPort, reserved_principals: frozenset[str]) -> None:
        self._caller = caller
        self._reader = reader
        self._reserved_principals = reserved_principals

    def recover_chunk(
        self,
        *,
        grant: SetGrant,
        chunk: ChunkRef,
        source_revision: str,
        graph_text: str | None,
        deadline: CallDeadline,
    ) -> RecoveryResult[RecoveredChunk]:
        """Prove the chunk binding and return exact attachment text with nullable provenance."""
        if not graph_text or grant.acl_state not in _KNOWN_ACL_STATES:
            return RecoveryResult(reason=_UNAVAILABLE)
        if grant.documents.get(chunk.document_id) != source_revision or deadline.expired():
            return RecoveryResult(reason=_UNAVAILABLE)
        try:
            evidence = self._reader.read_authorized_chunk_evidence(
                set_id=grant.set_id,
                document_id=chunk.document_id,
                chunk_sequence_number=chunk.chunk_sequence_number,
                is_authorized=lambda row: self._authorizes(
                    row=row, acl_state=grant.acl_state, source_revision=source_revision
                ),
                deadline=deadline,
            )
        except SourceReadError:
            return RecoveryResult(reason=_UNAVAILABLE)
        if evidence is None or evidence.text != graph_text or deadline.expired():
            return RecoveryResult(reason=_UNAVAILABLE)
        proved = SourceGrant(set_id=grant.set_id, document_id=chunk.document_id, source_revision=source_revision)
        return RecoveryResult(
            value=RecoveredChunk(
                grant=proved,
                chunk_sequence_number=chunk.chunk_sequence_number,
                text=evidence.text,
                pages=evidence.pages,
                document_name=evidence.document_name,
                document_location=evidence.document_location,
            )
        )

    def recover_evidence(
        self,
        *,
        grant: SetGrant,
        chunk: ChunkRef,
        source_revision: str,
        graph_text: str | None,
        quote: str,
        quote_start: int | None,
        quote_end: int | None,
        deadline: CallDeadline,
    ) -> RecoveryResult[RecoveredEvidence]:
        """Prove the chunk binding first, then validate quote and offsets against the proved text."""
        recovered = self.recover_chunk(
            grant=grant, chunk=chunk, source_revision=source_revision, graph_text=graph_text, deadline=deadline
        )
        if recovered.value is None:
            return RecoveryResult(reason=_UNAVAILABLE)
        proved_chunk = recovered.value
        if not self._quote_matches_chunk(
            source_text=proved_chunk.text, quote=quote, quote_start=quote_start, quote_end=quote_end
        ):
            return RecoveryResult(reason=_UNAVAILABLE)
        return RecoveryResult(
            value=RecoveredEvidence(
                grant=proved_chunk.grant,
                chunk_sequence_number=proved_chunk.chunk_sequence_number,
                quote=quote,
                quote_start=quote_start,
                quote_end=quote_end,
                source_text=proved_chunk.text,
                pages=proved_chunk.pages,
                document_name=proved_chunk.document_name,
                document_location=proved_chunk.document_location,
            )
        )

    def _authorizes(self, *, row: SourceRow, acl_state: str, source_revision: str) -> bool:
        """The attachment row must hold the proved revision and, when protected, still list the caller."""
        if row.revision != source_revision:
            return False
        if acl_state != ACL_PROTECTED:
            return True
        return caller_is_listed(
            caller=self._caller, allowed_users=row.allowed_users, reserved_principals=self._reserved_principals
        )

    @staticmethod
    def _quote_matches_chunk(*, source_text: str, quote: str, quote_start: int | None, quote_end: int | None) -> bool:
        """Validate quote text and optional offsets using whitespace-only comparison."""
        if not isinstance(quote, str):
            return False
        normalized_quote = normalize_whitespace_only(text=quote)
        if not normalized_quote:
            return False
        if quote_start is None and quote_end is None:
            return normalized_quote in normalize_whitespace_only(text=source_text)
        if quote_start is None or quote_end is None:
            return False
        if isinstance(quote_start, bool) or isinstance(quote_end, bool):
            return False
        if not isinstance(quote_start, int) or not isinstance(quote_end, int):
            return False
        if not 0 <= quote_start < quote_end <= len(source_text):
            return False
        return normalize_whitespace_only(text=source_text[quote_start:quote_end]) == normalized_quote
