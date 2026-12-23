# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Plain-dict forms of the graph items the model reads. Facts and paths reuse the evidence assembly builders."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from docpipe.core.operators.graph.domain.read_contract import (
    ChunkItem,
    EntityAlias,
    EntityItem,
    EntitySourceRef,
    GraphFact,
)
from docpipe.core.retrieval.application.evidence_assembly import graph_fact_to_public_dict


def entity_item_to_dict(*, item: EntityItem) -> dict[str, Any]:
    """An entity candidate with its visible aliases and source references."""
    return {
        "entity_id": item.entity_id,
        "name": item.name,
        "entity_type": item.entity_type,
        "matched_aliases": [_alias_to_dict(alias=alias) for alias in item.matched_aliases],
        "sources": [_source_to_dict(source=source) for source in item.sources],
    }


def chunk_item_to_dict(*, item: ChunkItem) -> dict[str, Any]:
    """A visited chunk with the facts and entity IDs it contributed."""
    return {
        "document_id": item.document_id,
        "chunk_sequence_number": item.chunk_sequence_number,
        "seed": item.seed,
        "facts": [graph_fact_to_public_dict(fact=fact) for fact in item.facts],
        "entity_ids": list(item.entity_ids),
    }


def found_fact_to_dict(*, fact: GraphFact) -> dict[str, Any]:
    """A fact of a library search: what it says and its quotes, without diagnostics and source chunks."""
    attributes = json.loads(fact.attributes_json)
    return {
        "graph_id": fact.graph_id,
        "fact_id": fact.fact_id,
        "statement": fact.statement,
        "predicate": fact.predicate,
        "roles": [{"role": role.role, "entity_id": role.entity_id} for role in fact.roles],
        "literals": attributes["literals"],
        "time": attributes["time"],
        "evidence": [
            {
                "document_id": entry.document_id,
                "document_name": entry.document_name,
                "chunk_sequence_number": entry.chunk_sequence_number,
                "quote": entry.quote,
            }
            for entry in fact.evidence
        ],
    }


def fit_whole_items(*, items: Sequence[dict[str, Any]], max_chars: int) -> tuple[list[dict[str, Any]], bool]:
    """Keep the longest prefix of whole items whose compact JSON array fits in ``max_chars``.

    Returns the kept items and whether any were dropped.
    """
    kept: list[dict[str, Any]] = []
    used = 2  # the array brackets
    for item in items:
        needed = len(json.dumps(item, separators=(",", ":"), ensure_ascii=False)) + (1 if kept else 0)
        if used + needed > max_chars:
            return kept, True
        used += needed
        kept.append(item)
    return kept, False


def _alias_to_dict(*, alias: EntityAlias) -> dict[str, Any]:
    """One visible alias with its source position."""
    return {
        "short_name": alias.short_name,
        "full_name": alias.full_name,
        "document_id": alias.document_id,
        "chunk_sequence_number": alias.chunk_sequence_number,
        "quote": alias.quote,
        "quote_start": alias.quote_start,
        "quote_end": alias.quote_end,
        "source_refs": list(alias.source_refs),
    }


def _source_to_dict(*, source: EntitySourceRef) -> dict[str, Any]:
    """One source reference of an entity."""
    return {
        "document_id": source.document_id,
        "chunk_sequence_number": source.chunk_sequence_number,
        "quote": source.quote,
        "quote_start": source.quote_start,
        "quote_end": source.quote_end,
        "source_refs": list(source.source_refs),
    }
