# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Builders for graph_store input tables, shared by the unit and integration tests."""

import json
import math
from collections.abc import Sequence
from hashlib import sha256
from typing import Any

import pyarrow as pa

from docpipe.core.operators.graph.domain.arrow_schema import KG_COLUMN_TYPES, SEMANTIC_COLUMNS
from docpipe.core.ports.llm_embedding_port import LLMEmbeddingPort

CHUNK_TYPE = pa.struct(
    [
        ("chunk", pa.string()),
        ("chunk_sequence_number", pa.int64()),
        ("start_index", pa.int64()),
        ("structure", pa.struct([("headings", pa.list_(pa.string()))])),
    ]
)

ENVELOPE = json.dumps({"literals": {}, "time": None, "diagnostics": {}})


def chunks(*texts: str, headings: list[list[str]] | None = None) -> list[dict[str, Any]]:
    return [
        {
            "chunk": text,
            "chunk_sequence_number": index,
            "start_index": index * 100,
            "structure": {"headings": (headings or [[]] * len(texts))[index]},
        }
        for index, text in enumerate(texts)
    ]


def evidence(doc: str, sequence: int, quote: str, *, located: bool = True) -> dict[str, Any]:
    return {
        "document_id": doc,
        "chunk_sequence_number": sequence,
        "quote": quote,
        "quote_start": 0 if located else None,
        "quote_end": len(quote) if located else None,
        "source_refs": [],
    }


def entity(
    doc: str, local_id: str, name: str, quote: str, *, sequence: int = 0, entity_type: str | None = "ORG"
) -> dict[str, Any]:
    return {
        "entity_id": local_id,
        "name": name,
        "entity_type": entity_type,
        "evidence": [evidence(doc, sequence, quote)],
        "party_roles": [],
    }


def fact(
    doc: str,
    fact_id: str,
    statement: str,
    *,
    roles: Sequence[tuple[str, str]] = (),
    evidence_items: list[dict[str, Any]] | None = None,
    disposition: str = "accepted",
    anchor_kind: str = "document",
    anchor_id: str | None = None,
    attributes: str = ENVELOPE,
) -> dict[str, Any]:
    return {
        "fact_id": fact_id,
        "document_id": doc,
        "statement": statement,
        "predicate": "states",
        "roles": [{"role": role, "entity_id": entity_id} for role, entity_id in roles],
        "attributes_json": attributes,
        "anchor_kind": anchor_kind,
        "anchor_id": anchor_id or doc,
        "sources": ["structure"],
        "evidence": evidence_items if evidence_items is not None else [evidence(doc, 0, statement)],
        "disposition": disposition,
        "flag_reasons": [] if disposition == "accepted" else ["flagged"],
    }


def alias(
    doc: str, local_id: str | None, short: str, full: str, quote: str, *, disposition: str = "accepted"
) -> dict[str, Any]:
    return {
        "document_id": doc,
        "entity_id": local_id,
        "short_name": short,
        "full_name": full,
        "evidence": evidence(doc, 0, quote),
        "disposition": disposition,
        "flag_reasons": [] if disposition == "accepted" else ["flagged"],
    }


def document_row(
    doc: str,
    texts: tuple[str, ...] = ("Acme Corp signs the lease.",),
    *,
    entities: list[dict[str, Any]] | None = None,
    facts: list[dict[str, Any]] | None = None,
    aliases: list[dict[str, Any]] | None = None,
    statuses: list[str] | None = None,
    headings: list[list[str]] | None = None,
    allowed_users: list[str] | None = None,
    modified_time: int | None = 1,
    semantic: bool = True,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": doc,
        "name": f"{doc}.pdf",
        "allowed_users": allowed_users,
        "modified_time": modified_time,
        "doc_id_hash": sha256(json.dumps(texts).encode()).hexdigest(),
        "chunked_content": chunks(*texts, headings=headings),
    }
    if semantic:
        outcomes = statuses or ["extracted"] * len(texts)
        row |= {
            "kg_entities": entities or [],
            "kg_facts": facts or [],
            "kg_aliases": aliases or [],
            "kg_chunk_status": [
                {
                    "chunk_sequence_number": index,
                    "status": status,
                    "sources": [],
                    "accepted_facts": 0,
                    "flagged_facts": 0,
                    "reason": None,
                }
                for index, status in enumerate(outcomes)
            ],
        }
    return row


def table_of(*rows: dict[str, Any]) -> pa.Table:
    """Build a typed table. Columns follow the first row, so semantic rows keep the producer's Arrow types."""
    columns: dict[str, pa.Array] = {
        "id": pa.array([row["id"] for row in rows], pa.string()),
        "name": pa.array([row["name"] for row in rows], pa.string()),
        "allowed_users": pa.array([row["allowed_users"] for row in rows], pa.list_(pa.string())),
        "modified_time": pa.array([row["modified_time"] for row in rows], pa.int64()),
        "doc_id_hash": pa.array([row.get("doc_id_hash") for row in rows], pa.string()),
        "chunked_content": pa.array([row["chunked_content"] for row in rows], pa.list_(CHUNK_TYPE)),
    }
    for name in SEMANTIC_COLUMNS:
        if name in rows[0]:
            columns[name] = pa.array([row[name] for row in rows], KG_COLUMN_TYPES[name])
    return pa.table(columns)


class KeywordEmbedder(LLMEmbeddingPort):
    """Embeds a text as a unit vector over fixed keywords, so tests control every similarity."""

    def __init__(self, keywords: list[str], *, fail: bool = False) -> None:
        self.keywords = keywords
        self.fail = fail
        self.calls: list[list[str]] = []

    def generate_embeddings(self, *, text: str) -> list[float]:
        return self.generate_embeddings_batch(texts=[text])[0]

    def generate_embeddings_batch(self, *, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        if self.fail:
            msg = "provider down"
            raise RuntimeError(msg)
        return [self._vector(text) for text in texts]

    def get_embedding_dimension(self) -> int:
        return len(self.keywords)

    def _vector(self, text: str) -> list[float]:
        hits = [1.0 if keyword in text else 0.0 for keyword in self.keywords]
        norm = math.sqrt(sum(hits)) or 1.0
        return [value / norm for value in hits]
