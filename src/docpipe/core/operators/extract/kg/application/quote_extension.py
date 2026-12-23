# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Extends a quote that is too short for its fact to the table row, sentence or form block it was taken from."""

import re
from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from typing import Any

from docpipe.core.operators.extract.kg.application.document_structure import DocumentStructure
from docpipe.core.operators.extract.kg.application.text_matching import locate_all
from docpipe.core.operators.extract.kg.domain.models import SOURCE_STRUCTURE, FactClaim
from docpipe.core.operators.graph.domain.models import Evidence, SourceChunk

# shortcut: a full stop before a capital letter ends a sentence, so "Acme Inc. Berlin" is cut in two and not extended.
_SENTENCE_END = re.compile(r"[.!?;]\s+(?=[^\W\d_a-z]|[\"\u201c\u201e(])|\n")

Span = tuple[int, int]


@dataclass(frozen=True)
class _Element:
    """One native element of a chunk: where its text stands in the chunk and on the page."""

    span: Span
    text: str
    in_region: bool
    box: dict[str, Any] | None

    def stands_above(self, *, other: "_Element") -> bool:
        """Tell whether this element comes before the other one in the same column of a page.

        Without positions on both sides, the reading order alone decides.
        """
        if self.span[0] >= other.span[0]:
            return False
        if self.box is None or other.box is None:
            return self.box is other.box
        higher = self.box["t"] >= other.box["t"]
        if self.box["coord_origin"] != "BOTTOMLEFT":
            higher = self.box["t"] <= other.box["t"]
        return (
            higher
            and self.box["page_no"] == other.box["page_no"]
            and self.box["l"] < other.box["r"]
            and other.box["l"] < self.box["r"]
        )


@dataclass(frozen=True)
class _Place:
    """A text span around a quote, the text that may support a fact, and the text that must name nobody else."""

    span: Span
    text: str
    surroundings: str


class QuoteExtender:
    """Finds the one place around a quote that supports the whole fact."""

    def __init__(
        self, *, chunks: Sequence[SourceChunk], structure: DocumentStructure, claims: Sequence[FactClaim]
    ) -> None:
        self._chunks = {chunk.sequence: chunk for chunk in chunks}
        self._structure = structure
        self._elements: dict[int, list[_Element]] = {}
        # Code has already placed every table row in the chunk text for its own row facts.
        self._rows: dict[int, list[Span]] = defaultdict(list)
        for claim in claims:
            if claim.source == SOURCE_STRUCTURE and claim.evidence.located:
                self._rows[claim.chunk_sequence_number].append((claim.evidence.quote_start, claim.evidence.quote_end))

    def extend(
        self, *, evidence: Evidence, supports: Callable[[str], bool], names_others: Callable[[str], bool]
    ) -> Evidence:
        """Return the evidence with the smallest kind of place that supports the fact, or unchanged when none is unique.

        `supports` tells whether a text holds everything the fact states. `names_others` tells whether it names an
        entity that is not part of the fact.
        """
        chunk = self._chunks[evidence.chunk_sequence_number]
        quotes = locate_all(chunk_text=chunk.text, quote=evidence.quote)
        for places in (self._row_places, self._sentence_places, self._block_places):
            found = set()
            for quote in quotes:
                fitting = (
                    place.span
                    for place in places(chunk=chunk, quote=quote)
                    if supports(place.text) and not names_others(place.surroundings)
                )
                if (smallest := next(fitting, None)) is not None:
                    found.add(smallest)
            if len(found) > 1:
                break
            if found:
                start, end = found.pop()
                return replace(evidence, quote=chunk.text[start:end], quote_start=start, quote_end=end)
        return evidence

    def _row_places(self, *, chunk: SourceChunk, quote: Span) -> Iterator[_Place]:
        """Yield the table row a quote touches. A quote that touches two rows belongs to neither."""
        touched = {row for row in self._rows[chunk.sequence] if row[0] < quote[1] and quote[0] < row[1]}
        if len(touched) == 1:
            row = touched.pop()
            start, end = min(row[0], quote[0]), max(row[1], quote[1])
            # The cells of a row belong together, so other names in it do not matter.
            yield _Place(span=(start, end), text=chunk.text[start:end], surroundings="")

    def _sentence_places(self, *, chunk: SourceChunk, quote: Span) -> Iterator[_Place]:
        """Yield the sentence that holds the whole quote. A table is no prose: its rows can look like one sentence."""
        in_table = any(row[0] < quote[1] and quote[0] < row[1] for row in self._rows[chunk.sequence])
        if in_table or (chunk.structure and self._element_at(chunk=chunk, quote=quote) is None):
            return
        start = 0
        for end in [*(match.end() for match in _SENTENCE_END.finditer(chunk.text)), len(chunk.text)]:
            if start <= quote[0] and quote[1] <= end:
                sentence = chunk.text[start:end].rstrip()
                yield _Place(span=(start, start + len(sentence)), text=sentence, surroundings=sentence)
            start = end

    def _block_places(self, *, chunk: SourceChunk, quote: Span) -> Iterator[_Place]:
        """Yield the quoted form element with the elements above it in its column, one more element each time.

        The text between two elements of a column can belong to the column beside it, so only the column's own text
        counts as support. The surroundings are the whole column: a name below the quote can be its owner too.
        """
        own = self._element_at(chunk=chunk, quote=quote)
        if own is None or not own.in_region:
            return
        elements = self._elements_of(chunk=chunk)
        above = [item for item in elements if item.stands_above(other=own)]
        below = [item for item in elements if own.stands_above(other=item)]
        column = "\n".join(item.text for item in (*above, own, *below))
        for first in range(len(above) - 1, -1, -1):
            text = "\n".join(item.text for item in (*above[first:], own))
            yield _Place(span=(above[first].span[0], own.span[1]), text=text, surroundings=column)

    def _element_at(self, *, chunk: SourceChunk, quote: Span) -> _Element | None:
        """Return the text element that holds the whole quote, if there is one."""
        for element in self._elements_of(chunk=chunk):
            if element.span[0] <= quote[0] and quote[1] <= element.span[1]:
                return element
        return None

    def _elements_of(self, *, chunk: SourceChunk) -> list[_Element]:
        """Return the text elements of a chunk in order, or nothing when one of them cannot be found in its text."""
        if chunk.sequence not in self._elements:
            self._elements[chunk.sequence] = self._locate_elements(chunk=chunk)
        return self._elements[chunk.sequence]

    def _locate_elements(self, *, chunk: SourceChunk) -> list[_Element]:
        found: list[_Element] = []
        after = 0
        for element in (chunk.structure or {}).get("elements") or []:
            text = self._structure.element_text(ref=element["ref"]).strip()
            if not text:
                continue
            span = next((s for s in locate_all(chunk_text=chunk.text, quote=text) if s[0] >= after), None)
            if span is None:
                return []
            box = next(iter(element.get("provenance") or []), None)
            found.append(_Element(span=span, text=text, in_region=bool(element.get("region_ref")), box=box))
            after = span[1]
        return found
