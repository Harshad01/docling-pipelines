# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for exact reads and calculations over a library's tables."""

import json
from itertools import pairwise
from typing import Any

import pytest

from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.retrieval.application import library_population, library_tables
from docpipe.core.retrieval.application.library_population import LibraryDocument
from docpipe.core.retrieval.application.library_tables import LibraryTables, TableResult
from tests.unit.core.retrieval.application.fakes import expire_now
from tests.unit.core.retrieval.application.table_fakes import FakeTableStore, cell, grid, library, stored_table
from tests.unit.core.retrieval.vector_fakes import CALLER, FakeResolver, derivative

HEADER = ["Item", "Net worth"]


def invoice(*rows: list[str], header: list[str] | None = None) -> dict[str, Any]:
    return grid(header=header or HEADER, rows=rows)


def layouts(tables: LibraryTables) -> list[dict[str, Any]]:
    return list(tables.list_layouts(deadline=CallDeadline.start()).items[1:])


def layout_id(tables: LibraryTables) -> str:
    return layouts(tables)[0]["table_id"]


def read(tables: LibraryTables, *, table_id: str | None = None, **arguments: Any) -> TableResult:
    defaults: dict[str, Any] = {
        "columns": None,
        "sort_by": None,
        "descending": False,
        "document_id": None,
        "offset": 0,
        "deadline": CallDeadline.start(),
    }
    return tables.read_rows(layout_id=table_id or layout_id(tables), **{**defaults, **arguments})


def calculate(tables: LibraryTables, operation: str, *, column: str = "Net worth", **arguments: Any) -> TableResult:
    defaults: dict[str, Any] = {"document_id": None, "deadline": CallDeadline.start()}
    return tables.calculate(
        layout_id=arguments.pop("table_id", None) or layout_id(tables),
        column=column,
        operation=operation,  # type: ignore[arg-type]
        **{**defaults, **arguments},
    )


def rows_of(result: TableResult) -> list[list[str]]:
    return [row for item in result.items for row in item.get("rows", {}).values()]


def ids_by_name(result: TableResult) -> dict[str, str]:
    return {row[0]: row_id for item in result.items for row_id, row in item.get("rows", {}).items()}


def next_offset(result: TableResult) -> int | None:
    return result.items[-1]["next_offset"]


def values_of(result: TableResult) -> dict[str, str]:
    return {item["unit"]: item["value"] for item in result.items[1:] if "unit" in item}


def store_with(**documents: list[dict[str, Any]]) -> FakeTableStore:
    store = FakeTableStore()
    for document_id, tables in documents.items():
        store.put(document_id, *tables)
    return store


class TestLayouts:
    def test_tables_with_the_same_header_words_are_one_layout(self):
        store = store_with(
            a=[invoice(["Chair", "1"], ["Lamp", "2"])],
            b=[invoice(["Desk", "3"], header=["item", "Networth"])],
            c=[grid(header=["Name"], rows=[["x"]]), stored_table(cell("no header", row=0, col=0))],
        )

        result = library(store=store).list_layouts(deadline=CallDeadline.start())

        assert result.items[0] == {"layouts_total": 2, "tables_without_header": 1}
        first = result.items[1]
        assert (first["columns"], first["tables"], first["rows"], first["documents"]) == (HEADER, 2, 3, 2)
        assert result.reasons == ()

    def test_a_library_without_tables_is_complete(self):
        result = library(store=store_with(a=[])).list_layouts(deadline=CallDeadline.start())

        assert result.items == ({"layouts_total": 0, "tables_without_header": 0},)
        assert result.reasons == ()

    def test_layouts_over_the_cap_are_reported(self, monkeypatch):
        monkeypatch.setattr(library_tables, "MAX_LAYOUTS", 1)
        store = store_with(a=[invoice(["Chair", "1"]), grid(header=["Name"], rows=[["x"]])])

        result = library(store=store).list_layouts(deadline=CallDeadline.start())

        assert (len(result.items), result.items[0]["layouts_total"], result.reasons) == (2, 2, ("result_limit",))


class TestRows:
    def test_following_next_offset_returns_every_row_once_within_the_size_limit(self):
        documents = {
            f"doc-{number}": [invoice(*([f"item {number}-{row}", str(row)] for row in range(9)))]
            for number in range(20)
        }
        tables = library(store=store_with(**documents), max_result_chars=1_000)
        table_id = layout_id(tables)

        seen: list[list[str]] = []
        offset: int | None = 0
        while offset is not None:
            page = read(tables, table_id=table_id, offset=offset)
            assert len(json.dumps(page.items)) < 1_000
            assert page.items[0]["rows_total"] == 180
            seen += rows_of(page)
            offset = next_offset(page)

        assert len(seen) == 180
        assert len({row[0] for row in seen}) == 180

    def test_neighbouring_rows_of_one_document_are_one_item_with_its_id_and_name(self):
        store = store_with(a=[invoice(["Chair", "1"], ["Lamp", "2"])], b=[invoice(["Desk", "3"])])

        result = read(library(store=store))

        items = result.items[1:-1]
        assert [(item["document_id"], item["document_name"]) for item in items] == [("a", "a.pdf"), ("b", "b.pdf")]
        assert [list(item["rows"].values()) for item in items] == [[["Chair", "1"], ["Lamp", "2"]], [["Desk", "3"]]]

    def test_a_row_keeps_its_id_in_every_call_and_shares_it_with_no_other_row(self):
        same_table = invoice(["Chair", "2"], ["Lamp", "1"])
        tables = library(store=store_with(a=[same_table, same_table], b=[same_table]))

        in_order = {row_id for item in read(tables).items for row_id in item.get("rows", {})}
        by_price = {row_id for item in read(tables, sort_by="Net worth").items for row_id in item.get("rows", {})}
        of_b = {row_id for item in read(tables, document_id="b").items for row_id in item.get("rows", {})}

        assert len(in_order) == 6
        assert by_price == in_order
        assert len(of_b) == 2 and of_b < in_order

    def test_a_row_larger_than_the_page_is_still_returned(self):
        tables = library(store=store_with(a=[invoice(["x" * 2_000, "1"], ["Lamp", "2"])]), max_result_chars=1_000)

        assert next_offset(read(tables)) == 1

    def test_numbers_sort_by_value_and_rows_without_one_come_last(self):
        table = invoice(["a", "998,00"], ["b", ""], ["c", "32 494,00"], ["d", "1 200,50"])

        result = read(library(store=store_with(a=[table])), sort_by="networth", descending=True)

        assert [row[1] for row in rows_of(result)] == ["32 494,00", "1 200,50", "998,00", ""]
        assert result.items[0]["sorted_as"] == "number"

    def test_a_column_with_no_more_numbers_than_words_sorts_as_text(self):
        table = invoice(["a", "998,00"], ["b", "unknown"], ["c", "7,50"], ["d", "pending"])

        result = read(library(store=store_with(a=[table])), sort_by="Net worth")

        assert result.items[0]["sorted_as"] == "text"

    def test_a_column_of_words_sorts_as_text(self):
        table = invoice(["lamp", "1"], ["Chair", "2"], ["", "3"], ["3 desks", "4"])

        result = read(library(store=store_with(a=[table])), sort_by="Item")

        assert [row[0] for row in rows_of(result)] == ["3 desks", "Chair", "lamp", ""]
        assert result.items[0]["sorted_as"] == "text"

    def test_columns_and_one_document_can_be_chosen(self):
        store = store_with(a=[invoice(["Chair", "1"])], b=[invoice(["Desk", "3"])])

        result = read(library(store=store), columns=["NET WORTH"], document_id="b")

        assert (rows_of(result), result.items[0]["rows_total"]) == ([["3"]], 1)
        assert result.items[0]["columns"] == ["Net worth"]

    def test_an_offset_after_the_last_row_returns_no_rows(self):
        result = read(library(store=store_with(a=[invoice(["Chair", "1"])])), offset=5)

        assert (rows_of(result), next_offset(result)) == ([], None)


class TestUnknownNames:
    def test_a_hidden_and_a_missing_document_get_the_same_answer(self):
        store = FakeTableStore()
        store.put("mine", invoice(["Chair", "1"]), users=(CALLER,))
        store.put("theirs", invoice(["Desk", "9"]), users=("bob",))
        tables = library(store=store, resolver=FakeResolver(derivative(protected=True)))

        hidden, missing = read(tables, document_id="theirs"), read(tables, document_id="nothing")

        assert hidden == missing == TableResult(notes=("table_not_found",))

    def test_an_unknown_layout_and_an_unknown_column_return_no_rows(self):
        tables = library(store=store_with(a=[invoice(["Chair", "1"])]))
        document = LibraryDocument(set_id="set-1", document_id="a", revision="content:h1")
        unknown_column = TableResult(
            items=({"columns": HEADER},), notes=("column_not_found",), documents=frozenset({document})
        )

        assert read(tables, table_id="t-none") == TableResult(notes=("table_not_found",))
        assert calculate(tables, "sum", table_id="t-none") == TableResult(notes=("table_not_found",))
        assert read(tables, columns=["Item", "Price"]) == unknown_column
        assert read(tables, sort_by="Price") == unknown_column
        assert calculate(tables, "sum", column="Price") == unknown_column


class TestCalculations:
    @pytest.mark.parametrize(
        ("operation", "value"),
        [("sum", "33492.00"), ("average", "16746.0000"), ("minimum", "998.00"), ("maximum", "32494.00")],
    )
    def test_a_decimal_comma_and_grouped_digits_are_exact(self, operation, value):
        store = store_with(a=[invoice(["Table", "32 494,00"])], b=[invoice(["Chair", "998,00"])])

        assert values_of(calculate(library(store=store), operation)) == {"": value}

    @pytest.mark.parametrize("operation", ["sum", "average", "minimum", "maximum"])
    def test_every_result_warns_that_other_tables_can_repeat_the_amounts(self, operation):
        tables = library(store=store_with(a=[invoice(["Chair", "1"])]))

        assert calculate(tables, operation).notes == (library_tables.REPEAT_NOTE,)

    def test_each_unit_has_its_own_result(self):
        table = invoice(["a", "$ 10.00"], ["b", "$ 5.50"], ["c", "€ 7.00"])

        assert values_of(calculate(library(store=store_with(a=[table])), "sum")) == {"$": "15.50", "€": "7.00"}

    @pytest.mark.parametrize(
        ("values", "total"),
        [
            (["99999999999999999999999999.99", "0.01"], "100000000000000000000000000.00"),
            (["-12345678901234567890123456.78"], "-12345678901234567890123456.78"),
            (
                ["9999999999999999999999999999", "0.0000000000000000000000001"],
                "9999999999999999999999999999.0000000000000000000000001",
            ),
        ],
    )
    def test_a_sum_of_long_numbers_is_not_rounded(self, values, total):
        table = invoice(*(["a", value] for value in values))

        result = calculate(library(store=store_with(a=[table])), "sum")

        assert (values_of(result), result.reasons) == ({"": total}, ())

    def test_a_number_too_long_to_be_exact_is_reported_and_not_used(self):
        table = invoice(["a", "1" + "0" * 40], ["b", "1"])

        result = calculate(library(store=store_with(a=[table])), "sum")

        assert (values_of(result), result.reasons) == ({"": "1"}, ("source_unavailable",))

    def test_an_average_of_small_numbers_does_not_become_zero(self):
        table = invoice(["a", "0.00001"], ["b", "0.00003"])

        assert values_of(calculate(library(store=store_with(a=[table])), "average")) == {"": "0.0000200"}

    def test_the_summary_accounts_for_every_row(self):
        table = invoice(["a", "10.00"], ["b", ""], ["c", "free"], ["d", "2 for 3"], ["Total", "10.00"])

        result = calculate(library(store=store_with(a=[table])), "sum")

        assert result.items[0] == {
            "operation": "sum",
            "column": "Net worth",
            "rows_used": 1,
            "rows_without_number": 2,
            "unreadable_numbers": 1,
            "unreadable_examples": ["2 for 3"],
            "total_rows_left_out": 1,
        }
        assert (values_of(result), result.reasons) == ({"": "10.00"}, ("source_unavailable",))

    def test_an_ambiguous_number_is_reported_and_not_guessed(self):
        result = calculate(library(store=store_with(a=[invoice(["a", "1,234"])])), "maximum")

        assert (values_of(result), result.items[0]["unreadable_examples"]) == ({}, ["1,234"])
        assert result.reasons == ("source_unavailable",)

    def test_every_row_that_holds_the_maximum_is_returned_with_its_document(self):
        store = store_with(a=[invoice(["Table", "9"], ["Cup", "1"])], b=[invoice(["Desk", "9.0"])])

        result = calculate(library(store=store), "maximum")

        assert result.items[1]["tied_rows"] == 2
        assert [(item["document_id"], item["row"]["Item"]) for item in result.items[2:]] == [
            ("a", "Table"),
            ("b", "Desk"),
        ]

    def test_ties_over_the_cap_are_counted(self, monkeypatch):
        monkeypatch.setattr(library_tables, "MAX_TIED_ROWS", 1)
        table = invoice(["a", "9"], ["b", "9"], ["c", "9"])

        result = calculate(library(store=store_with(a=[table])), "minimum")

        assert (result.items[1]["tied_rows"], len(result.items[2:])) == (3, 1)

    def test_one_document_can_be_calculated(self):
        store = store_with(a=[invoice(["Chair", "1"])], b=[invoice(["Desk", "3"], ["Lamp", "4"])])

        assert values_of(calculate(library(store=store), "sum", document_id="b")) == {"": "7"}


class TestAccessAndCoverage:
    def test_the_maximum_comes_from_the_callers_own_documents(self):
        store = FakeTableStore()
        store.put("mine", invoice(["Chair", "10"]), users=(CALLER,))
        store.put("theirs", invoice(["Yacht", "999"]), users=("bob",))
        tables = library(store=store, resolver=FakeResolver(derivative(protected=True)))

        result = calculate(tables, "maximum")

        assert (values_of(result), result.reasons) == ({"": "10"}, ())
        assert "theirs" not in json.dumps(result.items) and "Yacht" not in json.dumps(result.items)
        assert layouts(tables)[0]["documents"] == 1

    def test_a_document_revoked_between_two_calls_is_gone_from_the_second(self):
        store = FakeTableStore()
        store.put("a", invoice(["Chair", "1"]), users=(CALLER,))
        store.put("b", invoice(["Desk", "2"]), users=(CALLER,))
        tables = library(store=store, resolver=FakeResolver(derivative(protected=True)))
        table_id = layout_id(tables)

        store.sets["set-1"]["b"].users = ("bob",)

        assert rows_of(read(tables, table_id=table_id)) == [["Chair", "1"]]

    @pytest.mark.parametrize("change", [{"doc_hash": "h2"}, {"users": ("bob",)}])
    def test_a_document_changed_during_a_call_is_discarded_and_reported(self, change):
        store = FakeTableStore()
        store.put("a", invoice(["Chair", "1"]), users=(CALLER,))
        store.put("b", invoice(["Desk", "2"]), users=(CALLER,))
        tables = library(store=store, resolver=FakeResolver(derivative(protected=True)))
        table_id = layout_id(tables)

        def replace_document() -> None:
            for name, value in change.items():
                setattr(store.sets["set-1"]["b"], name, value)

        store.before_tables = replace_document
        result = read(tables, table_id=table_id)

        assert (rows_of(result), result.reasons) == ([["Chair", "1"]], ("source_unavailable",))

    @pytest.mark.parametrize("damage", ["no structure", "malformed cell", "no revision"])
    def test_an_unreadable_document_is_reported_and_the_others_are_used(self, damage):
        store = store_with(a=[invoice(["Chair", "1"])])
        broken = {"cells": [{"text": "x"}]} if damage == "malformed cell" else invoice(["Desk", "2"])
        store.put("b", broken, structured=damage != "no structure", revision=None if damage == "no revision" else "h1")

        result = calculate(library(store=store), "sum")

        assert (values_of(result), result.reasons) == ({"": "1"}, ("source_unavailable",))

    def test_a_document_with_two_revisions_is_not_read(self):
        store = store_with(a=[invoice(["Chair", "1"])], b=[invoice(["Desk", "2"])])
        store.put("b", invoice(["Desk", "3"]), set_id="set-2", revision="h2")
        resolver = FakeResolver(derivative(set_id="set-1"), derivative(set_id="set-2"))

        tables = library(store=store, resolver=resolver)

        assert rows_of(read(tables)) == [["Chair", "1"]]
        assert read(tables).reasons == ("source_unavailable",)
        assert read(tables, document_id="a").reasons == ()

    def test_a_set_that_cannot_be_read_makes_the_result_incomplete(self):
        store = store_with(a=[invoice(["Chair", "1"])])
        store.put("b", invoice(["Desk", "2"]), set_id="set-2")
        store.failing_sets.add("set-2")
        resolver = FakeResolver(derivative(set_id="set-1"), derivative(set_id="set-2"))

        result = read(library(store=store, resolver=resolver))

        assert (rows_of(result), result.reasons) == ([["Chair", "1"]], ("unavailable",))

    def test_a_deadline_during_the_read_gives_no_value(self):
        store = store_with(a=[invoice(["Chair", "1"])])
        tables = library(store=store)
        table_id = layout_id(tables)
        deadline = CallDeadline.start()
        store.before_tables = lambda: expire_now(deadline=deadline)

        assert calculate(tables, "sum", table_id=table_id, deadline=deadline) == TableResult(reasons=("deadline",))
        assert tables.list_layouts(deadline=deadline) == TableResult(reasons=("deadline",))

    def test_a_library_over_the_bound_gives_no_rows(self, monkeypatch):
        store = store_with(a=[invoice(["Chair", "1"])], b=[invoice(["Desk", "2"])])
        tables = library(store=store)
        table_id = layout_id(tables)
        monkeypatch.setattr(library_population, "MAX_POPULATION_DOCUMENTS", 1)

        assert read(tables, table_id=table_id) == TableResult(reasons=("candidate_limit",))


class TestSourcesHold:
    @staticmethod
    def _after_read(change) -> bool:
        store = store_with(a=[invoice(["Chair", "1"])], prose=[])
        tables = library(store=store)
        tables.record_delivery(result=read(tables))
        change(store)
        return tables.sources_hold(deadline=CallDeadline.start())

    def test_an_added_document_and_a_change_of_an_unused_one_do_not_matter(self):
        assert self._after_read(lambda store: store.put("new", invoice(["Desk", "2"])))
        assert self._after_read(lambda store: store.put("prose", revision="h2"))

    def test_a_removed_or_replaced_document_or_an_unreadable_set_does_not_hold(self):
        assert not self._after_read(lambda store: store.sets["set-1"].pop("a"))
        assert not self._after_read(lambda store: store.put("a", invoice(["Chair", "1"]), revision="h2"))
        assert not self._after_read(lambda store: store.broken_sets.add("set-1"))

    def test_the_same_revision_in_another_set_does_not_stand_in_for_a_revoked_document(self):
        store = FakeTableStore()
        store.put("a", invoice(["Chair", "1"]), set_id="set-1", users=(CALLER,))
        store.put("a", invoice(["Chair", "2"]), set_id="set-2", users=(CALLER,))
        sets = [derivative(set_id=set_id, protected=True) for set_id in ("set-1", "set-2")]
        tables = library(store=store, resolver=FakeResolver(*sets))
        tables.record_delivery(result=read(tables))

        store.sets["set-1"]["a"].users = ("bob",)

        assert not tables.sources_hold(deadline=CallDeadline.start())

    def test_a_copy_added_to_another_set_does_not_matter_but_another_revision_does(self):
        store = FakeTableStore()
        store.sets["set-1"] = {}
        store.put("a", invoice(["Chair", "1"]), set_id="set-2")
        sets = [derivative(set_id=set_id) for set_id in ("set-1", "set-2")]
        tables = library(store=store, resolver=FakeResolver(*sets))
        tables.record_delivery(result=read(tables))

        store.put("a", invoice(["Chair", "1"]), set_id="set-1")
        assert tables.sources_hold(deadline=CallDeadline.start())

        store.put("a", invoice(["Chair", "1"]), set_id="set-1", revision="h2")
        assert not tables.sources_hold(deadline=CallDeadline.start())

    def test_only_a_delivered_result_leaves_evidence(self):
        tables = library(store=store_with(a=[invoice(["Chair", "1"])], prose=[]))
        result = read(tables)

        assert not tables.has_evidence
        tables.record_delivery(result=result)
        assert tables.has_evidence


class TestChosenRows:
    @pytest.fixture
    def store(self) -> FakeTableStore:
        return store_with(
            a=[invoice(["Shoes", "10,00"], ["Lamp", "20,00"], ["Total", "30,00"])], b=[invoice(["Boots", "30,50"])]
        )

    def test_only_the_chosen_rows_are_added_each_once(self, store):
        tables = library(store=store)
        ids = ids_by_name(read(tables))

        result = calculate(tables, "sum", row_ids=[ids["Shoes"], ids["Boots"], ids["Shoes"]])

        assert values_of(result) == {"": "40.50"}
        assert (result.items[0]["rows_used"], result.reasons) == (2, ())

    def test_a_chosen_total_row_is_still_left_out(self, store):
        tables = library(store=store)
        ids = ids_by_name(read(tables))

        result = calculate(tables, "sum", row_ids=[ids["Shoes"], ids["Total"]])

        assert values_of(result) == {"": "10.00"}
        assert result.items[0]["total_rows_left_out"] == 1

    def test_an_unknown_row_gives_no_value(self, store):
        tables = library(store=store)
        ids = ids_by_name(read(tables))

        result = calculate(tables, "sum", row_ids=[ids["Shoes"], "none"])

        assert (result.items, result.notes) == (({"row_ids_not_found": ["none"]},), ("row_not_found",))

    def test_a_row_of_a_document_that_changed_since_it_was_read_gives_no_value(self, store):
        tables = library(store=store)
        ids = ids_by_name(read(tables))
        store.put("a", invoice(["Shoes", "99,00"], ["Lamp", "20,00"]), revision="h2")

        result = calculate(tables, "sum", row_ids=[ids["Shoes"], ids["Boots"]])

        assert result.items == ({"row_ids_not_found": [ids["Shoes"]]},)

    def test_a_row_outside_the_table_or_the_document_of_the_call_gives_no_value(self, store):
        store.put("c", grid(header=["Item", "Price"], rows=[["Hat", "5"]]))
        tables = library(store=store)
        ids = ids_by_name(read(tables))
        other_table = next(layout["table_id"] for layout in layouts(tables) if "Price" in layout["columns"])

        from_other_table = calculate(tables, "sum", column="Price", table_id=other_table, row_ids=[ids["Shoes"]])
        from_other_document = calculate(tables, "sum", document_id="b", row_ids=[ids["Shoes"]])

        assert from_other_table.notes == from_other_document.notes == ("row_not_found",)

    def test_an_id_that_two_rows_share_gives_no_value(self, store, monkeypatch):
        monkeypatch.setattr(library_tables._Row, "row_id", property(lambda row: row.cells[0][0]))
        store.put("c", invoice(["Socks", "9000,00"]))

        result = calculate(library(store=store), "sum", row_ids=["S", "missing"])

        assert result.items == ({"row_ids_not_found": ["S", "missing"]},)

    def test_a_document_added_since_does_not_change_which_rows_are_meant(self, store):
        tables = library(store=store)
        ids = ids_by_name(read(tables))
        store.put("0-first", invoice(["Hat", "500,00"]))

        assert values_of(calculate(tables, "sum", row_ids=[ids["Shoes"], ids["Lamp"]])) == {"": "30.00"}


def test_pages_do_not_overlap():
    tables = library(store=store_with(a=[invoice(*([f"i{row}", "1"] for row in range(250)))]))
    table_id = layout_id(tables)

    offsets = [0]
    while (following := next_offset(read(tables, table_id=table_id, offset=offsets[-1]))) is not None:
        offsets.append(following)

    assert offsets == [0, 100, 200]
    assert all(later > earlier for earlier, later in pairwise(offsets))
