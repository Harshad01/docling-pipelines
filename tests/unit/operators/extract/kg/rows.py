# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Input rows for the extraction tests, built from the recorded docling-serve 1.38.2 results."""

from typing import Any

from docpipe.core.operators.docling_confidence import from_serve_response
from docpipe.core.operators.extract.kg.application.document_input import read_document
from docpipe.core.operators.extract.kg.domain.models import DocumentInput
from tests.fixtures.docling_structure import content_json, load_document, load_result
from tests.fixtures.docling_structure.chunking import chunks_of, structures_of


def recorded_row(*, name: str, max_tokens: int = 60, allowed_users: list[str] | None = None) -> dict[str, Any]:
    """Return a chunked row of a recorded document, with chunk structure and the page grades of the recording."""
    document = load_document(name)
    confidence = from_serve_response(confidence=load_result(name)["confidence"])
    chunks = chunks_of(document=document, max_tokens=max_tokens)
    structures = structures_of(document=document, max_tokens=max_tokens, confidence=confidence)
    row = {
        "id": name,
        "name": name,
        "content_json": content_json(name),
        "chunked_content": [
            {"chunk": chunk.text, "chunk_sequence_number": number, "start_index": 0, "structure": structure}
            for number, (chunk, structure) in enumerate(zip(chunks, structures, strict=True))
        ],
    }
    if allowed_users is not None:
        row["allowed_users"] = allowed_users
    return row


def text_row(*, document_id: str = "doc", texts: list[str]) -> dict[str, Any]:
    """Return a text-only row: chunks without structure and without `content_json`."""
    return {
        "id": document_id,
        "name": document_id,
        "chunked_content": [
            {"chunk": text, "chunk_sequence_number": number, "start_index": 0, "structure": None}
            for number, text in enumerate(texts)
        ],
    }


def to_document(*, row: dict[str, Any]) -> DocumentInput:
    """Read a row with the default column names."""
    return read_document(
        row=row, chunks_column="chunked_content", entities_column="entities", document_type_column="document_type"
    )
