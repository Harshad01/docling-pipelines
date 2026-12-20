# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Reads one input row into a validated `DocumentInput`, or says why the document cannot be extracted."""

import json
from collections.abc import Iterable, Iterator
from typing import Any

from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.extract.kg.domain.models import DocumentInput
from docpipe.core.operators.graph.domain.models import SourceChunk
from docpipe.utils.core.memmap_file_utils import yield_chunks_from_file

_MAX_HINT_LENGTH = 200
_STRUCTURE_RECORD_LISTS = ("elements", "regions", "tables", "pages")


class InvalidDocumentError(ValueError):
    """The row breaks the input contract. The text is written here and never quotes row content."""


def read_document(
    *, row: dict[str, Any], chunks_column: str, entities_column: str, document_type_column: str
) -> DocumentInput:
    """Validate one row.

    Raises:
        InvalidDocumentError: When the id or the chunks are unusable.
    """
    document_id = row.get(OperatorConstants.Columns.ID)
    if not isinstance(document_id, str) or not document_id.strip():
        msg = "Document id is empty"
        raise InvalidDocumentError(msg)
    content_json = row.get(OperatorConstants.Columns.CONTENT_JSON)
    document_type = row.get(document_type_column)
    return DocumentInput(
        document_id=document_id,
        name=str(row.get(OperatorConstants.Columns.NAME) or document_id),
        chunks=_read_chunks(chunked_content=row.get(chunks_column)),
        content_json=content_json if isinstance(content_json, str) and content_json.strip() else None,
        document_type=document_type.strip() if isinstance(document_type, str) and document_type.strip() else None,
        entity_hints=_read_hints(raw=row.get(entities_column)),
    )


def _read_chunks(*, chunked_content: Any) -> tuple[SourceChunk, ...]:
    """Read the chunks of a row, inline or from a chunk file, in sequence order."""
    if chunked_content is None:
        msg = "Document has no chunks"
        raise InvalidDocumentError(msg)
    if isinstance(chunked_content, dict):
        raw_chunks: Iterable[Any] = _file_chunks(chunked_content)
    elif isinstance(chunked_content, list | tuple):
        raw_chunks = chunked_content
    else:
        msg = "Chunks are not a list"
        raise InvalidDocumentError(msg)
    chunks = tuple(_read_chunk(raw=raw) for raw in raw_chunks)
    if not chunks:
        msg = "Document has no chunks"
        raise InvalidDocumentError(msg)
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


def _integer_field(*, raw: dict[str, Any], key: str, label: str) -> int:
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        msg = f"Chunk has no integer {label}"
        raise InvalidDocumentError(msg)
    return value


def _read_chunk(*, raw: Any) -> SourceChunk:
    """Validate one chunk: its text, sequence number and start index."""
    if not isinstance(raw, dict):
        msg = "Chunk is not a record"
        raise InvalidDocumentError(msg)
    text = raw.get(OperatorConstants.Columns.CHUNK)
    if not isinstance(text, str) or not text.strip():
        msg = "Chunk has no text"
        raise InvalidDocumentError(msg)
    sequence = _integer_field(raw=raw, key=OperatorConstants.Columns.CHUNK_SEQUENCE_NUMBER, label="sequence number")
    start_index = _integer_field(raw=raw, key="start_index", label="start index")
    structure = raw.get("structure")
    if structure is not None and not isinstance(structure, dict):
        msg = "Chunk structure is not a record"
        raise InvalidDocumentError(msg)
    structure = structure or {}
    headings = structure.get("headings")
    if headings is None:
        headings = ()
    if not isinstance(headings, list | tuple):
        msg = "Chunk headings are not a list"
        raise InvalidDocumentError(msg)
    for key in _STRUCTURE_RECORD_LISTS:
        entries = structure.get(key)
        if entries is None:
            continue
        if not isinstance(entries, list | tuple) or not all(isinstance(entry, dict) for entry in entries):
            msg = f"Chunk structure {key} are not a list of records"
            raise InvalidDocumentError(msg)
        if key != "pages" and any(not isinstance(entry.get("ref"), str) or not entry["ref"] for entry in entries):
            msg = f"Chunk structure {key} contain a record without a reference"
            raise InvalidDocumentError(msg)
    for table in structure.get("tables") or ():
        cells = table.get("cells")
        if not isinstance(cells, list | tuple) or any(
            not isinstance(cell, dict) or not isinstance(cell.get("text"), str) for cell in cells
        ):
            msg = "Chunk structure table cells must be a list of records with text"
            raise InvalidDocumentError(msg)
    return SourceChunk(
        sequence=sequence, text=text, start_index=start_index, headings=tuple(headings), structure=structure or None
    )


def _read_hints(*, raw: Any) -> tuple[str, ...]:
    """Return the text values of the upstream `entities` column: hints for extraction, never verified facts."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return ()
    hints: dict[str, None] = {}
    _collect_text(value=raw, found=hints)
    return tuple(hints)


def _collect_text(*, value: Any, found: dict[str, None]) -> None:
    """Collect the string values of nested lists and records, keeping their first-seen order."""
    if isinstance(value, str):
        text = value.strip()
        if 1 < len(text) <= _MAX_HINT_LENGTH:
            found.setdefault(text, None)
    elif isinstance(value, dict):
        for item in value.values():
            _collect_text(value=item, found=found)
    elif isinstance(value, list):
        for item in value:
            _collect_text(value=item, found=found)
