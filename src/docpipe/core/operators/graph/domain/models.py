# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Typed records of one source document and of the neutral rows both graph backends store."""

from dataclasses import dataclass, field
from typing import Any

CONTENT_REVISION_PREFIX = "content:"

DISPOSITION_ACCEPTED = "accepted"
DISPOSITION_FLAGGED = "flagged"

DECISION_NEW = "NEW"
DECISION_MERGED = "MERGED"
DECISION_AMBIGUOUS = "AMBIGUOUS"

ALIAS_LINKED = "linked"
ALIAS_CONFLICT = "conflict"
ALIAS_DIAGNOSTIC = "diagnostic"


@dataclass(frozen=True)
class Evidence:
    """A quote of one chunk. Offsets are null when the producer could not locate the quote."""

    document_id: str
    chunk_sequence_number: int
    quote: str
    quote_start: int | None
    quote_end: int | None
    source_refs: tuple[str, ...]

    @property
    def located(self) -> bool:
        """True when the quote has an exact span, which makes it usable evidence."""
        return self.quote_start is not None and self.quote_end is not None


@dataclass(frozen=True)
class SourceChunk:
    """One chunk of a source document."""

    sequence: int
    text: str
    start_index: int | None
    headings: tuple[str, ...]
    structure: dict[str, Any] | None = None


@dataclass(frozen=True)
class SourceEntity:
    """One producer entity with its evidence."""

    entity_id: str
    name: str
    entity_type: str | None
    evidence: tuple[Evidence, ...]
    party_roles: tuple[str, ...]


@dataclass(frozen=True)
class SourceFact:
    """One producer fact with its roles and evidence."""

    fact_id: str
    statement: str
    predicate: str
    roles: tuple[tuple[str, str], ...]  # (role, producer-local entity id), in order
    attributes_json: str
    anchor_kind: str
    anchor_id: str
    sources: tuple[str, ...]
    evidence: tuple[Evidence, ...]
    disposition: str
    flag_reasons: tuple[str, ...]

    @property
    def accepted(self) -> bool:
        """Tell whether the producer accepted this record."""
        return self.disposition == DISPOSITION_ACCEPTED


@dataclass(frozen=True)
class SourceAlias:
    """One producer alias."""

    entity_id: str | None
    short_name: str
    full_name: str
    evidence: Evidence
    disposition: str
    flag_reasons: tuple[str, ...]

    @property
    def accepted(self) -> bool:
        """Tell whether the producer accepted this record."""
        return self.disposition == DISPOSITION_ACCEPTED


@dataclass(frozen=True)
class SourceDocument:
    """One validated input row. `entities`, `facts` and `aliases` are empty for a lexical-only document."""

    document_id: str
    name: str
    allowed_users: tuple[str, ...] | None
    source_revision: str | None
    chunks: tuple[SourceChunk, ...]
    semantic: bool = False
    entities: tuple[SourceEntity, ...] = ()
    facts: tuple[SourceFact, ...] = ()
    aliases: tuple[SourceAlias, ...] = ()


@dataclass
class DocumentRows:
    """The neutral rows of one document, as written to and read back from either backend.

    List-valued columns hold JSON text so both backends store identical values.
    """

    document: dict[str, Any]
    sections: list[dict[str, Any]] = field(default_factory=list)
    chunks: list[dict[str, Any]] = field(default_factory=list)
    local_entities: list[dict[str, Any]] = field(default_factory=list)
    mentions: list[dict[str, Any]] = field(default_factory=list)
    facts: list[dict[str, Any]] = field(default_factory=list)
    roles: list[dict[str, Any]] = field(default_factory=list)
    groundings: list[dict[str, Any]] = field(default_factory=list)
    aliases: list[dict[str, Any]] = field(default_factory=list)
    support: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class PublishCounts:
    """What one committed document added, so metadata advances only after commit."""

    replaced: bool = False
    chunks: int = 0
    sections: int = 0
    entities_created: int = 0
    entities_merged: int = 0
    facts: int = 0
    flagged_facts: int = 0
    alias_conflicts: int = 0
    resolution_ambiguities: int = 0


@dataclass
class StageTimers:
    """Seconds spent per stage, including work that later failed."""

    lexical_seconds: float = 0.0
    resolution_seconds: float = 0.0
    persistence_seconds: float = 0.0
