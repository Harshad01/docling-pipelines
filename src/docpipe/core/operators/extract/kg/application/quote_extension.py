# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Extends a quote that is too short for its fact to the table row, sentence or form block it was taken from."""

import re
from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from typing import Any

from docpipe.core.operators.extract.kg.application.document_structure import DocumentStructure
from docpipe.core.operators.extract.kg.application.entities import position_of
from docpipe.core.operators.extract.kg.application.structure_source import column_headers
from docpipe.core.operators.extract.kg.application.text_matching import collapse_spaces, locate_all
from docpipe.core.operators.extract.kg.domain.models import SOURCE_STRUCTURE, FactClaim
from docpipe.core.operators.graph.domain.models import Evidence, SourceChunk

# shortcut: a full stop before a capital letter ends a sentence, so "Acme Inc. Berlin" is cut in two and not extended.
# The marks of the second group end a sentence without a space after them.
_SENTENCE_END = re.compile(
    r"[.!?;]\s+(?=[^\W\d_a-z]|[\"\u201c\u201e(])|[\u3002\uff01\uff1f\uff1b\u0964\u061f\u06d4]\s*|\n"
)
_BOX_EDGES = ("page_no", "l", "t", "r", "coord_origin")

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
        # Code has already placed every table row in the chunk text for its own row facts, keyed by column.
        self._rows: dict[int, dict[Span, set[str]]] = defaultdict(dict)
        for claim in claims:
            if claim.source == SOURCE_STRUCTURE and claim.evidence.located:
                span = claim.evidence.quote_start, claim.evidence.quote_end
                self._rows[claim.chunk_sequence_number].setdefault(span, set()).update(key for key, _ in claim.literals)
        self._columns: dict[int, list[list[str]]] = defaultdict(list)
        for table in structure.tables():
            names = [texts[-1] for _, texts in sorted(column_headers(table=table).items())]
            for sequence in table.chunks:
                self._columns[sequence].append([name for name in names if names.count(name) == 1])

    def extend(
        self,
        *,
        evidence: Evidence,
        statement: str,
        supports: Callable[[str], bool],
        names_others: Callable[[str], bool],
    ) -> Evidence:
        """Return the evidence with the smallest kind of place that supports the fact, or unchanged when none is unique.

        `supports` tells whether a text holds everything the fact states. `names_others` tells whether it names an
        entity that is not part of the fact.
        """
        chunk = self._chunks[evidence.chunk_sequence_number]
        quotes = [
            quote
            for quote in locate_all(chunk_text=chunk.text, quote=evidence.quote)
            if not _cuts_a_word(text=chunk.text, at=quote[0]) and not _cuts_a_word(text=chunk.text, at=quote[1])
        ]
        for places in (self._row_places, self._sentence_places, self._block_places):
            found = set()
            for quote in quotes:
                fitting = (
                    place.span
                    for place in places(chunk=chunk, quote=quote, statement=statement)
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

    def joins_row_parts(self, *, evidence: Evidence) -> bool:
        """Tell whether a quote holds parts of several table rows and no complete one."""
        if not evidence.located:
            return False
        start, end = evidence.quote_start, evidence.quote_end
        touched = [row for row in self._rows[evidence.chunk_sequence_number] if row[0] < end and start < row[1]]
        if any(start <= row[0] and row[1] <= end for row in touched):
            return False
        # A row that is cut by the end of a chunk has no known place, but its columns still start over.
        chunk = self._chunks[evidence.chunk_sequence_number]
        return len(touched) > 1 or any(
            _columns_start_over(quote=evidence.quote, text=chunk.text, columns=columns)
            for columns in self._columns[chunk.sequence]
        )

    def _row_places(self, *, chunk: SourceChunk, quote: Span, statement: str) -> Iterator[_Place]:
        """Yield the table row that holds the quote, unless the statement names a column that the quote leaves out."""
        quoted = chunk.text[slice(*quote)]
        end = quote[0] + len(quoted.rstrip(" .,;|"))
        for row, columns in self._rows[chunk.sequence].items():
            if not (row[0] <= quote[0] and end <= row[1]):
                continue
            named = [column for column in columns if position_of(text=statement, words=column) is not None]
            if all(position_of(text=quoted, words=column) is not None for column in named):
                # The cells of a row belong together, so other names in it do not matter.
                yield _Place(span=row, text=chunk.text[slice(*row)], surroundings="")

    def _sentence_places(self, *, chunk: SourceChunk, quote: Span, statement: str) -> Iterator[_Place]:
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

    def _block_places(self, *, chunk: SourceChunk, quote: Span, statement: str) -> Iterator[_Place]:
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
        collapsed, offsets = collapse_spaces(chunk.text)
        found: list[_Element] = []
        after = 0
        for element in (chunk.structure or {}).get("elements") or []:
            text = collapse_spaces(self._structure.element_text(ref=element["ref"]))[0].strip()
            if not text:
                continue
            start = collapsed.find(text, after)
            if start == -1:
                return []
            after = start + len(text)
            box = next(iter(element.get("provenance") or []), None)
            usable = box if box and all(box.get(edge) is not None for edge in _BOX_EDGES) else None
            span = offsets[start], offsets[after - 1] + 1
            found.append(_Element(span=span, text=text, in_region=bool(element.get("region_ref")), box=usable))
        if all(element.box for element in found):
            return found
        # One element without a position could stand in any column, so no position of the chunk can be trusted.
        return [replace(element, box=None) for element in found]


def _columns_start_over(*, quote: str, text: str, columns: list[str]) -> bool:
    """Tell whether the "column = value" cells of a quote pass from one row to the next without a complete row."""
    written = [column for column in columns if _cell_starts(text=text, column=column)]
    cells = sorted(
        (start, at) for at, column in enumerate(written) for start in _cell_starts(text=quote, column=column)
    )
    rows: list[list[int]] = []
    for _, column in cells:
        if not rows or column <= rows[-1][-1]:
            rows.append([])
        rows[-1].append(column)
    # A row between two others is complete even when some of its cells are empty.
    return len(rows) == 2 and not any(row[0] == 0 and row[-1] == len(written) - 1 for row in rows)


def _cell_starts(*, text: str, column: str) -> list[int]:
    return [match.start() for match in re.finditer(rf"(?<!\w){re.escape(column)}\s*=", text)]


def _cuts_a_word(*, text: str, at: int) -> bool:
    """Tell whether an offset lies inside a word or a number, as in "Qty = 3" taken from "Qty = 30"."""
    before, after = text[max(0, at - 2) : at], text[at : at + 2]
    in_word = re.search(r"\w\Z", before) and re.match(r"\w", after)
    in_number = re.search(r"\d\Z", before) and re.match(r"[.,]\d", after)
    after_separator = re.search(r"\d[.,]\Z", before) and re.match(r"\d", after)
    return bool(in_word or in_number or after_separator)
