# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""What a library holds according to its document cards, for one caller and one run."""

from __future__ import annotations

import json
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from docpipe.core.operators.graph.domain.ports.source_chunk_read import SourceReadError
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ReasonCode, merge_reasons
from docpipe.core.retrieval.application.library_population import LibraryDocument, LibraryPopulation
from docpipe.core.retrieval.application.library_tables import LibraryTables, TableResult
from docpipe.core.retrieval.application.table_layout import normalized_name
from docpipe.core.retrieval.domain.ports.source_card_read import DocumentCard, SourceCardReadPort

GENERATED_NOTE = "Kinds, titles and summaries are generated text. Use them to choose documents, never as proof."
CARD_WORDS_NOTE = "Words were matched against names and cards only. No match does not mean that no document has them."
MAX_PAGE_DOCUMENTS = 20
MAX_KINDS = 20
MAX_KIND_CHARS = 80
MAX_TEXT_CHARS = 300
# Shorter texts are for a document that does not fit alone. One character can take 12 in the result.
_TEXT_CHARS_TO_TRY = (MAX_TEXT_CHARS, 40, 10)
# Room for the notes, the result envelope, and the next offset or the graphs that come last.
_RESERVED_CHARS = 700
# Room for the names and numbers of the kind fields of one set.
_KIND_FIELDS_CHARS = 80
_UNKNOWN_KINDS = {"kinds": None, "kinds_left_out": None, "documents_without_kind": None}
_CUT_MARK = "…"

type _ListedCard = tuple[LibraryDocument, DocumentCard]


class LibraryCards:
    """The card reads of one run. Access rules and the record of delivered documents are those of its tables."""

    def __init__(self, *, reader: SourceCardReadPort, tables: LibraryTables, max_result_chars: int) -> None:
        self._reader = reader
        self._tables = tables
        self._max_result_chars = max_result_chars

    def describe_sets(
        self, *, population: LibraryPopulation, used_chars: int, deadline: CallDeadline
    ) -> tuple[dict[str, Mapping[str, Any]], tuple[ReasonCode, ...]]:
        """The kinds of documents in each set, and the reasons some are missing.

        ``used_chars`` is the size of the result without kinds. Kinds take at most half of the time and of the
        room that are left, so that the counts still arrive and the graphs listed after the sets are not cut.
        Without any room the result has no entry for any set.
        """
        set_count = max(len(population.set_counts), 1)
        free_chars = self._max_result_chars - used_chars - _RESERVED_CHARS - _KIND_FIELDS_CHARS * set_count
        if free_chars <= 0:
            return {}, ("output_limit",)
        card_deadline = CallDeadline.start(remaining_seconds=deadline.remaining() / 2)
        chars_per_set = free_chars // 2 // set_count
        documents_by_set = self._by_set(documents=population.memberships)
        overview: dict[str, Mapping[str, Any]] = {}
        reasons: list[ReasonCode] = []
        for set_id, document_count in population.set_counts.items():
            overview[set_id] = _UNKNOWN_KINDS
            if document_count is None:
                continue
            found, set_reasons = self._read_set(
                set_id=set_id,
                documents=documents_by_set.get(set_id, []),
                population=population,
                deadline=card_deadline,
            )
            reasons += set_reasons
            if found is not None:
                overview[set_id] = self._count_kinds(cards=[card for _, card in found], max_chars=chars_per_set)
        return overview, merge_reasons(reasons)

    def list_documents(
        self, *, kind: str | None, words: str | None, offset: int, deadline: CallDeadline
    ) -> TableResult:
        """One page of the documents that match, sized to fit a tool result.

        ``next_offset`` is the last item. The agent loop cuts a result from its end, so a page that lost
        documents never names a next offset that would skip them.
        """
        population = self._tables.population(deadline=deadline)
        found, reasons = self._read_library(population=population, deadline=deadline)
        if deadline.expired():
            return TableResult(reasons=("deadline",))
        if "candidate_limit" in reasons:
            return TableResult(reasons=reasons)
        matches = [match for match in found if self._matches(card=match[1], kind=kind, words=words or "")]
        matches.sort(key=lambda match: (match[1].document_name or "", match[1].document_id))
        page = self._page(matches=matches[offset : offset + MAX_PAGE_DOCUMENTS])
        end = offset + len(page)
        return TableResult(
            items=(
                {"documents_total": None if reasons else len(matches), "offset": offset},
                *page,
                {"next_offset": end if end < len(matches) else None},
            ),
            reasons=reasons,
            notes=(GENERATED_NOTE, CARD_WORDS_NOTE) if words else (GENERATED_NOTE,),
            documents=frozenset(document for document, _ in matches[offset:end]),
        )

    def _read_library(
        self, *, population: LibraryPopulation, deadline: CallDeadline
    ) -> tuple[list[_ListedCard], tuple[ReasonCode, ...]]:
        """The card of every document of the library, each document once."""
        reasons = list(population.reasons)
        if population.conflicting_ids:
            reasons.append("source_unavailable")
        cards: list[_ListedCard] = []
        for set_id, documents in self._by_set(documents=population.documents).items():
            found, set_reasons = self._read_set(
                set_id=set_id, documents=documents, population=population, deadline=deadline
            )
            cards += found or []
            reasons += set_reasons
        return cards, merge_reasons(reasons)

    def _read_set(
        self,
        *,
        set_id: str,
        documents: Sequence[LibraryDocument],
        population: LibraryPopulation,
        deadline: CallDeadline,
    ) -> tuple[list[_ListedCard] | None, tuple[ReasonCode, ...]]:
        """The documents of one set that can still be read, or None when the set cannot be read at all."""
        is_authorized = self._tables.row_authorizer(
            documents=documents, protected=set_id in population.protected_set_ids
        )
        try:
            cards = self._reader.read_cards(
                set_id=set_id,
                document_ids=[document.document_id for document in documents],
                is_authorized=is_authorized,
                deadline=deadline,
            )
        except SourceReadError:
            cards = None
        if deadline.expired():
            return None, ("deadline",)
        if cards is None:
            return None, ("unavailable",)
        found = [(document, card) for document, card in zip(documents, cards, strict=True) if card is not None]
        return found, () if len(found) == len(documents) else ("source_unavailable",)

    def _page(self, *, matches: Sequence[_ListedCard]) -> list[dict[str, Any]]:
        """The first matches that fit into one result, and at least one, so that following the offsets ends."""
        items: list[dict[str, Any]] = []
        for text_chars in _TEXT_CHARS_TO_TRY:
            items = [self._item(match=match, max_chars=text_chars) for match in matches]
            fitting = self._that_fit(items=items, max_chars=self._max_result_chars - _RESERVED_CHARS)
            if fitting:
                return fitting
        return items[:1]

    @staticmethod
    def _item(*, match: _ListedCard, max_chars: int) -> dict[str, Any]:
        document, card = match
        return {
            "document_id": card.document_id,
            "document_set_id": document.set_id,
            "document_name": LibraryCards._cut(text=card.document_name, max_chars=max_chars),
            "kind": LibraryCards._cut(text=card.kind, max_chars=min(max_chars, MAX_KIND_CHARS)),
            "title": LibraryCards._cut(text=card.title, max_chars=max_chars),
            "summary": LibraryCards._cut(text=card.summary, max_chars=max_chars),
        }

    @staticmethod
    def _by_set(*, documents: Iterable[LibraryDocument]) -> dict[str, list[LibraryDocument]]:
        by_set: dict[str, list[LibraryDocument]] = {}
        for document in documents:
            by_set.setdefault(document.set_id, []).append(document)
        return by_set

    @staticmethod
    def _count_kinds(*, cards: Sequence[DocumentCard], max_chars: int) -> dict[str, Any]:
        """Count the kinds, the most frequent first. A kind is shown in its most frequent spelling."""
        spellings_by_kind: dict[str, Counter[str]] = {}
        for card in cards:
            if card.kind is not None:
                spellings_by_kind.setdefault(normalized_name(name=card.kind), Counter())[card.kind] += 1
        kinds = []
        for _, spellings in sorted(spellings_by_kind.items(), key=lambda item: (-item[1].total(), item[0])):
            shown = min(spellings, key=lambda spelling: (-spellings[spelling], spelling))
            kinds.append(
                {
                    "kind": LibraryCards._cut(text=shown, max_chars=MAX_KIND_CHARS),
                    "documents": spellings.total(),
                }
            )
        listed = LibraryCards._that_fit(items=kinds[:MAX_KINDS], max_chars=max_chars)
        return {
            "kinds": listed,
            "kinds_left_out": len(kinds) - len(listed),
            "documents_without_kind": sum(card.kind is None for card in cards),
        }

    @staticmethod
    def _matches(*, card: DocumentCard, kind: str | None, words: str) -> bool:
        """Whether the card has this kind, and every word occurs in its texts."""
        if kind is not None and not LibraryCards._is_kind(card_kind=card.kind or "", wanted=kind):
            return False
        texts = (card.document_name, card.kind, card.title, card.summary)
        card_text = LibraryCards._folded(text="\n".join(text for text in texts if text))
        return all(word in card_text for word in LibraryCards._folded(text=words).split())

    @staticmethod
    def _is_kind(*, card_kind: str, wanted: str) -> bool:
        """Compare without case and white space. A kind that was shown cut finds every long kind that starts like it."""
        name, wanted_name = normalized_name(name=card_kind), normalized_name(name=wanted)
        was_cut = len(wanted) == MAX_KIND_CHARS and wanted.endswith(_CUT_MARK)
        if was_cut and len(card_kind) > MAX_KIND_CHARS:
            return name.startswith(wanted_name.removesuffix(_CUT_MARK))
        return name == wanted_name

    @staticmethod
    def _folded(*, text: str) -> str:
        """Text in which case and Unicode width make no difference."""
        return unicodedata.normalize("NFKC", text).casefold()

    @staticmethod
    def _cut(*, text: str | None, max_chars: int) -> str | None:
        if text is None or len(text) <= max_chars:
            return text
        return text[: max_chars - 1] + _CUT_MARK

    @staticmethod
    def _that_fit(*, items: list[dict[str, Any]], max_chars: int) -> list[dict[str, Any]]:
        """The leading items whose JSON text is not longer than ``max_chars``."""
        for count, item in enumerate(items):
            max_chars -= len(json.dumps(item)) + 2
            if max_chars < 0:
                return items[:count]
        return items
