# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Removes citations of documents that no tool returned."""

import re
from collections.abc import Collection
from dataclasses import dataclass

# The prompt asks for ``[doc:<document_id>]``. A model may also join several: ``[doc:a, doc:b]``.
_CITATION = re.compile(r"(\s?)\[doc:\s*([^\]]+?)\s*\]")


@dataclass(frozen=True)
class GuardedAnswer:
    """The answer text without invented citations, and how many were removed."""

    text: str
    rejected: int


class CitationGuard:
    """Checks every ``[doc:<id>]`` citation against the document IDs the run retrieved."""

    @staticmethod
    def apply(*, text: str, retrieved_document_ids: Collection[str]) -> GuardedAnswer:
        """Keep citations of retrieved documents and drop the others, with the space before them."""
        rejected = 0

        def keep_or_drop(match: re.Match[str]) -> str:
            nonlocal rejected
            cited = match.group(2)
            if cited in retrieved_document_ids or all(
                document_id in retrieved_document_ids for document_id in CitationGuard._split(cited=cited)
            ):
                return match.group(0)
            rejected += 1
            return ""

        return GuardedAnswer(text=_CITATION.sub(keep_or_drop, text), rejected=rejected)

    @staticmethod
    def _split(*, cited: str) -> list[str]:
        """The document IDs of a combined citation, each with its optional ``doc:`` prefix removed."""
        return [part.strip().removeprefix("doc:").strip() for part in cited.split(",")]
