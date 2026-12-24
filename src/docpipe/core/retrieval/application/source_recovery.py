# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Authorized chunk recovery and quote/span validation bound to the chunk binding proof."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from docpipe.core.operators.graph.domain.ports.graph_read import GraphChunk
from docpipe.core.operators.graph.domain.ports.source_chunk_read import SourceChunkReadPort
from docpipe.core.operators.graph.domain.projection import SetGrant
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ChunkRef, SourceGrant
from docpipe.core.retrieval.application.chunk_binding import AttachmentChunkBinding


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


def normalize_whitespace_only(*, text: str) -> str:
    """Collapse whitespace runs into single ASCII spaces while preserving case."""
    return " ".join(text.split())


class SourceRecoveryService:
    """Recovers exact chunk text, citation provenance and validated quotes after proving chunk binding.

    Quote and offset checks run strictly after the attachment row passes revision, ACL and exact-text
    proof, so a matching quote under an unproved or revoked revision is always omitted.
    """

    def __init__(self, *, caller: str, reader: SourceChunkReadPort, reserved_principals: frozenset[str]) -> None:
        self._binding = AttachmentChunkBinding(caller=caller, reader=reader, reserved_principals=reserved_principals)

    def recover_chunks(
        self, *, grant: SetGrant, chunks: Sequence[GraphChunk], deadline: CallDeadline
    ) -> dict[ChunkRef, RecoveredChunk]:
        """Return the attachment text and provenance of every chunk this set proves, with one read."""
        proved = self._binding.prove_chunks_evidence(grant=grant, chunks=chunks, deadline=deadline)
        return {
            ref: RecoveredChunk(
                grant=source,
                chunk_sequence_number=ref.chunk_sequence_number,
                text=evidence.text,
                pages=evidence.pages,
                document_name=evidence.document_name,
                document_location=evidence.document_location,
            )
            for ref, (source, evidence) in proved.items()
        }

    @classmethod
    def recover_evidence(
        cls, *, chunk: RecoveredChunk, quote: str, quote_start: int | None, quote_end: int | None
    ) -> RecoveredEvidence | None:
        """Return the evidence of a quote, or None when the proved chunk does not hold it at its offsets."""
        if not cls._quote_matches_chunk(
            source_text=chunk.text, quote=quote, quote_start=quote_start, quote_end=quote_end
        ):
            return None
        return RecoveredEvidence(
            grant=chunk.grant,
            chunk_sequence_number=chunk.chunk_sequence_number,
            quote=quote,
            quote_start=quote_start,
            quote_end=quote_end,
            source_text=chunk.text,
            pages=chunk.pages,
            document_name=chunk.document_name,
            document_location=chunk.document_location,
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
