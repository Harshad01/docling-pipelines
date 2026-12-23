# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for reading numbers and units from table text."""

from decimal import Decimal

import pytest

from docpipe.core.retrieval.application.table_numbers import decimal_mark, read_quantity


@pytest.mark.parametrize(
    ("text", "value", "unit"),
    [
        ("7", "7", ""),
        ("32 494,00", "32494.00", ""),
        ("32\u00a0494,00", "32494.00", ""),
        ("1.234,50", "1234.50", ""),
        ("1,234.50", "1234.50", ""),
        ("1'234.50", "1234.50", ""),
        ("1.234.567", "1234567", ""),
        ("1 234", "1234", ""),
        ("0,500", "0.500", ""),
        (".5", "0.5", ""),
        ("$ 32 494,00", "32494.00", "$"),
        ("7.00 €", "7.00", "€"),
        ("US$5.50", "5.50", "US$"),
        ("EUR 10.00", "10.00", "EUR"),
        ("10%", "10", "%"),
        ("12.5 kg", "12.5", "kg"),
        ("-5.25", "-5.25", ""),
        ("$ -5.25", "-5.25", "$"),
        ("\u22125.25", "-5.25", ""),
        ("(123.45)", "-123.45", ""),
    ],
)
def test_an_unambiguous_number_is_read_exactly_with_its_unit(text, value, unit):
    quantity = read_quantity(text=text, mark=None)

    assert quantity is not None
    assert (quantity.value, quantity.unit) == (Decimal(value), unit)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "n/a",
        "abc",
        "12.05.2024",
        "2024-05-12",
        "1 23",
        "12,34,56",
        "(5.25",
        "5.25)",
        "3 x 4",
        "1,234",
        "1" * 29,
        "1" + " " * 70 + "1",
    ],
)
def test_text_that_is_no_number_or_has_two_meanings_is_not_read(text):
    assert read_quantity(text=text, mark=None) is None


@pytest.mark.parametrize(("mark", "value"), [(".", "1234"), (",", "1.234")])
def test_the_format_of_the_table_settles_an_ambiguous_number(mark, value):
    quantity = read_quantity(text="1,234", mark=mark)

    assert quantity is not None
    assert quantity.value == Decimal(value)


@pytest.mark.parametrize(
    ("texts", "mark"),
    [
        (["1,234", "10.50"], "."),
        (["1.234", "10,50"], ","),
        (["1,234", "Chair", "7"], None),
        (["10.50", "10,50"], None),
        (["1,234", "(1.25"], None),
        (["1,234", "+-1.25"], None),
        ([], None),
    ],
)
def test_the_decimal_mark_comes_from_unambiguous_numbers_only(texts, mark):
    assert decimal_mark(texts=texts) == mark
