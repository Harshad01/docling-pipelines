# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The extraction result of one document, in the records of the shared Arrow payload."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from docpipe.core.operators.extract.kg.domain.models import STATUS_FAILED
from docpipe.core.operators.graph.domain.models import Evidence


@dataclass
class DocumentResult:
    """Entities, facts, aliases, chunk outcomes and card of one document, plus what the run metadata reports.

    `failure` is set once when any chunk or the document failed: the sink must then keep its previous revision.
    """

    entities: list[dict[str, Any]] = field(default_factory=list)
    facts: list[dict[str, Any]] = field(default_factory=list)
    aliases: list[dict[str, Any]] = field(default_factory=list)
    chunk_status: list[dict[str, Any]] = field(default_factory=list)
    card: dict[str, Any] | None = None
    failure: str | None = None
    warnings: list[str] = field(default_factory=list)
    counts: Counter[str] = field(default_factory=Counter)
    source_counts: Counter[str] = field(default_factory=Counter)
    call_counts: Counter[str] = field(default_factory=Counter)
    timings: defaultdict[str, float] = field(default_factory=lambda: defaultdict(float))

    @classmethod
    def failed(cls, *, reason: str, chunk_sequences: tuple[int, ...] = ()) -> "DocumentResult":
        """Return the result of a document that failed before extraction: one failed outcome per readable chunk."""
        sequences: tuple[int | None, ...] = chunk_sequences or (None,)
        statuses = [chunk_outcome(sequence=sequence, status=STATUS_FAILED, reason=reason) for sequence in sequences]
        return cls(chunk_status=statuses, failure=reason)


def evidence_record(*, evidence: Evidence) -> dict[str, Any]:
    """Return an evidence record of the Arrow payload."""
    return {
        "document_id": evidence.document_id,
        "chunk_sequence_number": evidence.chunk_sequence_number,
        "quote": evidence.quote,
        "quote_start": evidence.quote_start,
        "quote_end": evidence.quote_end,
        "source_refs": list(evidence.source_refs),
    }


def chunk_outcome(
    *,
    sequence: int | None,
    status: str,
    reason: str | None = None,
    sources: list[str] | None = None,
    accepted_facts: int = 0,
    flagged_facts: int = 0,
) -> dict[str, Any]:
    """Return a chunk outcome record of the Arrow payload."""
    return {
        "chunk_sequence_number": sequence,
        "status": status,
        "sources": sources or [],
        "accepted_facts": accepted_facts,
        "flagged_facts": flagged_facts,
        "reason": reason,
    }
