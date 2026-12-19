# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Builds the neutral rows of one document from its validated source and its entity assignments."""

import json
from collections import defaultdict
from typing import Any

from docpipe.core.operators.graph.domain.identity import Assignment, normalize_name
from docpipe.core.operators.graph.domain.models import (
    ALIAS_CONFLICT,
    ALIAS_DIAGNOSTIC,
    ALIAS_LINKED,
    DocumentRows,
    Evidence,
    SourceAlias,
    SourceDocument,
    SourceFact,
)


def to_json(value: Any) -> str:
    """Serialize a value as compact JSON text."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def build_rows(
    *,
    document: SourceDocument,
    assignments: dict[str, Assignment],
    support: list[dict[str, Any]],
) -> DocumentRows:
    """Return every row of the document.

    Args:
        document: The validated document.
        assignments: Entity assignment per producer-local entity id.
        support: Qualifying identity pairs between this document's entities and those of other documents.
    """
    rows = DocumentRows(
        document={
            "document_id": document.document_id,
            "name": document.name,
            "allowed_users": None if document.allowed_users is None else to_json(list(document.allowed_users)),
            "source_revision": document.source_revision,
        },
        support=support,
    )
    _add_lexical_rows(rows=rows, document=document)
    entity_ids = {entity.entity_id for entity in document.entities}
    for entity in document.entities:
        assignment = assignments[entity.entity_id]
        rows.local_entities.append(
            {
                "document_id": document.document_id,
                "local_id": entity.entity_id,
                "name": entity.name,
                "name_key": normalize_name(entity.name),
                "entity_type": entity.entity_type,
                "party_roles_json": to_json(list(entity.party_roles)),
                "canonical_id": assignment.entity_id,
                "decision": assignment.decision,
                "candidates_json": to_json([list(candidate) for candidate in assignment.candidates]),
            }
        )
        rows.mentions.extend(_evidence_row(evidence=item, local_id=entity.entity_id) for item in entity.evidence)
    for fact in document.facts:
        _add_fact_rows(rows=rows, fact=fact, entity_ids=entity_ids)
    for index, (alias, status) in enumerate(
        zip(document.aliases, alias_statuses(aliases=document.aliases), strict=True)
    ):
        rows.aliases.append(
            {
                "alias_index": index,
                "local_id": alias.entity_id if status == ALIAS_LINKED else None,
                "short_name": alias.short_name,
                "full_name": alias.full_name,
                **_evidence_row(evidence=alias.evidence),
                "disposition": alias.disposition,
                "flag_reasons_json": to_json(list(alias.flag_reasons)),
                "status": status,
            }
        )
    return rows


def alias_statuses(*, aliases: tuple[SourceAlias, ...]) -> list[str]:
    """Classify each alias: linked, in conflict with another definition of its short name, or diagnostic only."""
    definitions: dict[str, set[tuple[str, str | None]]] = defaultdict(set)
    for alias in aliases:
        if alias.accepted:
            definitions[normalize_name(alias.short_name)].add((normalize_name(alias.full_name), alias.entity_id))
    statuses = []
    for alias in aliases:
        if not alias.accepted:
            statuses.append(ALIAS_DIAGNOSTIC)
        elif len(definitions[normalize_name(alias.short_name)]) > 1:
            statuses.append(ALIAS_CONFLICT)
        else:
            statuses.append(ALIAS_LINKED)
    return statuses


def _add_lexical_rows(*, rows: DocumentRows, document: SourceDocument) -> None:
    """Add the document, section and chunk rows."""
    section_paths: dict[tuple[str, ...], None] = {}
    for chunk in document.chunks:
        for depth in range(1, len(chunk.headings) + 1):
            section_paths.setdefault(chunk.headings[:depth])
        rows.chunks.append(
            {
                "sequence": chunk.sequence,
                "text": chunk.text,
                "start_index": chunk.start_index,
                "section_path_json": to_json(list(chunk.headings)) if chunk.headings else None,
            }
        )
    rows.sections.extend(
        {
            "path_json": to_json(list(path)),
            "title": path[-1],
            "parent_path_json": to_json(list(path[:-1])) if len(path) > 1 else None,
        }
        for path in section_paths
    )


def _evidence_row(*, evidence: Evidence, local_id: str | None = None) -> dict[str, Any]:
    """Build the stored row of one evidence record."""
    row = {
        "chunk_sequence": evidence.chunk_sequence_number,
        "quote": evidence.quote,
        "quote_start": evidence.quote_start,
        "quote_end": evidence.quote_end,
        "source_refs_json": to_json(list(evidence.source_refs)),
    }
    return {"local_id": local_id, **row} if local_id is not None else row


def _add_fact_rows(*, rows: DocumentRows, fact: SourceFact, entity_ids: set[str]) -> None:
    """Add the fact, role and grounding rows."""
    resolvable = [(role, entity_id) for role, entity_id in fact.roles if entity_id in entity_ids]
    unresolved = [
        {"role": role, "entity_id": entity_id} for role, entity_id in fact.roles if entity_id not in entity_ids
    ]
    rows.facts.append(
        {
            "fact_id": fact.fact_id,
            "statement": fact.statement,
            "predicate": fact.predicate,
            "attributes_json": fact.attributes_json,
            "anchor_kind": fact.anchor_kind,
            "anchor_id": fact.anchor_id,
            "sources_json": to_json(list(fact.sources)),
            "disposition": fact.disposition,
            "flag_reasons_json": to_json(list(fact.flag_reasons)),
            "evidence_json": to_json([_evidence_row(evidence=item) for item in fact.evidence]),
            "unresolved_roles_json": to_json(unresolved),
        }
    )
    rows.roles.extend(
        {"fact_id": fact.fact_id, "position": position, "role": role, "local_id": entity_id}
        for position, (role, entity_id) in enumerate(resolvable)
    )
    if fact.accepted:
        rows.groundings.extend({"fact_id": fact.fact_id, **_evidence_row(evidence=item)} for item in fact.evidence)
