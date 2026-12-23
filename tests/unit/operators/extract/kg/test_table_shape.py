# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The bounded table-shape check: batches, unusable answers and continuation across tables."""

from docpipe.core.operators.extract.kg.application.document_structure import TableInfo
from docpipe.core.operators.extract.kg.application.table_shape import classify_tables
from tests.unit.operators.extract.kg.notation import as_json


def table(number: int, rows: list[list[str]] | None = None) -> TableInfo:
    rows = rows or [["Item", "Qty"], ["Pump", "5"]]
    cells = tuple(
        {"start_row": r, "start_col": c, "text": text, "column_header": r == 0}
        for r, row in enumerate(rows)
        for c, text in enumerate(row)
    )
    return TableInfo(ref=f"#/tables/{number}", owner_chunk=0, num_rows=len(rows), cells=cells, chunks=(0,))


class Asker:
    """An `ask` that gives each answer in turn and records the user messages. An exception answer is raised."""

    def __init__(self, answers):
        self.queue = list(answers)
        self.seen: list[str] = []

    def __call__(self, *, system: str, user: str, answer_format: dict) -> str:
        self.seen.append(user)
        answer = self.queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return as_json(kind="table_shape", notation=answer)


def asking(*answers):
    return Asker(answers)


def all_headed(count: int) -> str:
    return "".join(f"SHAPE|t{number}|headed\n" for number in range(1, count + 1)) + "END\n"


class TestBatches:
    def test_twenty_tables_per_call_in_document_order(self):
        tables = [table(number) for number in range(45)]
        ask = asking(all_headed(20), all_headed(20), all_headed(5))

        shapes = classify_tables(tables=tables, ask=ask)

        assert shapes.calls == 3
        assert [message.count("TABLE t") for message in ask.seen] == [20, 20, 5]
        assert list(shapes.verdicts) == [t.ref for t in tables]
        assert set(shapes.verdicts.values()) == {"headed"}

    def test_the_preview_is_bounded_in_rows_columns_and_characters(self):
        wide = [[f"c{column}" for column in range(12)] for _ in range(9)]
        wide[0][0] = "x" * 200
        ask = asking(all_headed(1))

        classify_tables(tables=[table(0, wide)], ask=ask)

        message = ask.seen[0]
        assert "(5 of 9 rows shown)" in message
        assert message.count("row ") == 5
        assert "c8" not in message and "c7" in message
        assert "x" * 61 not in message

    def test_no_tables_make_no_call(self):
        assert classify_tables(tables=[], ask=asking()).calls == 0


class TestUnusableAnswers:
    def test_a_missing_verdict_makes_that_table_uncertain_with_a_warning(self):
        shapes = classify_tables(tables=[table(0), table(1)], ask=asking("SHAPE|t1|headed\nEND\n"))

        assert list(shapes.verdicts.values()) == ["headed", "uncertain"]
        assert shapes.warnings

    def test_a_malformed_answer_makes_the_whole_batch_uncertain_and_asks_no_more(self):
        shapes = classify_tables(tables=[table(0), table(1)], ask=asking("not an answer"))

        assert set(shapes.verdicts.values()) == {"uncertain"}
        assert shapes.calls == 1 and shapes.warnings

    def test_a_provider_error_in_one_batch_leaves_the_other_batches_alone(self):
        tables = [table(number) for number in range(25)]
        ask = asking(TimeoutError("context limit"), all_headed(5))

        shapes = classify_tables(tables=tables, ask=ask)

        verdicts = list(shapes.verdicts.values())
        assert verdicts[:20] == ["uncertain"] * 20 and verdicts[20:] == ["headed"] * 5
        assert shapes.calls == 2
        assert "context limit" not in " ".join(shapes.warnings)


class TestContinuation:
    def test_a_headerless_table_continues_an_earlier_headed_one_in_its_request(self):
        shapes = classify_tables(
            tables=[table(0), table(1)], ask=asking("SHAPE|t1|headed\nSHAPE|t2|continues|t1\nEND\n")
        )

        assert shapes.verdicts["#/tables/1"] == "continues"
        assert shapes.header_of == {"#/tables/1": "#/tables/0"}

    def test_a_target_that_is_not_an_earlier_headed_table_makes_it_uncertain(self):
        answer = "SHAPE|t1|label_value\nSHAPE|t2|continues|t1\nSHAPE|t3|continues|t4\nSHAPE|t4|headed\nEND\n"

        shapes = classify_tables(tables=[table(number) for number in range(4)], ask=asking(answer))

        assert [shapes.verdicts[f"#/tables/{n}"] for n in (1, 2)] == ["uncertain", "uncertain"]
        assert shapes.header_of == {}

    def test_a_predecessor_in_the_previous_batch_stays_uncertain(self):
        tables = [table(number) for number in range(21)]
        ask = asking(all_headed(20), "SHAPE|t1|continues|t20\nEND\n")

        shapes = classify_tables(tables=tables, ask=ask)

        assert shapes.verdicts["#/tables/20"] == "uncertain"
