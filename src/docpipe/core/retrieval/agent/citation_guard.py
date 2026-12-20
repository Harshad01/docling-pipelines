# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Removes citations of documents that no tool returned."""

import re
from collections.abc import Collection
from dataclasses import dataclass

# The prompt asks for ``[doc:<document_id>]``.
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
            if match.group(2) in retrieved_document_ids:
                return match.group(0)
            rejected += 1
            return ""

        return GuardedAnswer(text=_CITATION.sub(keep_or_drop, text), rejected=rejected)
