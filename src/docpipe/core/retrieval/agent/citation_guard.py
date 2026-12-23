# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Removes citations of documents and chunks that no tool returned."""

import re
from collections.abc import Collection
from dataclasses import dataclass

# The prompt asks for ``[doc:<document_id>]``, and in the graph arm ``[chunk:<document_id>:<sequence>]``.
# A model may also join several in one bracket, ``[doc:a, chunk:a:2]``, or write the brackets as ``【doc:a】``.
# A bracket that is never closed must not swallow the citation that follows it.
_NO_NEW_CITATION = r"(?![\[【](?:doc|chunk):)"
_CITATION = re.compile(
    rf"\s?(?:\[((?:doc|chunk):\s*(?:{_NO_NEW_CITATION}[^\]])+?)\s*\]"
    rf"|【((?:doc|chunk):\s*(?:{_NO_NEW_CITATION}[^】])+?)\s*】)"
)
_PART = re.compile(r"^(doc|chunk):\s*(.*)$", re.DOTALL)


@dataclass(frozen=True)
class GuardedAnswer:
    """The answer text without invented citations, and how many were removed."""

    text: str
    rejected: int


class CitationGuard:
    """Checks every citation against the document IDs and chunks the run retrieved."""

    @staticmethod
    def apply(
        *,
        text: str,
        retrieved_document_ids: Collection[str],
        retrieved_chunks: Collection[tuple[str, int]] = (),
    ) -> GuardedAnswer:
        """Keep citations of retrieved documents and chunks and drop the others, with the space before them."""
        rejected = 0

        def keep_or_drop(match: re.Match[str]) -> str:
            """Keep a citation whose parts were all retrieved; drop it and count it otherwise."""
            nonlocal rejected
            parts = CitationGuard._split(cited=match.group(1) or match.group(2))
            if all(
                CitationGuard._is_retrieved(part=part, document_ids=retrieved_document_ids, chunks=retrieved_chunks)
                for part in parts
            ):
                return match.group(0)
            rejected += 1
            return ""

        return GuardedAnswer(text=_CITATION.sub(keep_or_drop, text), rejected=rejected)

    @staticmethod
    def _split(*, cited: str) -> list[tuple[str, str]]:
        """The ``(kind, value)`` parts of a citation; a part without a prefix takes the kind of the first one."""
        first_kind = cited.split(":", 1)[0]
        parts = []
        for raw in cited.split(","):
            found = _PART.match(raw.strip())
            parts.append((found.group(1), found.group(2).strip()) if found else (first_kind, raw.strip()))
        return parts

    @staticmethod
    def _is_retrieved(
        *, part: tuple[str, str], document_ids: Collection[str], chunks: Collection[tuple[str, int]]
    ) -> bool:
        """Whether one document or chunk part of a citation was delivered by a tool."""
        kind, value = part
        if kind == "doc":
            return value in document_ids
        document_id, _, sequence = value.rpartition(":")
        return sequence.isascii() and sequence.isdecimal() and (document_id.strip(), int(sequence)) in chunks
