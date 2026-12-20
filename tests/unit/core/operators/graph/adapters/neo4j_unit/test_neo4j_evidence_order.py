# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit test for _ordered_groundings — confirms evidence follows the stored evidence_json order."""

import json

from docpipe.core.operators.graph.adapters.neo4j.read_facts import _ordered_groundings


def _grounding(sequence: int, source_refs: tuple[str, ...] = ()) -> dict:
    """Build a minimal grounding row matching the shape produced by the GROUNDINGS query."""
    quote = f"quote at chunk {sequence}"
    return {
        "sequence": sequence,
        "quote": quote,
        "quote_start": 0,
        "quote_end": len(quote),
        "source_refs_json": json.dumps(list(source_refs)),
        "revision": "content:doc-a",
    }


def _fact_row(groundings: list[dict]) -> dict:
    """Build a minimal fact row with evidence_json matching the given groundings."""
    evidence = [
        {
            "sequence": g["sequence"],
            "quote": g["quote"],
            "quote_start": g["quote_start"],
            "quote_end": g["quote_end"],
            "source_refs_json": g["source_refs_json"],
            "revision": g["revision"],
        }
        for g in groundings
    ]
    return {"evidence_json": json.dumps(evidence)}


def test_evidence_comes_back_in_the_stored_evidence_json_order() -> None:
    # Stored order: chunk 1 first, chunk 0 second — matches the file reader's B4a behavior.
    first = _grounding(1)
    second = _grounding(0)
    fact = _fact_row([first, second])
    rows = [second, first]  # neo4j returns them in a different order

    result = _ordered_groundings(fact=fact, rows=rows)

    assert [r["sequence"] if r else None for r in result] == [1, 0]


def test_evidence_with_missing_grounding_keeps_original_indices() -> None:
    present = _grounding(1)
    absent = _grounding(2)
    fact = _fact_row([present, absent])
    rows = [present]  # the second grounding is not in the database

    result = _ordered_groundings(fact=fact, rows=rows)

    assert len(result) == 2
    assert result[0] is not None and result[0]["sequence"] == 1
    assert result[1] is None


def test_duplicate_evidence_entries_consume_one_row_each() -> None:
    g = _grounding(0)
    # Two distinct evidence entries with the same key — each should get one row.
    fact = _fact_row([g, g])
    rows = [g, g]

    result = _ordered_groundings(fact=fact, rows=rows)

    assert len(result) == 2
    assert all(r is not None for r in result)
