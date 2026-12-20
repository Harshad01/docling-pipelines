# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Arrow types of the knowledge-graph columns shared by the producer and the graph sink.

The field order is part of the contract: a producer table and these types must match without conversion.
"""

import pyarrow as pa

ENTITIES_COLUMN = "kg_entities"
FACTS_COLUMN = "kg_facts"
ALIASES_COLUMN = "kg_aliases"
CHUNK_STATUS_COLUMN = "kg_chunk_status"
CARD_COLUMN = "kg_document_card"

# The four columns that make a document semantic. Present together or not at all.
SEMANTIC_COLUMNS = (ENTITIES_COLUMN, FACTS_COLUMN, ALIASES_COLUMN, CHUNK_STATUS_COLUMN)

EVIDENCE_TYPE = pa.struct(
    [
        ("document_id", pa.string()),
        ("chunk_sequence_number", pa.int64()),
        ("quote", pa.string()),
        ("quote_start", pa.int64()),
        ("quote_end", pa.int64()),
        ("source_refs", pa.list_(pa.string())),
    ]
)

ENTITY_TYPE = pa.struct(
    [
        ("entity_id", pa.string()),
        ("name", pa.string()),
        ("entity_type", pa.string()),
        ("evidence", pa.list_(EVIDENCE_TYPE)),
        ("party_roles", pa.list_(pa.string())),
    ]
)

ROLE_TYPE = pa.struct([("role", pa.string()), ("entity_id", pa.string())])

FACT_TYPE = pa.struct(
    [
        ("fact_id", pa.string()),
        ("document_id", pa.string()),
        ("statement", pa.string()),
        ("predicate", pa.string()),
        ("roles", pa.list_(ROLE_TYPE)),
        ("attributes_json", pa.string()),
        ("anchor_kind", pa.string()),
        ("anchor_id", pa.string()),
        ("sources", pa.list_(pa.string())),
        ("evidence", pa.list_(EVIDENCE_TYPE)),
        ("disposition", pa.string()),
        ("flag_reasons", pa.list_(pa.string())),
    ]
)

ALIAS_TYPE = pa.struct(
    [
        ("document_id", pa.string()),
        ("entity_id", pa.string()),
        ("short_name", pa.string()),
        ("full_name", pa.string()),
        ("evidence", EVIDENCE_TYPE),
        ("disposition", pa.string()),
        ("flag_reasons", pa.list_(pa.string())),
    ]
)

CHUNK_OUTCOME_TYPE = pa.struct(
    [
        ("chunk_sequence_number", pa.int64()),
        ("status", pa.string()),
        ("sources", pa.list_(pa.string())),
        ("accepted_facts", pa.int64()),
        ("flagged_facts", pa.int64()),
        ("reason", pa.string()),
    ]
)

CARD_TYPE = pa.struct(
    [
        ("kind", pa.string()),
        ("title", pa.string()),
        ("summary", pa.string()),
        ("party_entity_ids", pa.list_(pa.string())),
        ("date_fact_ids", pa.list_(pa.string())),
        ("generated_text", pa.bool_()),
    ]
)

KG_COLUMN_TYPES: dict[str, pa.DataType] = {
    ENTITIES_COLUMN: pa.list_(ENTITY_TYPE),
    FACTS_COLUMN: pa.list_(FACT_TYPE),
    ALIASES_COLUMN: pa.list_(ALIAS_TYPE),
    CHUNK_STATUS_COLUMN: pa.list_(CHUNK_OUTCOME_TYPE),
    CARD_COLUMN: CARD_TYPE,
}
