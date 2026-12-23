# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the library overview and the document list, over an in-memory library."""

from __future__ import annotations

from typing import Any

import pytest

from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.retrieval.agent.agent_tool import ToolOutcome
from docpipe.core.retrieval.application import library_population
from docpipe.core.retrieval.application.library_cards import CARD_WORDS_NOTE, GENERATED_NOTE
from docpipe.core.retrieval.application.library_tables import LibraryTables, TableResult
from tests.unit.core.retrieval.application.fakes import expire_now
from tests.unit.core.retrieval.application.table_fakes import FakeTableStore, library, library_cards
from tests.unit.core.retrieval.vector_fakes import CALLER, FakeResolver, derivative

TWO_SETS = FakeResolver(derivative(set_id="set-1"), derivative(set_id="set-2"))


def overview(store: FakeTableStore, *, resolver: FakeResolver | None = None, **limits: int):
    tables = library(store=store, resolver=resolver)
    deadline = CallDeadline.start()
    items, reasons = library_cards(store=store, tables=tables, **limits).describe_sets(
        population=tables.population(deadline=deadline), deadline=deadline
    )
    return {item.pop("document_set_id"): item for item in items}, reasons


def listed(
    store: FakeTableStore,
    *,
    tables: LibraryTables | None = None,
    max_result_chars: int = 8_000,
    **arguments: Any,
) -> TableResult:
    cards = library_cards(store=store, tables=tables or library(store=store), max_result_chars=max_result_chars)
    defaults: dict[str, Any] = {"kind": None, "words": None, "offset": 0, "deadline": CallDeadline.start()}
    return cards.list_documents(**{**defaults, **arguments})


def ids(result: TableResult) -> list[str]:
    return [item["document_id"] for item in result.items if "document_id" in item]


def store_with(count: int, **card: str) -> FakeTableStore:
    store = FakeTableStore()
    for index in range(count):
        store.put(f"d{index:03}", card=card)
    return store


class TestOverview:
    def test_spellings_are_merged_and_documents_without_a_card_are_counted(self):
        store = FakeTableStore()
        for index, kind in enumerate(["Invoice"] * 12 + ["in voice"] * 3 + ["Lease"] * 4):
            store.put(f"d{index}", card={"kind": kind})
        store.put("none")

        kinds, reasons = overview(store)

        assert reasons == ()
        assert kinds["set-1"] == {
            "kinds": [{"kind": "Invoice", "documents": 15}, {"kind": "Lease", "documents": 4}],
            "kinds_left_out": 0,
            "documents_without_kind": 1,
        }

    def test_equal_counts_are_ordered_by_name_and_kinds_over_the_limit_are_counted(self):
        store = FakeTableStore()
        for index in reversed(range(23)):
            store.put(f"d{index}", card={"kind": f"kind {index:02}"})

        kinds, _ = overview(store)

        assert [item["kind"] for item in kinds["set-1"]["kinds"]] == [f"kind {index:02}" for index in range(20)]
        assert kinds["set-1"]["kinds_left_out"] == 3

    def test_each_set_is_counted_from_its_own_cards_also_for_a_document_with_two_revisions(self):
        store = FakeTableStore()
        store.put("d1", set_id="set-1", revision="h1", card={"kind": "Draft"})
        store.put("d1", set_id="set-2", revision="h2", card={"kind": "Lease"})

        kinds, _ = overview(store, resolver=TWO_SETS)

        assert [kinds[key]["kinds"][0]["kind"] for key in ("set-1", "set-2")] == ["Draft", "Lease"]

    def test_a_set_whose_cards_cannot_be_read_has_null_kinds_and_the_other_set_keeps_its_own(self):
        store = FakeTableStore()
        store.put("d1", set_id="set-1", card={"kind": "Lease"})
        store.put("d2", set_id="set-2", card={"kind": "Lease"})
        store.failing_sets.add("set-1")

        kinds, reasons = overview(store, resolver=TWO_SETS)

        assert (kinds["set-1"]["kinds"], reasons) == (None, ("unavailable",))
        assert kinds["set-2"]["kinds"] == [{"kind": "Lease", "documents": 1}]

    def test_cards_get_only_a_part_of_the_time(self, monkeypatch):
        store = store_with(1, kind="Lease")
        given: list[float] = []
        read = store.read_cards

        def measure(**arguments):
            given.append(arguments["deadline"].remaining())
            expire_now(deadline=arguments["deadline"])
            return read(**arguments)

        monkeypatch.setattr(store, "read_cards", measure)
        tables, deadline = library(store=store), CallDeadline.start(remaining_seconds=4)

        kinds, reasons = library_cards(store=store, tables=tables).describe_sets(
            population=tables.population(deadline=deadline), deadline=deadline
        )

        assert (kinds[0]["kinds"], reasons) == (None, ("deadline",))
        assert given[0] <= 2 and not deadline.expired()

    def test_cards_that_arrive_after_their_time_are_not_counted(self, monkeypatch):
        store = store_with(1, kind="Lease")
        read = store.read_cards

        def finish_late(**arguments):
            cards = read(**arguments)
            expire_now(deadline=arguments["deadline"])
            return cards

        monkeypatch.setattr(store, "read_cards", finish_late)

        kinds, reasons = overview(store)

        assert (kinds["set-1"]["kinds"], reasons) == (None, ("deadline",))

    def test_an_unreadable_document_makes_the_kinds_incomplete(self):
        store = store_with(2, kind="Lease")

        def remove_a_document() -> None:
            del store.sets["set-1"]["d000"]

        store.before_cards = remove_a_document

        kinds, reasons = overview(store)

        assert kinds["set-1"]["kinds"] == [{"kind": "Lease", "documents": 1}]
        assert reasons == ("source_unavailable",)

    def test_a_library_over_the_bound_has_null_kinds(self, monkeypatch):
        monkeypatch.setattr(library_population, "MAX_POPULATION_DOCUMENTS", 1)

        kinds, _ = overview(store_with(2, kind="Lease"))

        assert kinds["set-1"]["kinds"] is None


class TestPages:
    def test_following_the_offsets_returns_every_match_once(self):
        store = store_with(45)

        second = listed(store, offset=20)

        assert second.items[0] == {"documents_total": 45, "offset": 20}
        assert ids(second) == [f"d{index:03}" for index in range(20, 40)]
        assert second.items[-1] == {"next_offset": 40}
        assert listed(store, offset=40).items[-1] == {"next_offset": None}

    def test_documents_are_ordered_by_name_then_id(self):
        store = FakeTableStore()
        store.put("z", name="a.pdf")
        store.put("b", name="same.pdf")
        store.put("a", name="same.pdf")

        assert ids(listed(store)) == ["z", "a", "b"]

    @pytest.mark.parametrize("max_result_chars", [1_500, 4_000, 8_000])
    def test_a_page_fits_the_result_limit_and_the_next_one_goes_on_after_it(self, max_result_chars):
        store = store_with(25, kind="Lease", title="t" * 120, summary="s" * 250)

        page = listed(store, words="t", max_result_chars=max_result_chars)

        assert len(ToolOutcome(items=page.items, notes=page.notes).to_json()) <= max_result_chars
        assert 0 < len(ids(page)) < 20
        assert page.items[-1] == {"next_offset": len(ids(page))}

    def test_small_pages_return_every_document_once(self):
        store = store_with(30, title="t" * 200)
        seen: list[str] = []
        offset: int | None = 0
        while offset is not None:
            page = listed(store, offset=offset, max_result_chars=2_000)
            seen += ids(page)
            offset = page.items[-1]["next_offset"]

        assert seen == [f"d{index:03}" for index in range(30)]

    @pytest.mark.parametrize(("max_result_chars", "text_chars"), [(8_000, 40), (2_000, 10)])
    def test_a_document_that_is_too_long_for_a_page_is_shown_with_shorter_texts(self, max_result_chars, text_chars):
        long_text = "\N{GRINNING FACE}" * 400
        store = store_with(2, kind=long_text, title=long_text, summary=long_text)

        first = listed(store, max_result_chars=max_result_chars)

        assert len(ToolOutcome(items=first.items, notes=first.notes).to_json()) <= max_result_chars
        assert ids(first)[0] == "d000"
        assert len(first.items[1]["title"]) == text_chars

    def test_an_offset_after_the_end_gives_an_empty_last_page(self):
        assert listed(store_with(2), offset=5).items == (
            {"documents_total": 2, "offset": 5},
            {"next_offset": None},
        )


class TestMatching:
    @pytest.fixture
    def store(self) -> FakeTableStore:
        store = FakeTableStore()
        store.put("clinic", card={"kind": "Lease", "title": "Clinic rooms", "summary": "Palmer rents rooms."})
        store.put("office", card={"kind": "lease", "title": "Office"})
        store.put("bill", card={"kind": "Invoice", "summary": "Clinic supplies"})
        store.put("wide", card={"title": "\uff23\uff41\uff46\uff45 order"})
        return store

    @pytest.mark.parametrize(
        ("arguments", "found"),
        [
            ({"kind": "LEASE"}, ["clinic", "office"]),
            ({"kind": "Lease", "words": "CLINIC"}, ["clinic"]),
            ({"words": "palmer clinic"}, ["clinic"]),
            ({"words": "invoice supplies"}, ["bill"]),
            ({"words": "cafe"}, ["wide"]),
            ({"words": "office.pdf"}, ["office"]),
            ({"words": "chunk zero"}, []),
            ({"kind": "Contract"}, []),
        ],
    )
    def test_kind_and_all_words_must_match(self, store, arguments, found):
        result = listed(store, **arguments)

        assert ids(result) == found
        assert result.items[0]["documents_total"] == len(found)
        assert result.notes == ((GENERATED_NOTE, CARD_WORDS_NOTE) if "words" in arguments else (GENERATED_NOTE,))

    def test_a_long_kind_is_cut_and_still_finds_its_documents(self):
        store = store_with(1, kind="k" * 100, title="t" * 400)
        kinds, _ = overview(store)
        shown = kinds["set-1"]["kinds"][0]["kind"]

        document = listed(store, kind=shown).items[1]

        assert (len(shown), shown[-1]) == (80, "…")
        assert document["kind"] == shown
        assert (len(document["title"]), document["title"][-1]) == (300, "…")

    @pytest.mark.parametrize("kind", ["…", "Lease…"])
    def test_a_mark_that_somebody_wrote_is_not_a_cut_kind(self, kind):
        store = store_with(1, kind="Lease renewal")
        store.put("none")

        assert ids(listed(store, kind=kind)) == []

    def test_long_kinds_that_start_alike_stay_two_kinds(self):
        store = FakeTableStore()
        store.put("a", card={"kind": "k" * 90 + " one"})
        store.put("b", card={"kind": "k" * 90 + " two"})

        kinds, _ = overview(store)

        assert [item["documents"] for item in kinds["set-1"]["kinds"]] == [1, 1]
        assert ids(listed(store, kind="k" * 90 + " one")) == ["a"]


class TestAccess:
    def test_a_hidden_document_shows_nowhere(self):
        store = FakeTableStore()
        store.put("mine", users=(CALLER,), card={"kind": "Lease"})
        store.put("hidden", users=("bob",), card={"kind": "Dismissal letter"})
        resolver = FakeResolver(derivative(protected=True))

        kinds, reasons = overview(store, resolver=resolver)
        page = listed(store, tables=library(store=store, resolver=resolver))

        assert (kinds["set-1"]["kinds"], reasons) == ([{"kind": "Lease", "documents": 1}], ())
        assert (ids(page), page.items[0]["documents_total"], page.reasons) == (["mine"], 1, ())

    def test_a_document_revoked_while_cards_are_read_is_left_out_without_a_total(self):
        store = FakeTableStore()
        store.put("d1", users=(CALLER,))
        store.put("d2", users=(CALLER,))
        store.before_cards = lambda: setattr(store.sets["set-1"]["d2"], "users", ("bob",))

        page = listed(store, tables=library(store=store, resolver=FakeResolver(derivative(protected=True))))

        assert (ids(page), page.items[0]["documents_total"]) == (["d1"], None)
        assert page.reasons == ("source_unavailable",)

    def test_two_sets_with_one_revision_list_the_first_card_and_two_revisions_list_nothing(self):
        store = FakeTableStore()
        store.put("same", set_id="set-1", card={"kind": "First"})
        store.put("same", set_id="set-2", card={"kind": "Second"})
        store.put("other", set_id="set-1", revision="h1")
        store.put("other", set_id="set-2", revision="h2")

        page = listed(store, tables=library(store=store, resolver=TWO_SETS))

        assert [(item["document_id"], item["document_set_id"], item["kind"]) for item in page.items[1:-1]] == [
            ("same", "set-1", "First")
        ]
        assert page.reasons == ("source_unavailable",)

    def test_a_set_that_cannot_be_read_leaves_the_other_one(self):
        store = FakeTableStore()
        store.put("d1", set_id="set-1")
        store.put("d2", set_id="set-2")
        store.failing_sets.add("set-1")

        page = listed(store, tables=library(store=store, resolver=TWO_SETS))

        assert (ids(page), page.reasons) == (["d2"], ("unavailable",))

    def test_no_document_is_returned_after_the_deadline(self):
        store, deadline = store_with(1), CallDeadline.start()
        store.before_cards = lambda: expire_now(deadline=deadline)

        assert listed(store, deadline=deadline) == TableResult(reasons=("deadline",))


class TestDeliveredDocuments:
    def test_only_the_documents_of_the_page_are_checked_later(self):
        store = store_with(25)
        tables = library(store=store)
        tables.record_delivery(result=listed(store, tables=tables))

        store.sets["set-1"].pop("d024")
        assert tables.sources_hold(deadline=CallDeadline.start())

        store.sets["set-1"].pop("d000")
        assert not tables.sources_hold(deadline=CallDeadline.start())
