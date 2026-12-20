# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Backend-neutral worlds for the graph read adapters.

A world is a set of source documents, the document sets that hold them and the attachment text those
sets serve. Each backend test publishes the documents through the real writer and reads them back through
its own adapter, so both backends can be compared on the same cases.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from docpipe.core.operators.graph.domain.models import (
    DISPOSITION_ACCEPTED,
    DISPOSITION_FLAGGED,
    Evidence,
    SourceAlias,
    SourceChunk,
    SourceDocument,
    SourceEntity,
    SourceFact,
)
from docpipe.core.operators.graph.domain.ports.graph_read import ChunkBindingVerifier
from docpipe.core.operators.graph.domain.projection import ACL_PROTECTED, ACL_UNKNOWN, ACL_UNPROTECTED, SetGrant
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ReadScope, SourceGrant
from tests.unit.core.operators.graph.domain.boundary_fixtures import DEFAULT_GRAPH_ID, DEFAULT_NAMESPACE

CALLER = "reader"
GRAPH_ID = DEFAULT_GRAPH_ID
NAMESPACE = DEFAULT_NAMESPACE
ENVELOPE = (
    '{"literals":{},"time":null,"diagnostics":{"rejected_roles":[],"value_checks":[],"conflicting_proposals":[]}}'
)


@dataclass(frozen=True, kw_only=True)
class EntitySpec:
    """A document-local entity mentioned in whole chunks."""

    local_id: str
    name: str
    chunks: tuple[int, ...]
    entity_type: str | None = "ORG"
    located: bool = True


@dataclass(frozen=True, kw_only=True)
class FactSpec:
    """A document-local fact grounded in whole chunks. A document anchor has no roles."""

    fact_id: str
    chunks: tuple[int, ...]
    roles: tuple[tuple[str, str], ...] = ()
    predicate: str = "supplies"
    anchor_local_id: str | None = None
    disposition: str = DISPOSITION_ACCEPTED
    attributes_json: str = ENVELOPE


@dataclass(frozen=True, kw_only=True)
class AliasSpec:
    """A linked alias of a local entity, quoted from one chunk."""

    local_id: str
    short_name: str
    full_name: str
    chunk: int


def make_document(
    *,
    document_id: str,
    texts: Mapping[int, str],
    entities: Sequence[EntitySpec] = (),
    facts: Sequence[FactSpec] = (),
    aliases: Sequence[AliasSpec] = (),
    allowed_users: tuple[str, ...] | None = (CALLER,),
    structures: Mapping[int, dict] | None = None,
) -> SourceDocument:
    """Build a semantic document whose quotes are whole chunks, so every span is exact."""

    def evidence(*, sequence: int, located: bool = True) -> Evidence:
        text = texts[sequence]
        return Evidence(
            document_id=document_id,
            chunk_sequence_number=sequence,
            quote=text,
            quote_start=0 if located else None,
            quote_end=len(text) if located else None,
            source_refs=(),
        )

    chunks = tuple(
        SourceChunk(
            sequence=sequence,
            text=text,
            start_index=sequence * 100,
            headings=(),
            structure=(structures or {}).get(sequence),
        )
        for sequence, text in sorted(texts.items())
    )
    return SourceDocument(
        document_id=document_id,
        name=f"{document_id}.pdf",
        allowed_users=allowed_users,
        source_revision=f"content:{document_id}",
        chunks=chunks,
        semantic=True,
        entities=tuple(
            SourceEntity(
                entity_id=spec.local_id,
                name=spec.name,
                entity_type=spec.entity_type,
                evidence=tuple(evidence(sequence=sequence, located=spec.located) for sequence in spec.chunks),
                party_roles=(),
            )
            for spec in entities
        ),
        facts=tuple(
            SourceFact(
                fact_id=spec.fact_id,
                statement=f"{spec.fact_id} statement",
                predicate=spec.predicate,
                roles=spec.roles,
                attributes_json=spec.attributes_json,
                anchor_kind="entity" if spec.anchor_local_id else "document",
                anchor_id=spec.anchor_local_id or document_id,
                sources=("open_llm",),
                evidence=tuple(evidence(sequence=sequence) for sequence in spec.chunks),
                disposition=spec.disposition,
                flag_reasons=() if spec.disposition == DISPOSITION_ACCEPTED else ("flagged",),
            )
            for spec in facts
        ),
        aliases=tuple(
            SourceAlias(
                entity_id=spec.local_id,
                short_name=spec.short_name,
                full_name=spec.full_name,
                evidence=Evidence(
                    document_id=document_id,
                    chunk_sequence_number=spec.chunk,
                    quote=f"{spec.short_name} {spec.full_name}",
                    quote_start=0,
                    quote_end=len(spec.short_name) + 1 + len(spec.full_name),
                    source_refs=(),
                ),
                disposition=DISPOSITION_ACCEPTED,
                flag_reasons=(),
            )
            for spec in aliases
        ),
    )


@dataclass(frozen=True, kw_only=True)
class SetSpec:
    """One document set: its ACL state and the documents it holds at their stored revision."""

    set_id: str
    acl_state: str
    documents: tuple[SourceDocument, ...]
    revision_overrides: Mapping[str, str | None] = field(default_factory=dict)

    def grant(self) -> SetGrant:
        """Build the trusted grant of this set."""
        return SetGrant(
            set_id=self.set_id,
            acl_state=self.acl_state,
            documents={
                document.document_id: self.revision_overrides.get(document.document_id, document.source_revision)
                for document in self.documents
            },
        )


@dataclass(frozen=True, kw_only=True)
class World:
    """Documents to publish and the document sets that grant them to the caller."""

    sets: tuple[SetSpec, ...]
    keywords: tuple[str, ...] = ()
    threshold: float = 0.7

    @property
    def documents(self) -> tuple[SourceDocument, ...]:
        """Every distinct stored document, first holder wins."""
        seen: dict[str, SourceDocument] = {}
        for spec in self.sets:
            for document in spec.documents:
                seen.setdefault(document.document_id, document)
        return tuple(seen.values())

    def scope(self, *, caller: str = CALLER) -> ReadScope:
        """Build the trusted per-call scope."""
        return ReadScope(
            library_id="library-1",
            caller=caller,
            namespace=NAMESPACE,
            grants=tuple(spec.grant() for spec in self.sets),
        )

    def verifier(self, *, attachment_overrides: Mapping[tuple[str, str, int], str] | None = None) -> FakeVerifier:
        """Build a verifier whose attachments hold each set's own chunk texts."""
        texts = {
            (spec.set_id, document.document_id, chunk.sequence): chunk.text
            for spec in self.sets
            for document in spec.documents
            for chunk in document.chunks
        }
        return FakeVerifier(texts={**texts, **(attachment_overrides or {})})


class FakeVerifier(ChunkBindingVerifier):
    """Attachment-backed chunk proof that records which set text it read."""

    def __init__(self, *, texts: Mapping[tuple[str, str, int], str]) -> None:
        self.texts = dict(texts)
        self.reads: list[tuple[str, str, int]] = []
        self.on_first_proof: list = []

    def prove_chunk(
        self,
        *,
        grant: SetGrant,
        document_id: str,
        source_revision: str,
        chunk_sequence_number: int,
        graph_text: str | None,
        deadline: CallDeadline,
    ) -> tuple[SourceGrant, str] | None:
        while self.on_first_proof:
            self.on_first_proof.pop()()
        if not graph_text or grant.documents.get(document_id) != source_revision:
            return None
        key = (grant.set_id, document_id, chunk_sequence_number)
        self.reads.append(key)
        text = self.texts.get(key)
        if text != graph_text:
            return None
        return SourceGrant(set_id=grant.set_id, document_id=document_id, source_revision=source_revision), text


def single_set_world(*documents: SourceDocument, acl_state: str = ACL_UNPROTECTED, **kwargs: object) -> World:
    """One open set holding all documents."""
    return World(sets=(SetSpec(set_id="set-open", acl_state=acl_state, documents=documents),), **kwargs)  # type: ignore[arg-type]


def attributes_with_literal(*, key: str, values: Sequence[str]) -> str:
    """Build an attribute envelope with one literal."""
    return json.dumps({"literals": {key: list(values)}, "time": None, "diagnostics": {}}, separators=(",", ":"))


__all__ = [
    "ACL_PROTECTED",
    "ACL_UNKNOWN",
    "ACL_UNPROTECTED",
    "CALLER",
    "DISPOSITION_FLAGGED",
    "GRAPH_ID",
    "NAMESPACE",
    "AliasSpec",
    "EntitySpec",
    "FactSpec",
    "FakeVerifier",
    "SetSpec",
    "World",
    "attributes_with_literal",
    "make_document",
    "single_set_world",
]
