# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Records passed between the extraction steps. They hold proposals, not accepted evidence."""

from dataclasses import dataclass, field

from docpipe.core.operators.graph.domain.models import Evidence, SourceChunk

SOURCE_STRUCTURE = "structure"
SOURCE_OPEN = "open_llm"
SOURCE_SCHEMA = "schema_llm"
# Names found by matching the upstream entity hints in chunk text. Never listed as a fact source.
SOURCE_HINT = "hint"

STATUS_EXTRACTED = "extracted"
STATUS_EMPTY = "empty"
STATUS_FAILED = "failed"

ANCHOR_ENTITY = "entity"
ANCHOR_DOCUMENT = "document"


@dataclass(frozen=True)
class ClassField:
    """One field of a document class schema."""

    name: str
    description: str
    options: tuple[str, ...] = ()


@dataclass(frozen=True)
class DocumentInput:
    """One validated input row."""

    document_id: str
    name: str
    chunks: tuple[SourceChunk, ...]
    content_json: str | None = None
    document_type: str | None = None
    entity_hints: tuple[str, ...] = ()


@dataclass(frozen=True)
class Mention:
    """A name a source proposes as an entity, with the quote that shows it.

    `ref` is local to the response or source that produced it, so two sources never share a reference.
    """

    ref: str
    name: str
    entity_type: str | None
    evidence: Evidence
    source: str


@dataclass(frozen=True)
class AliasClaim:
    """A short name the text defines for a named thing."""

    ref: str
    short_name: str
    full_name: str
    evidence: Evidence
    source: str


@dataclass(frozen=True)
class PartyClaim:
    """A role the text states for a named thing."""

    ref: str
    role: str
    evidence: Evidence


@dataclass(frozen=True)
class FactClaim:
    """A statement a source proposes, with its quote and the entities and values it names.

    `roles` pairs a role with a mention reference. `literals` keeps repeated keys in input order.
    """

    statement: str
    predicate: str
    roles: tuple[tuple[str, str], ...]
    literals: tuple[tuple[str, str], ...]
    time: str | None
    evidence: Evidence
    source: str
    chunk_sequence_number: int
    flags: tuple[str, ...] = ()


@dataclass
class SourceProposals:
    """Everything the sources proposed for a document."""

    mentions: list[Mention] = field(default_factory=list)
    aliases: list[AliasClaim] = field(default_factory=list)
    parties: list[PartyClaim] = field(default_factory=list)
    facts: list[FactClaim] = field(default_factory=list)

    def extend(self, other: "SourceProposals") -> None:
        """Add the proposals of another source."""
        self.mentions.extend(other.mentions)
        self.aliases.extend(other.aliases)
        self.parties.extend(other.parties)
        self.facts.extend(other.facts)


@dataclass
class ChunkTrack:
    """What happened to one chunk across all sources, for its single combined outcome."""

    sequence: int
    sources: set[str] = field(default_factory=set)
    proposals: int = 0
    failure: str | None = None
    empty_reason: str | None = None
    warnings: list[str] = field(default_factory=list)
