# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Chunking helpers for tests: Docling's HybridChunker with a tokenizer that needs no model download."""

from typing import Any

from docling_core.transforms.chunker.hierarchical_chunker import DocChunk
from docling_core.transforms.chunker.hybrid_chunker import HybridChunker
from docling_core.transforms.chunker.tokenizer.base import BaseTokenizer
from docling_core.types.doc import DoclingDocument

from docpipe.core.operators.functional.chunk_structure import ChunkStructure


class WordTokenizer(BaseTokenizer):
    """Counts whitespace-separated words as tokens."""

    max_tokens: int = 512

    def count_tokens(self, text: str) -> int:
        return len(text.split())

    def get_max_tokens(self) -> int:
        return self.max_tokens

    def get_tokenizer(self) -> Any:
        return None


def hybrid_chunker(*, max_tokens: int = 512) -> HybridChunker:
    return HybridChunker(tokenizer=WordTokenizer(max_tokens=max_tokens), merge_peers=True)


def chunks_of(*, document: DoclingDocument, max_tokens: int = 512) -> list[DocChunk]:
    return list(hybrid_chunker(max_tokens=max_tokens).chunk(dl_doc=document))


def structures_of(
    *, document: DoclingDocument, max_tokens: int = 512, confidence: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """The `structure` of every chunk of a document, in reading order."""
    emitted_table_refs: set[str] = set()
    return [
        ChunkStructure.build(
            chunk=chunk, document=document, confidence=confidence, emitted_table_refs=emitted_table_refs
        )
        for chunk in chunks_of(document=document, max_tokens=max_tokens)
    ]
