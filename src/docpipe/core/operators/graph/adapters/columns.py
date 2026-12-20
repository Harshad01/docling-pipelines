# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Column names of the neutral rows, with the DuckDB type the file backend gives them, and their read order."""

from docpipe.core.operators.graph.domain.models import DocumentRows

# DocumentRows field -> {column: DuckDB type}. Both backends store exactly these columns; every stored row
# also carries the namespace, and child rows carry their document id.
CHILD_COLUMNS: dict[str, dict[str, str]] = {
    "sections": {"path_json": "VARCHAR", "title": "VARCHAR", "parent_path_json": "VARCHAR"},
    "chunks": {
        "sequence": "BIGINT",
        "text": "VARCHAR",
        "start_index": "BIGINT",
        "section_path_json": "VARCHAR",
        "structure_json": "VARCHAR",
    },
    "local_entities": {
        "local_id": "VARCHAR",
        "name": "VARCHAR",
        "name_key": "VARCHAR",
        "entity_type": "VARCHAR",
        "party_roles_json": "VARCHAR",
        "canonical_id": "VARCHAR",
        "decision": "VARCHAR",
        "candidates_json": "VARCHAR",
    },
    "mentions": {
        "local_id": "VARCHAR",
        "chunk_sequence": "BIGINT",
        "quote": "VARCHAR",
        "quote_start": "BIGINT",
        "quote_end": "BIGINT",
        "source_refs_json": "VARCHAR",
    },
    "facts": {
        "fact_id": "VARCHAR",
        "statement": "VARCHAR",
        "predicate": "VARCHAR",
        "attributes_json": "VARCHAR",
        "anchor_kind": "VARCHAR",
        "anchor_id": "VARCHAR",
        "sources_json": "VARCHAR",
        "disposition": "VARCHAR",
        "flag_reasons_json": "VARCHAR",
        "evidence_json": "VARCHAR",
        "unresolved_roles_json": "VARCHAR",
    },
    "roles": {"fact_id": "VARCHAR", "position": "BIGINT", "role": "VARCHAR", "local_id": "VARCHAR"},
    "groundings": {
        "fact_id": "VARCHAR",
        "chunk_sequence": "BIGINT",
        "quote": "VARCHAR",
        "quote_start": "BIGINT",
        "quote_end": "BIGINT",
        "source_refs_json": "VARCHAR",
    },
    "aliases": {
        "alias_index": "BIGINT",
        "local_id": "VARCHAR",
        "short_name": "VARCHAR",
        "full_name": "VARCHAR",
        "chunk_sequence": "BIGINT",
        "quote": "VARCHAR",
        "quote_start": "BIGINT",
        "quote_end": "BIGINT",
        "source_refs_json": "VARCHAR",
        "disposition": "VARCHAR",
        "flag_reasons_json": "VARCHAR",
        "status": "VARCHAR",
    },
}
DOCUMENT_COLUMNS = {
    "document_id": "VARCHAR",
    "name": "VARCHAR",
    "allowed_users": "VARCHAR",
    "source_revision": "VARCHAR",
    "completed_at": "VARCHAR",
}
SUPPORT_COLUMNS = {
    "name_key": "VARCHAR",
    "document_a": "VARCHAR",
    "local_a": "VARCHAR",
    "revision_a": "VARCHAR",
    "chunk_a": "BIGINT",
    "document_b": "VARCHAR",
    "local_b": "VARCHAR",
    "revision_b": "VARCHAR",
    "chunk_b": "BIGINT",
    "score": "DOUBLE",
}


def sort_rows(*, rows: DocumentRows) -> None:
    """Order rows as the file backend returns them, so both backends read back identically."""
    rows.sections.sort(key=lambda row: row["path_json"])
    rows.chunks.sort(key=lambda row: row["sequence"])
    rows.local_entities.sort(key=lambda row: row["local_id"])
    rows.mentions.sort(key=lambda row: (row["local_id"], row["chunk_sequence"], row["quote"]))
    rows.facts.sort(key=lambda row: row["fact_id"])
    rows.roles.sort(key=lambda row: (row["fact_id"], row["position"]))
    rows.groundings.sort(key=lambda row: (row["fact_id"], row["chunk_sequence"]))
    rows.aliases.sort(key=lambda row: row["alias_index"])
    rows.support.sort(key=lambda row: (row["document_a"], row["local_a"], row["document_b"], row["local_b"]))
