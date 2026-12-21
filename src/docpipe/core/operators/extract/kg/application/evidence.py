# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Builds evidence records: a quote checked against the producing chunk, with the span recovered in the raw text."""

from collections.abc import Sequence

from docpipe.core.operators.extract.kg.application.text_matching import locate_quote
from docpipe.core.operators.graph.domain.models import Evidence, SourceChunk


def build_evidence(*, document_id: str, chunk: SourceChunk, quote: str, source_refs: Sequence[str] = ()) -> Evidence:
    """Check a quote against its chunk with whitespace normalization only.

    A quote found in the chunk is stored as the raw chunk text with its offsets. A quote that is not found keeps the
    proposed text with null offsets, so it stays inspectable and can never ground a fact.
    """
    span = locate_quote(chunk_text=chunk.text, quote=quote)
    if span is None:
        return Evidence(document_id, chunk.sequence, quote, None, None, tuple(source_refs))
    return Evidence(document_id, chunk.sequence, chunk.text[span[0] : span[1]], span[0], span[1], tuple(source_refs))
