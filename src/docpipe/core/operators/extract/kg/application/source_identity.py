# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Guard that every record of a document result points at its own row and at chunks it was given."""

from collections.abc import Iterator
from typing import Any

from docpipe.core.operators.extract.kg.domain.results import DocumentResult

REASON_SOURCE_IDENTITY = "source_identity_mismatch"


def find_identity_problem(*, document_id: str, sequences: set[int], result: DocumentResult) -> str | None:
    """Return why a result contradicts its row, or None when every id and chunk reference agrees."""
    for record in (*result.facts, *result.aliases):
        if record["document_id"] != document_id:
            return f"{REASON_SOURCE_IDENTITY}: a record names another document"
    for evidence in _evidence_of(result=result):
        if evidence["document_id"] != document_id:
            return f"{REASON_SOURCE_IDENTITY}: evidence names another document"
        if evidence["chunk_sequence_number"] not in sequences:
            return f"{REASON_SOURCE_IDENTITY}: evidence points at a chunk the row does not have"
    return None


def _evidence_of(*, result: DocumentResult) -> Iterator[dict[str, Any]]:
    """Yield every evidence record of the entities, facts and aliases."""
    for record in (*result.entities, *result.facts):
        yield from record["evidence"]
    for alias in result.aliases:
        yield alias["evidence"]
