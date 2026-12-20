# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Facts that code proposes from native tables and checkboxes, quoted from the chunk that holds their text."""

import json

from docpipe.core.operators.extract.kg.application.document_structure import Checkbox, DocumentStructure, TableInfo
from docpipe.core.operators.extract.kg.application.structure_source import propose_structure
from docpipe.core.operators.extract.kg.application.table_shape import TableShapes
from tests.unit.operators.extract.kg.rows import recorded_row, text_row, to_document


class FakeStructure(DocumentStructure):
    """The two lookups the structure source makes, for tables written by hand."""

    def __init__(self, table_list: list[TableInfo]) -> None:
        super().__init__(chunks=(), document=None)
        self._table_list = table_list

    def tables(self) -> list[TableInfo]:
        return self._table_list

    def checkboxes(self) -> list[Checkbox]:
        return []


def cell(row: int, col: int, text: str, **extra) -> dict:
    base = {
        "start_row": row,
        "start_col": col,
        "end_row": row + 1,
        "end_col": col + 1,
        "text": text,
        "column_header": False,
        "row_header": False,
        "row_section": False,
        "column_header_path": [],
        "row_header_path": [],
        "section": None,
    }
    return base | extra


def hand_table(rows: list[list[str]], *, chunks=(0,), headed=True) -> TableInfo:
    cells = tuple(
        cell(r, c, text, column_header=headed and r == 0) for r, line in enumerate(rows) for c, text in enumerate(line)
    )
    return TableInfo(ref="#/tables/0", owner_chunk=chunks[0], num_rows=len(rows), cells=cells, chunks=tuple(chunks))


def propose(texts: list[str], table: TableInfo, shape: str):
    document = to_document(row=text_row(texts=texts))
    shapes = TableShapes(verdicts={table.ref: shape})
    return propose_structure(document=document, structure=FakeStructure([table]), shapes=shapes), document


class TestRecordedInvoice:
    def result(self, shape="headed"):
        document = to_document(row=recorded_row(name="invoice.pdf"))
        structure = DocumentStructure.load(document=document)
        shapes = TableShapes(verdicts={table.ref: shape for table in structure.tables()})
        return propose_structure(document=document, structure=structure, shapes=shapes), document

    def test_every_row_is_one_fact_quoting_one_contiguous_span_of_its_chunk(self):
        result, document = self.result()

        rows = [fact for fact in result.proposals.facts if fact.predicate == "table row"]
        assert [fact.statement for fact in rows] == [
            "Consulting, 10, 120.00, 1200.00",
            "Support plan, 1, 300.00, 300.00",
            "Total, 1500.00",
        ]
        chunk = document.chunks[1]
        for fact in rows:
            evidence = fact.evidence
            assert chunk.text[evidence.quote_start : evidence.quote_end] == evidence.quote
            assert fact.chunk_sequence_number == 1 and fact.source == "structure"

    def test_the_row_values_are_keyed_by_their_column_header_and_empty_cells_are_left_out(self):
        result, _ = self.result()

        total = next(fact for fact in result.proposals.facts if fact.statement.startswith("Total"))

        assert total.literals == (("Item", "Total"), ("Amount", "1500.00"))

    def test_source_refs_hold_the_table_and_a_json_locator_per_cell(self):
        result, _ = self.result()

        refs = result.proposals.facts[0].evidence.source_refs

        assert refs[0] == "#/tables/0"
        assert [json.loads(ref) for ref in refs[1:]] == [
            {"table_ref": "#/tables/0", "row": 1, "col": col} for col in range(4)
        ]

    def test_an_uncertain_table_makes_no_structure_fact(self):
        result, _ = self.result(shape="uncertain")

        assert [fact.predicate for fact in result.proposals.facts] == ["checkbox option"] * 2

    def test_checkboxes_state_their_own_option_and_state_only(self):
        result, _document = self.result()

        boxes = [fact for fact in result.proposals.facts if fact.predicate == "checkbox option"]

        assert [(fact.statement, fact.roles, fact.literals) for fact in boxes] == [
            ("option Paid: selected", (), ()),
            ("option Overdue: unselected", (), ()),
        ]
        assert [fact.evidence.quote for fact in boxes] == ["Paid", "Overdue"]
        assert [fact.evidence.source_refs for fact in boxes] == [("#/texts/9",), ("#/texts/10",)]
        assert all(fact.evidence.located and fact.chunk_sequence_number == 2 for fact in boxes)


class TestRowSpans:
    def test_identical_rows_take_successive_spans_and_never_the_same_one(self):
        table = hand_table([["Item", "Qty"], ["Pump", "5"], ["Pump", "5"]])

        result, _ = propose(["Pump 5 Pump 5"], table, "headed")

        spans = [(fact.evidence.quote_start, fact.evidence.quote_end) for fact in result.proposals.facts]
        assert spans == [(0, 6), (7, 13)]

    def test_one_span_for_two_identical_rows_cannot_prove_either_row(self):
        table = hand_table([["Item", "Qty"], ["Pump", "5"], ["Pump", "5"]])

        result, _ = propose(["Pump 5"], table, "headed")

        assert result.proposals.facts == []
        assert result.ambiguous_rows == 2

    def test_a_row_with_two_plausible_spans_emits_nothing_and_is_counted(self):
        table = hand_table([["Item", "Qty"], ["Pump", "5"]])

        result, _ = propose(["Pump 5. Later prose: Pump 5."], table, "headed")

        assert result.proposals.facts == []
        assert result.ambiguous_rows == 1

    def test_a_row_is_never_quoted_through_the_next_row(self):
        table = hand_table([["Item", "Qty"], ["Pump", "5"], ["Valve", "5"]])

        result, _ = propose(["Pump 9 Valve 5"], table, "headed")

        rows = [fact for fact in result.proposals.facts if fact.predicate == "table row"]
        assert [fact.evidence.quote for fact in rows] == ["Valve 5"]
        assert all(
            "Pump" not in fact.evidence.quote or fact.evidence.quote == "Pump" for fact in result.proposals.facts
        )

    def test_a_fallback_cell_is_searched_after_the_previous_row_and_never_in_it(self):
        table = hand_table([["Item", "Qty"], ["Pump", "5"], ["Pump", "6"]])
        text = "Pump 5. 6 of Pump."

        result, _ = propose([text], table, "headed")

        second_row = [fact for fact in result.proposals.facts if fact.predicate != "table row"]
        assert [(fact.statement, fact.evidence.quote_start) for fact in second_row] == [
            ("Pump", text.rindex("Pump")),
            ("6", text.index("6")),
        ]

    def test_a_fallback_cell_that_occurs_twice_is_withheld_and_counted(self):
        table = hand_table([["Item", "Qty"], ["Pump", "5"]])

        result, _ = propose(["5 spares, 5 units of Pump"], table, "headed")

        assert [fact.statement for fact in result.proposals.facts] == ["Pump"]
        assert result.ambiguous_rows == 1

    def test_a_standalone_cell_never_starts_inside_another_rows_text(self):
        table = hand_table([["Item", "Qty"], ["Pump", "5"], ["Valve", "5"]])

        result, _ = propose(["Pump 9 Valve 5."], table, "headed")

        assert [(fact.predicate, fact.statement) for fact in result.proposals.facts] == [
            ("Item", "Pump"),
            ("table row", "Valve, 5"),
        ]
        assert result.ambiguous_rows == 1

    def test_a_cell_never_borrows_its_evidence_from_the_next_chunk(self):
        table = hand_table([["Item", "Qty"], ["Pump", "5"], ["Valve", "5"]], chunks=(0, 1))

        result, _ = propose(["Pump 9", "Valve 5"], table, "headed")

        pump_cells = [fact for fact in result.proposals.facts if json.loads(fact.evidence.source_refs[-1])["row"] == 1]
        assert [(fact.statement, fact.chunk_sequence_number) for fact in pump_cells] == [("Pump", 0)]
        assert result.ambiguous_rows == 1

    def test_a_shared_value_cannot_prove_a_cell_when_neither_row_can_be_placed(self):
        table = hand_table([["Item", "Qty"], ["Pump", "5"], ["Valve", "5"]], chunks=(0, 1))

        result, _ = propose(["Pump 9", "5 Valve"], table, "headed")

        assert all(fact.statement != "5" for fact in result.proposals.facts)
        assert result.ambiguous_rows == 2

    def test_a_row_found_in_two_holder_chunks_is_ambiguous_and_withheld(self):
        table = hand_table([["Item", "Qty"], ["Pump", "5"]], chunks=(0, 1))

        result, _ = propose(["Pump 5", "Pump 5"], table, "headed")

        assert result.proposals.facts == []
        assert result.ambiguous_rows == 1

    def test_a_fallback_cell_found_in_two_holder_chunks_is_withheld_and_counted(self):
        table = hand_table([["Item", "Qty"], ["Pump", "5"]], chunks=(0, 1))

        result, _ = propose(["5 spares", "5 units of Pump"], table, "headed")

        assert [fact.statement for fact in result.proposals.facts] == ["Pump"]
        assert result.ambiguous_rows == 1

    def test_a_cell_is_never_found_inside_a_longer_word_or_number(self):
        table = hand_table([["Item", "Qty"], ["Pump", "5"]])

        result, _ = propose(["Pump 15 units, then Pump 5"], table, "headed")

        (fact,) = result.proposals.facts
        assert fact.evidence.quote == "Pump 5"

    def test_cells_out_of_order_fall_back_to_one_fact_per_cell(self):
        table = hand_table([["Item", "Qty"], ["Pump", "5"]])

        result, _ = propose(["5 units of Pump"], table, "headed")

        assert [(fact.statement, fact.evidence.quote) for fact in result.proposals.facts] == [
            ("Pump", "Pump"),
            ("5", "5"),
        ]
        assert [fact.predicate for fact in result.proposals.facts] == ["Item", "Qty"]

    def test_a_cell_missing_from_the_chunk_is_a_flaggable_fact_with_no_span_not_a_silent_drop(self):
        table = hand_table([["Item", "Qty"], ["Pump", "5"]])

        result, _ = propose(["Valve only"], table, "headed")

        assert [fact.evidence.located for fact in result.proposals.facts] == [False, False]

    def test_a_row_of_a_table_that_continues_over_chunks_is_quoted_from_its_own_chunk(self):
        table = hand_table([["Item", "Qty"], ["Pump", "5"], ["Valve", "7"]], chunks=(0, 1))

        result, _ = propose(["Item Qty Pump 5", "Valve 7"], table, "headed")

        assert [(fact.chunk_sequence_number, fact.evidence.quote) for fact in result.proposals.facts] == [
            (0, "Pump 5"),
            (1, "Valve 7"),
        ]


class TestLabelValueTables:
    def test_each_row_states_its_label_as_the_predicate(self):
        table = hand_table([["Invoice number", "4471"], ["Due date", "30 June 2025"]], headed=False)

        result, _ = propose(["Invoice number 4471 Due date 30 June 2025"], table, "label_value")

        assert [(fact.predicate, fact.statement) for fact in result.proposals.facts] == [
            ("Invoice number", "Invoice number: 4471"),
            ("Due date", "Due date: 30 June 2025"),
        ]
        assert result.proposals.facts[1].literals == (("Due date", "30 June 2025"),)

    def test_a_label_without_a_value_states_nothing(self):
        table = hand_table([["Remarks"]], headed=False)

        result, _ = propose(["Remarks"], table, "label_value")

        assert result.proposals.facts == []


class TestSectionsAndRowHeaders:
    def test_a_section_row_is_no_fact_and_names_the_rows_below_it(self):
        cells = (
            cell(0, 0, "Item", column_header=True),
            cell(0, 1, "Qty", column_header=True),
            cell(1, 0, "Hardware", row_section=True),
            cell(2, 0, "Pump", section="Hardware"),
            cell(2, 1, "5", section="Hardware"),
        )
        table = TableInfo(ref="#/tables/0", owner_chunk=0, num_rows=3, cells=cells, chunks=(0,))

        result, _ = propose(["Hardware Pump 5"], table, "headed")

        (fact,) = result.proposals.facts
        assert fact.statement == "Pump, 5"
        assert ("section", "Hardware") in fact.literals

    def test_a_row_header_cell_becomes_a_name_candidate_and_a_role(self):
        cells = (
            cell(0, 0, "Item", column_header=True),
            cell(0, 1, "Qty", column_header=True),
            cell(1, 0, "Acme Corp", row_header=True),
            cell(1, 1, "5"),
        )
        table = TableInfo(ref="#/tables/0", owner_chunk=0, num_rows=2, cells=cells, chunks=(0,))

        result, _ = propose(["Acme Corp 5"], table, "headed")

        (mention,) = result.proposals.mentions
        (fact,) = result.proposals.facts
        assert (mention.name, mention.source, mention.evidence.located) == ("Acme Corp", "structure", True)
        assert fact.roles == (("row header", mention.ref),)


class TestContinuedTable:
    def test_a_continuing_table_uses_the_column_headers_of_its_target(self):
        headed = hand_table([["Item", "Qty"], ["Pump", "5"]])
        headless = TableInfo(
            ref="#/tables/1",
            owner_chunk=1,
            num_rows=1,
            cells=(cell(0, 0, "Valve"), cell(0, 1, "7")),
            chunks=(1,),
        )
        document = to_document(row=text_row(texts=["Item Qty Pump 5", "Valve 7"]))
        shapes = TableShapes(
            verdicts={"#/tables/0": "headed", "#/tables/1": "continues"}, header_of={"#/tables/1": "#/tables/0"}
        )

        result = propose_structure(document=document, structure=FakeStructure([headed, headless]), shapes=shapes)

        assert [fact.literals for fact in result.proposals.facts] == [
            (("Item", "Pump"), ("Qty", "5")),
            (("Item", "Valve"), ("Qty", "7")),
        ]
