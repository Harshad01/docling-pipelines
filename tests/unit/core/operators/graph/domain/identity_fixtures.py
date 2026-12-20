# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Shared source documents and grants for building identity cases with the real writer."""

from itertools import permutations

from docpipe.core.operators.graph.domain.models import (
    DISPOSITION_ACCEPTED,
    Evidence,
    SourceChunk,
    SourceDocument,
    SourceEntity,
    SourceFact,
)
from docpipe.core.operators.graph.domain.projection import ACL_PROTECTED, ACL_UNPROTECTED, SetGrant
from tests.unit.core.operators.graph.domain.boundary_fixtures import MEMBER_A, MEMBER_B, MEMBER_C

CALLER = "reader"
DOCUMENT_IDS = (MEMBER_A[0], MEMBER_B[0], MEMBER_C[0])
IDENTITY_ORDERS = tuple(permutations(DOCUMENT_IDS))
IDENTITY_KEYWORDS = ("steel", "glass", "freight")
NON_CLIQUE_THRESHOLD = 0.7
# Just under the A-C keyword score, so the low threshold links A with C and the high one does not.
CLIQUE_THRESHOLD = 0.49
FAILED_SCORING_CHUNK = (MEMBER_B[0], 23)


def identity_documents() -> tuple[SourceDocument, ...]:
    """A and C match different chunks of B. Only the lower threshold also matches A with C."""
    return (
        _document(
            document_id=MEMBER_A[0], contexts=((11, "Acme ships steel freight to Vendor A."),), vendor="Vendor A"
        ),
        _document(
            document_id=MEMBER_B[0],
            contexts=((23, "Acme sells steel freight."), (59, "Acme buys glass freight.")),
        ),
        _document(
            document_id=MEMBER_C[0], contexts=((47, "Acme buys glass freight from Vendor C."),), vendor="Vendor C"
        ),
    )


def identity_grants(*, documents: tuple[SourceDocument, ...], bridge_acl: str = ACL_PROTECTED) -> tuple[SetGrant, ...]:
    return tuple(
        SetGrant(
            set_id=f"set-{document.document_id}",
            acl_state=bridge_acl if document.document_id == MEMBER_B[0] else ACL_UNPROTECTED,
            documents={document.document_id: document.source_revision},
        )
        for document in documents
    )


def _document(*, document_id: str, contexts: tuple[tuple[int, str], ...], vendor: str | None = None) -> SourceDocument:
    evidence = tuple(
        Evidence(
            document_id=document_id,
            chunk_sequence_number=sequence,
            quote=text,
            quote_start=0,
            quote_end=len(text),
            source_refs=(),
        )
        for sequence, text in contexts
    )
    entities: tuple[SourceEntity, ...] = (
        SourceEntity(entity_id="e", name="Acme", entity_type="ORG", evidence=evidence, party_roles=()),
    )
    facts: tuple[SourceFact, ...] = ()
    if vendor is not None:
        entities += (
            SourceEntity(entity_id="vendor", name=vendor, entity_type="ORG", evidence=evidence, party_roles=()),
        )
        facts = (_vendor_fact(evidence=evidence[0]),)

    return SourceDocument(
        document_id=document_id,
        name=f"{document_id}.pdf",
        allowed_users=(CALLER,),
        source_revision=f"content:{document_id}",
        chunks=(
            SourceChunk(sequence=3, text="Shipping record", start_index=0, headings=()),
            *(
                SourceChunk(sequence=sequence, text=text, start_index=sequence * 10, headings=())
                for sequence, text in contexts
            ),
        ),
        semantic=True,
        entities=entities,
        facts=facts,
    )


def _vendor_fact(*, evidence: Evidence) -> SourceFact:
    return SourceFact(
        fact_id="vendor-shipment",
        statement=evidence.quote,
        predicate="shipment",
        roles=(("carrier", "e"), ("vendor", "vendor")),
        attributes_json='{"literals":{},"time":null,"diagnostics":{}}',
        anchor_kind="entity",
        anchor_id="e",
        sources=("structure",),
        evidence=(evidence,),
        disposition=DISPOSITION_ACCEPTED,
        flag_reasons=(),
    )
