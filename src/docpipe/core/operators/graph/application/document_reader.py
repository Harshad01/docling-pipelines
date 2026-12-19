# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Turns one input row into a validated `SourceDocument`, or explains why the document cannot be published."""

import json
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pyarrow as pa

from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.graph.domain.arrow_schema import (
    ALIASES_COLUMN,
    CARD_COLUMN,
    CHUNK_STATUS_COLUMN,
    ENTITIES_COLUMN,
    FACTS_COLUMN,
    KG_COLUMN_TYPES,
    SEMANTIC_COLUMNS,
)
from docpipe.core.operators.graph.domain.identity import normalize_name
from docpipe.core.operators.graph.domain.models import (
    CONTENT_REVISION_PREFIX,
    DISPOSITION_ACCEPTED,
    DISPOSITION_FLAGGED,
    Evidence,
    SourceAlias,
    SourceChunk,
    SourceDocument,
    SourceEntity,
    SourceFact,
)
from docpipe.utils.core.memmap_file_utils import yield_chunks_from_file

STATUS_EXTRACTED = "extracted"
STATUS_EMPTY = "empty"
ENVELOPE_KEYS = frozenset({"literals", "time", "diagnostics"})
_DISPOSITIONS = (DISPOSITION_ACCEPTED, DISPOSITION_FLAGGED)
_NULLABLE_FIELDS = frozenset({"entity_type", "quote_start", "quote_end", "reason", "kind", "title", "summary"})


class InvalidDocumentError(ValueError):
    """The document breaks the input contract; its previous graph revision stays untouched."""


def read_document(*, row: dict[str, Any], semantic: bool) -> SourceDocument:
    """Validate one row.

    Args:
        row: The row as a dict, with `id` and `chunked_content` and, when `semantic`, the four KG columns.
        semantic: Whether the table carries the KG columns.

    Raises:
        InvalidDocumentError: When the identity, chunks or semantic content break the contract.
    """
    document_id = row.get(OperatorConstants.Columns.ID)
    if not isinstance(document_id, str) or not document_id.strip():
        msg = "Document id is empty"
        raise InvalidDocumentError(msg)

    chunks = _read_chunks(chunked_content=row.get(OperatorConstants.Columns.CHUNKED_CONTENT))
    content_hash = row.get(OperatorConstants.Columns.DOC_ID_HASH_DEFAULT)
    document = SourceDocument(
        document_id=document_id,
        name=str(row.get(OperatorConstants.Columns.NAME) or document_id),
        allowed_users=_allowed_users(row.get(OperatorConstants.Columns.ALLOWED_USERS)),
        source_revision=f"{CONTENT_REVISION_PREFIX}{content_hash}"
        if isinstance(content_hash, str) and content_hash.strip()
        else None,
        chunks=chunks,
    )
    if row.get(CARD_COLUMN) is not None:
        _require_values(value=row[CARD_COLUMN], field_type=KG_COLUMN_TYPES[CARD_COLUMN], path=CARD_COLUMN)
    if not semantic:
        return document

    missing = [name for name in SEMANTIC_COLUMNS if row.get(name) is None]
    if missing:
        msg = f"Semantic columns have no value: {', '.join(missing)}"
        raise InvalidDocumentError(msg)
    lists: dict[str, list[dict[str, Any]]] = {name: row[name] for name in SEMANTIC_COLUMNS}
    for name, values in lists.items():
        _require_values(value=values, field_type=KG_COLUMN_TYPES[name], path=name)

    sequences = {chunk.sequence for chunk in chunks}
    _check_chunk_status(statuses=lists[CHUNK_STATUS_COLUMN], sequences=sequences)
    entities = tuple(
        _read_entity(raw=raw, document_id=document_id, sequences=sequences) for raw in lists[ENTITIES_COLUMN]
    )
    entity_ids = {entity.entity_id for entity in entities}
    if len(entity_ids) != len(entities):
        msg = "Entity ids are not unique"
        raise InvalidDocumentError(msg)
    facts = tuple(
        _read_fact(raw=raw, document_id=document_id, sequences=sequences, entity_ids=entity_ids)
        for raw in lists[FACTS_COLUMN]
    )
    _check_facts(facts=facts)
    aliases = tuple(
        _read_alias(raw=raw, document_id=document_id, sequences=sequences, entity_ids=entity_ids)
        for raw in lists[ALIASES_COLUMN]
    )
    return replace(document, semantic=True, entities=entities, facts=facts, aliases=aliases)


def _allowed_users(value: Any) -> tuple[str, ...] | None:
    """Normalize the allowed users of a row."""
    return None if value is None else tuple(str(user) for user in value)


def _require_values(*, value: Any, field_type: pa.DataType, path: str) -> None:
    if value is None:
        msg = f"Semantic field {path} has no value"
        raise InvalidDocumentError(msg)
    if pa.types.is_list(field_type):
        for item in value:
            _require_values(value=item, field_type=field_type.value_type, path=f"{path}[]")
    elif pa.types.is_struct(field_type):
        for field in field_type:
            child = value[field.name]
            nullable = (
                field.name in _NULLABLE_FIELDS
                or (field.name == "entity_id" and path == "kg_aliases[]")
                or (
                    field.name == "chunk_sequence_number"
                    and path == "kg_chunk_status[]"
                    and value["status"] == "failed"
                )
            )
            if child is not None or not nullable:
                _require_values(value=child, field_type=field.type, path=f"{path}.{field.name}")


def _read_chunks(*, chunked_content: Any) -> tuple[SourceChunk, ...]:
    """Read the chunks of a row, inline or from a chunk file."""
    if chunked_content is None:
        msg = "Document has no chunks"
        raise InvalidDocumentError(msg)
    raw_chunks = _file_chunks(chunked_content) if isinstance(chunked_content, dict) else chunked_content
    chunks = tuple(_read_chunk(raw=raw) for raw in raw_chunks)
    sequences = [chunk.sequence for chunk in chunks]
    if len(set(sequences)) != len(sequences):
        msg = "Duplicate chunk sequence number"
        raise InvalidDocumentError(msg)
    return tuple(sorted(chunks, key=lambda chunk: chunk.sequence))


def _file_chunks(reference: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Yield the chunks of a chunk-file reference."""
    path = reference.get(DocpipeConstants.CHUNKS_MEMMAP_FILE)
    if not path:
        msg = "Chunk reference has no file path"
        raise InvalidDocumentError(msg)
    try:
        for serialized in yield_chunks_from_file(path):
            yield json.loads(serialized) if isinstance(serialized, str) else serialized
    except (OSError, ValueError) as error:
        msg = "Chunk file cannot be read"
        raise InvalidDocumentError(msg) from error


def _read_chunk(*, raw: Any) -> SourceChunk:
    """Validate and read one chunk."""
    if not isinstance(raw, dict) or not isinstance(raw.get(OperatorConstants.Columns.CHUNK), str):
        msg = "Chunk has no text"
        raise InvalidDocumentError(msg)
    sequence = raw.get(OperatorConstants.Columns.CHUNK_SEQUENCE_NUMBER)
    if isinstance(sequence, bool) or not isinstance(sequence, int):
        msg = "Chunk has no integer sequence number"
        raise InvalidDocumentError(msg)
    structure = raw.get("structure")
    return SourceChunk(
        sequence=sequence,
        text=raw[OperatorConstants.Columns.CHUNK],
        start_index=raw.get("start_index"),
        headings=tuple((structure or {}).get("headings") or ()),
        structure=structure,
    )


def _check_chunk_status(*, statuses: list[dict[str, Any]], sequences: set[int]) -> None:
    """Require a successful status for every chunk exactly once."""
    successful: list[int] = []
    for outcome in statuses:
        if outcome["status"] not in (STATUS_EXTRACTED, STATUS_EMPTY):
            msg = "Extraction failed for at least one chunk"
            raise InvalidDocumentError(msg)
        successful.append(outcome["chunk_sequence_number"])
    if set(successful) != sequences or len(successful) != len(sequences):
        msg = "Extraction status does not cover every chunk exactly once"
        raise InvalidDocumentError(msg)


def _read_evidence(*, raw: dict[str, Any], document_id: str, sequences: set[int] | None) -> Evidence:
    """Validate one evidence record against the document and its chunks."""
    if raw["document_id"] != document_id:
        msg = "Evidence names another document"
        raise InvalidDocumentError(msg)
    if sequences is not None and raw["chunk_sequence_number"] not in sequences:
        msg = "Evidence names a chunk that does not exist"
        raise InvalidDocumentError(msg)
    return Evidence(
        document_id=document_id,
        chunk_sequence_number=raw["chunk_sequence_number"],
        quote=raw["quote"],
        quote_start=raw["quote_start"],
        quote_end=raw["quote_end"],
        source_refs=tuple(raw["source_refs"]),
    )


def _read_entity(*, raw: dict[str, Any], document_id: str, sequences: set[int]) -> SourceEntity:
    """Validate and read one producer entity."""
    return SourceEntity(
        entity_id=raw["entity_id"],
        name=raw["name"],
        entity_type=raw["entity_type"],
        evidence=tuple(
            _read_evidence(raw=item, document_id=document_id, sequences=sequences) for item in raw["evidence"]
        ),
        party_roles=tuple(raw["party_roles"]),
    )


def _read_fact(*, raw: dict[str, Any], document_id: str, sequences: set[int], entity_ids: set[str]) -> SourceFact:
    """Validate and read one producer fact."""
    if raw["document_id"] != document_id:
        msg = "Fact names another document"
        raise InvalidDocumentError(msg)
    disposition = _check_disposition(raw["disposition"])
    _check_envelope(raw["attributes_json"])
    fact = SourceFact(
        fact_id=raw["fact_id"],
        statement=raw["statement"],
        predicate=raw["predicate"],
        roles=tuple((role["role"], role["entity_id"]) for role in raw["roles"]),
        attributes_json=raw["attributes_json"],
        anchor_kind=raw["anchor_kind"],
        anchor_id=raw["anchor_id"],
        sources=tuple(raw["sources"]),
        evidence=tuple(
            _read_evidence(
                raw=item, document_id=document_id, sequences=sequences if disposition == DISPOSITION_ACCEPTED else None
            )
            for item in raw["evidence"]
        ),
        disposition=disposition,
        flag_reasons=tuple(raw["flag_reasons"]),
    )
    if fact.accepted:
        _check_accepted_fact(fact=fact, entity_ids=entity_ids, document_id=document_id)
    return fact


def _check_accepted_fact(*, fact: SourceFact, entity_ids: set[str], document_id: str) -> None:
    """Require located evidence and existing entities for an accepted fact."""
    if not fact.evidence or not all(item.located for item in fact.evidence):
        msg = "Accepted fact has no located evidence"
        raise InvalidDocumentError(msg)
    if any(entity_id not in entity_ids for _, entity_id in fact.roles):
        msg = "Fact role names an entity that does not exist"
        raise InvalidDocumentError(msg)
    anchors = {"entity": entity_ids, "document": {document_id}}
    if fact.anchor_id not in anchors.get(fact.anchor_kind, ()):
        msg = "Fact anchor does not resolve to an entity or its document"
        raise InvalidDocumentError(msg)


def _check_facts(*, facts: tuple[SourceFact, ...]) -> None:
    """Reject duplicate fact ids and duplicate accepted statements."""
    if len({fact.fact_id for fact in facts}) != len(facts):
        msg = "Fact ids are not unique"
        raise InvalidDocumentError(msg)
    statements = [normalize_name(fact.statement) for fact in facts if fact.accepted]
    if len(set(statements)) != len(statements):
        msg = "Two accepted facts have the same statement"
        raise InvalidDocumentError(msg)


def _read_alias(*, raw: dict[str, Any], document_id: str, sequences: set[int], entity_ids: set[str]) -> SourceAlias:
    """Validate and read one alias."""
    if raw["document_id"] != document_id:
        msg = "Alias names another document"
        raise InvalidDocumentError(msg)
    disposition = _check_disposition(raw["disposition"])
    alias = SourceAlias(
        entity_id=raw["entity_id"],
        short_name=raw["short_name"],
        full_name=raw["full_name"],
        evidence=_read_evidence(
            raw=raw["evidence"],
            document_id=document_id,
            sequences=sequences if disposition == DISPOSITION_ACCEPTED else None,
        ),
        disposition=disposition,
        flag_reasons=tuple(raw["flag_reasons"]),
    )
    if alias.accepted:
        if alias.entity_id not in entity_ids:
            msg = "Alias names an entity that does not exist"
            raise InvalidDocumentError(msg)
        if alias.short_name not in alias.evidence.quote or alias.full_name not in alias.evidence.quote:
            msg = "Alias quote does not contain both names"
            raise InvalidDocumentError(msg)
    return alias


def _check_disposition(value: str) -> str:
    """Require an accepted or flagged disposition."""
    if value not in _DISPOSITIONS:
        msg = "Disposition is neither accepted nor flagged"
        raise InvalidDocumentError(msg)
    return value


def _check_envelope(attributes_json: str) -> None:
    """Require the attribute envelope with exactly its agreed keys."""
    try:
        envelope = json.loads(attributes_json)
    except (TypeError, ValueError) as error:
        msg = "Fact attributes are not JSON"
        raise InvalidDocumentError(msg) from error
    if not isinstance(envelope, dict) or set(envelope) != ENVELOPE_KEYS:
        msg = "Fact attributes must have exactly the keys literals, time and diagnostics"
        raise InvalidDocumentError(msg)
