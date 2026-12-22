# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The five output columns have the shared Arrow types for empty, populated, failed and concatenated batches."""

import pyarrow as pa

from docpipe.core.operators.graph.domain.arrow_schema import KG_COLUMN_TYPES
from tests.unit.operators.extract.kg import prompt_examples as examples
from tests.unit.operators.extract.kg.fakes import (
    ScriptedPort,
    decide_names,
    lease_row,
    make_operator,
    none_for_every_chunk,
)


def transform(table: pa.Table, **handlers) -> pa.Table:
    handlers.setdefault("extraction", none_for_every_chunk)
    return make_operator(ScriptedPort(**handlers)).transform(table)[0][0]


def populated() -> pa.Table:
    port = ScriptedPort(
        extraction=lambda user: examples.LEASE_ANSWER,
        admission=decide_names(Lessor="DROP|label", Lessee="DROP|label"),
        card=lambda user: examples.CARD_ANSWER,
    )
    return make_operator(port).transform(pa.Table.from_pylist([lease_row()]))[0][0]


def assert_typed(table: pa.Table) -> None:
    for name, expected in KG_COLUMN_TYPES.items():
        assert table.schema.field(name).type == expected, name


class TestTypes:
    def test_a_populated_table_has_the_shared_types(self):
        assert_typed(populated())

    def test_an_empty_table_keeps_the_columns_and_their_types(self):
        empty = pa.Table.from_pylist([lease_row()]).slice(0, 0)

        assert_typed(transform(empty))
        assert transform(empty).num_rows == 0

    def test_a_document_with_nothing_found_has_empty_lists_and_a_null_card(self):
        table = transform(pa.Table.from_pylist([lease_row()]))

        row = table.to_pylist()[0]
        assert_typed(table)
        assert (row["kg_entities"], row["kg_facts"], row["kg_aliases"]) == ([], [], [])
        assert row["kg_document_card"] is None
        assert [outcome["status"] for outcome in row["kg_chunk_status"]] == ["empty", "empty"]

    def test_an_all_failed_document_has_typed_failed_outcomes(self):
        table = transform(pa.Table.from_pylist([lease_row()]), extraction=lambda user: "garbage")

        assert_typed(table)
        outcomes = table.to_pylist()[0]["kg_chunk_status"]
        assert [outcome["status"] for outcome in outcomes] == ["failed", "failed"]
        assert all(outcome["reason"] for outcome in outcomes)

    def test_a_row_without_readable_chunks_has_one_failed_outcome_without_a_chunk_number(self):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = None

        outcomes = transform(pa.Table.from_pylist([row])).to_pylist()[0]["kg_chunk_status"]

        assert [(o["chunk_sequence_number"], o["status"]) for o in outcomes] == [(None, "failed")]

    def test_outputs_of_different_batches_concatenate_without_conversion(self):
        first = populated()
        second = transform(pa.Table.from_pylist([lease_row(document_id="other")]))

        joined = pa.concat_tables([first, second])

        assert joined.num_rows == 2
        assert_typed(joined)


class TestColumns:
    def test_stale_kg_columns_are_replaced_not_duplicated(self):
        table = populated()

        again = transform(table)

        assert again.column_names.count("kg_facts") == 1
        assert again.to_pylist()[0]["kg_facts"] == []

    def test_the_input_columns_keep_their_names_and_order(self):
        table = pa.Table.from_pylist([lease_row(allowed_users=["a"])])

        out = transform(table)

        assert out.column_names[: table.num_columns] == table.column_names
        assert out.column_names[table.num_columns :] == list(KG_COLUMN_TYPES)
