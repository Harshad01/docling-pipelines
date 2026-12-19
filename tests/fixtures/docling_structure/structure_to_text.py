# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""One chunked row shared by the operators that read `structure`: the table payload sits on the first chunk only.

The row is built the way the chunker builds it, from the recorded `table.pdf` result, with chunks small enough that the
table's text is spread over several chunks. Consumers use `content_json` to resolve element refs and
`structure.low_grade` for the page grade; `content` is the row's DocLang document column.
"""

from typing import Any

from docpipe.core.operators.docling_confidence import from_serve_response
from tests.fixtures.docling_structure import content_json, doclang, load_document, load_result
from tests.fixtures.docling_structure.chunking import chunks_of, structures_of

SOURCE = "table.pdf"
CHUNK_MAX_TOKENS = 24


def chunked_row() -> dict[str, Any]:
    document = load_document(SOURCE)
    confidence = from_serve_response(confidence=load_result(SOURCE)["confidence"])
    chunks = chunks_of(document=document, max_tokens=CHUNK_MAX_TOKENS)
    structures = structures_of(document=document, max_tokens=CHUNK_MAX_TOKENS, confidence=confidence)
    return {
        "id": SOURCE,
        "name": SOURCE,
        "content": doclang(SOURCE),
        "content_json": content_json(SOURCE),
        "docling_confidence": confidence,
        "chunked_content": [
            {"chunk": chunk.text, "chunk_sequence_number": number, "start_index": 0, "structure": structure}
            for number, (chunk, structure) in enumerate(zip(chunks, structures, strict=True))
        ],
    }
