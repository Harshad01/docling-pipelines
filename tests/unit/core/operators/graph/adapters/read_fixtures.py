# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Backend-neutral worlds for the graph read adapters.

A world is a set of source documents, the document sets that hold them and the attachment text those
sets serve. Each backend test publishes the documents through the real writer and reads them back through
its own adapter, so both backends can be compared on the same cases.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from docpipe.core.operators.graph.domain.identity import normalize_name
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
from docpipe.core.operators.graph.domain.read_contract import (
    CallDeadline,
    EntityId,
    ReadScope,
    SourceGrant,
    projected_entity_id,
)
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
    statement: str | None = None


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

    return SourceDocument(
        document_id=document_id,
        name=f"{document_id}.pdf",
        allowed_users=allowed_users,
        source_revision=f"content:{document_id}",
        chunks=tuple(
            SourceChunk(
                sequence=sequence,
                text=text,
                start_index=sequence * 100,
                headings=(),
                structure=(structures or {}).get(sequence),
            )
            for sequence, text in sorted(texts.items())
        ),
        semantic=True,
        entities=tuple(_source_entity(spec=spec, evidence=evidence) for spec in entities),
        facts=tuple(_source_fact(spec=spec, document_id=document_id, evidence=evidence) for spec in facts),
        aliases=tuple(_source_alias(spec=spec, document_id=document_id) for spec in aliases),
    )


def _source_entity(*, spec: EntitySpec, evidence: Callable[..., Evidence]) -> SourceEntity:
    return SourceEntity(
        entity_id=spec.local_id,
        name=spec.name,
        entity_type=spec.entity_type,
        evidence=tuple(evidence(sequence=sequence, located=spec.located) for sequence in spec.chunks),
        party_roles=(),
    )


def _source_fact(*, spec: FactSpec, document_id: str, evidence: Callable[..., Evidence]) -> SourceFact:
    return SourceFact(
        fact_id=spec.fact_id,
        statement=spec.statement or f"{spec.fact_id} statement",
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


def _source_alias(*, spec: AliasSpec, document_id: str) -> SourceAlias:
    quote = f"{spec.short_name} {spec.full_name}"
    return SourceAlias(
        entity_id=spec.local_id,
        short_name=spec.short_name,
        full_name=spec.full_name,
        evidence=Evidence(
            document_id=document_id,
            chunk_sequence_number=spec.chunk,
            quote=quote,
            quote_start=0,
            quote_end=len(quote),
            source_refs=(),
        ),
        disposition=DISPOSITION_ACCEPTED,
        flag_reasons=(),
    )


@dataclass(frozen=True, kw_only=True)
class SetSpec:
    """One document set: its ACL state and the documents it holds at their stored revision."""

    set_id: str
    acl_state: str
    documents: tuple[SourceDocument, ...]
    revision_overrides: Mapping[str, str | None] = field(default_factory=dict)

    def grant(self, *, caller: str = CALLER) -> SetGrant:
        """Build the caller-prefiltered grant: a protected set lists only the documents that name the caller."""
        return SetGrant(
            set_id=self.set_id,
            acl_state=self.acl_state,
            documents={
                document.document_id: self.revision_overrides.get(document.document_id, document.source_revision)
                for document in self.documents
                if self.acl_state != ACL_PROTECTED or caller in (document.allowed_users or ())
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
            grants=tuple(spec.grant(caller=caller) for spec in self.sets),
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


def entity_id_of(*, document_id: str, local_id: str, name: str) -> EntityId:
    """Projected ID of a lone visible mention, as every read must return it."""
    return projected_entity_id(namespace=NAMESPACE, name_key=normalize_name(name), members=((document_id, local_id),))


MIXED_VISIBLE: dict[str, frozenset[str]] = {
    "open+protected": frozenset({"doc-open", "doc-prot-ok"}),
    "open+unknown": frozenset({"doc-open"}),
    "protected+unknown": frozenset({"doc-prot-ok"}),
    "open+protected-empty": frozenset({"doc-open"}),
}
ALL_MIXED_DOCUMENTS = ("doc-open", "doc-prot-ok", "doc-prot-denied", "doc-prot-empty", "doc-unknown")


def mixed_document(*, document_id: str) -> SourceDocument:
    """One document with two entities, an n-ary fact between them and a document-anchored fact."""
    return make_document(
        document_id=document_id,
        texts={0: f"{document_id} supplies a partner.", 1: f"{document_id} notes a date."},
        entities=(
            EntitySpec(local_id="e", name=f"Entity {document_id}", chunks=(0,)),
            EntitySpec(local_id="p", name=f"Partner {document_id}", chunks=(0,)),
        ),
        facts=(
            FactSpec(
                fact_id=f"fact-supply-{document_id}",
                chunks=(0,),
                roles=(("supplier", "e"), ("buyer", "p")),
                anchor_local_id="e",
            ),
            FactSpec(fact_id=f"fact-date-{document_id}", chunks=(1,)),
        ),
        allowed_users={"doc-prot-denied": ("other",), "doc-prot-empty": ()}.get(document_id, (CALLER,)),
    )


def mixed_world(*, combination: str) -> World:
    """Build one of the four shared-namespace combinations of design decision 4."""
    documents = {document_id: mixed_document(document_id=document_id) for document_id in ALL_MIXED_DOCUMENTS}
    open_set = SetSpec(set_id="set-open", acl_state=ACL_UNPROTECTED, documents=(documents["doc-open"],))
    protected = SetSpec(
        set_id="set-prot",
        acl_state=ACL_PROTECTED,
        documents=(documents["doc-prot-ok"], documents["doc-prot-denied"]),
    )
    unknown = SetSpec(set_id="set-unknown", acl_state=ACL_UNKNOWN, documents=(documents["doc-unknown"],))
    empty = SetSpec(set_id="set-empty", acl_state=ACL_PROTECTED, documents=(documents["doc-prot-empty"],))
    chosen = {
        "open+protected": (open_set, protected),
        "open+unknown": (open_set, unknown),
        "protected+unknown": (protected, unknown),
        "open+protected-empty": (open_set, empty),
    }[combination]
    return World(sets=chosen)


CHAIN_TEXTS = {
    0: "Alpha steel supplies Beta.",
    1: "Beta steel supplies Gamma.",
    2: "Alpha, Beta and Gamma are named in steel.",
}
CHAIN_ENTITIES = (
    EntitySpec(local_id="alpha", name="Alpha", chunks=(2,)),
    EntitySpec(local_id="beta", name="Beta", chunks=(2,)),
    EntitySpec(local_id="gamma", name="Gamma", chunks=(2,)),
)
ALPHA_BETA = FactSpec(fact_id="f1", chunks=(0,), roles=(("supplier", "alpha"), ("buyer", "beta")))
BETA_GAMMA = FactSpec(fact_id="f2", chunks=(1,), roles=(("supplier", "beta"), ("buyer", "gamma")))
ALPHA = entity_id_of(document_id="doc-open", local_id="alpha", name="Alpha")
BETA = entity_id_of(document_id="doc-open", local_id="beta", name="Beta")
GAMMA = entity_id_of(document_id="doc-open", local_id="gamma", name="Gamma")


def chain_document(*facts: FactSpec, document_id: str = "doc-open", **kwargs: object) -> SourceDocument:
    """Alpha, Beta and Gamma in one document, joined by whichever facts the case needs."""
    return make_document(
        document_id=document_id,
        texts=CHAIN_TEXTS,
        entities=CHAIN_ENTITIES,
        facts=facts,
        **kwargs,  # type: ignore[arg-type]
    )


def attributes_with_literal(*, key: str, values: Sequence[str]) -> str:
    """Build an attribute envelope with one literal."""
    return json.dumps({"literals": {key: list(values)}, "time": None, "diagnostics": {}}, separators=(",", ":"))


__all__ = [
    "ACL_PROTECTED",
    "ACL_UNKNOWN",
    "ACL_UNPROTECTED",
    "ALL_MIXED_DOCUMENTS",
    "ALPHA",
    "ALPHA_BETA",
    "BETA",
    "BETA_GAMMA",
    "CALLER",
    "CHAIN_ENTITIES",
    "CHAIN_TEXTS",
    "DISPOSITION_FLAGGED",
    "GAMMA",
    "GRAPH_ID",
    "MIXED_VISIBLE",
    "NAMESPACE",
    "AliasSpec",
    "EntitySpec",
    "FactSpec",
    "FakeVerifier",
    "SetSpec",
    "World",
    "attributes_with_literal",
    "chain_document",
    "entity_id_of",
    "make_document",
    "mixed_document",
    "mixed_world",
    "single_set_world",
]
