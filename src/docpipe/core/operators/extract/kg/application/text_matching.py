# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Whitespace-only text matching with spans that point back into the raw chunk text."""

import unicodedata

from docpipe.core.operators.graph.domain.identity import normalize_name


def is_space(char: str) -> bool:
    """Tell whether a character is a space for matching, including every Unicode space such as U+00A0."""
    return char.isspace() or unicodedata.category(char) == "Zs"


def collapse_spaces(text: str) -> tuple[str, list[int]]:
    """Collapse each run of spaces to one space.

    Returns:
        The collapsed text and, for each of its characters, the offset of that character in `text`.
    """
    kept: list[str] = []
    offsets: list[int] = []
    in_run = False
    for offset, char in enumerate(text):
        if is_space(char):
            if not in_run:
                kept.append(" ")
                offsets.append(offset)
            in_run = True
            continue
        in_run = False
        kept.append(char)
        offsets.append(offset)
    return "".join(kept), offsets


def locate_all(*, chunk_text: str, quote: str) -> list[tuple[int, int]]:
    """Return every `(start, end)` span of `chunk_text` that equals `quote` apart from whitespace.

    Offsets are zero-based and end-exclusive in the raw chunk text. The match is case-sensitive.
    """
    needle = collapse_spaces(quote)[0].strip()
    if not needle:
        return []
    haystack, offsets = collapse_spaces(chunk_text)
    spans = []
    index = haystack.find(needle)
    while index != -1:
        spans.append((offsets[index], offsets[index + len(needle) - 1] + 1))
        index = haystack.find(needle, index + 1)
    return spans


def locate_quote(*, chunk_text: str, quote: str) -> tuple[int, int] | None:
    """Return the first span of `chunk_text` that equals `quote` apart from whitespace, or None."""
    spans = locate_all(chunk_text=chunk_text, quote=quote)
    return spans[0] if spans else None


def contains_folded(*, text: str, needle: str) -> bool:
    """Tell whether `needle` occurs in `text` ignoring case and spacing."""
    folded_needle = normalize_name(needle)
    return bool(folded_needle) and folded_needle in normalize_name(text)
