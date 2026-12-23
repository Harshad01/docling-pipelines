# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Asserted numbers and dates are checked by normalized value against each quote, without a model."""

import pytest

from docpipe.core.operators.extract.kg.application.value_checks import (
    NOT_IN_QUOTE,
    PASSED,
    UNCHECKABLE,
    Assertion,
    check_values,
    find_numbers,
    flag_reasons,
)


def _results(asserted: str, quote: str) -> list[str]:
    checks = check_values(assertions=[Assertion("statement", asserted)], quote=quote, evidence_index=0)
    return [check.result for check in checks]


@pytest.mark.parametrize(
    ("asserted", "quote", "expected"),
    [
        ("409", "The fee is 408.66 EUR", NOT_IN_QUOTE),
        ("408.66", "The fee is 408,66", PASSED),
        ("-5", "a loss of 5", NOT_IN_QUOTE),
        ("-12345678901234567890123456781", "-12345678901234567890123456782", NOT_IN_QUOTE),
        ("-12345678901234567890123456781", "-12345678901234567890123456781", PASSED),
        ("1,234", "1.234", PASSED),  # ambiguous separator keeps both readings
        ("1234", "1,234", PASSED),
        ("1.234,56", "1,234.56", PASSED),
        ("1.2.3", "1.2.3", UNCHECKABLE),
        ("12", "no number here", NOT_IN_QUOTE),
        ("Model M08 2024", "Model M08 2024", PASSED),
    ],
)
def test_numbers_compare_by_exact_decimal_value(asserted, quote, expected):
    assert _results(asserted, quote) == [expected]


@pytest.mark.parametrize(
    ("asserted", "quote", "expected"),
    [
        ("8", "invoice 0008", NOT_IN_QUOTE),
        ("0123456789", "account 0123456789", PASSED),
        ("0123456789", "account 123456789", NOT_IN_QUOTE),
    ],
)
def test_leading_zero_integers_compare_as_exact_digits(asserted, quote, expected):
    assert _results(asserted, quote) == [expected]


@pytest.mark.parametrize(
    ("asserted", "quote", "expected"),
    [
        ("1610004", "Rs. 16,10,004", PASSED),
        ("1,00,000", "1,00,000", PASSED),
        ("500", "Rs.500/-", PASSED),
        ("2000000", "worth $2M", UNCHECKABLE),
        ("EUR 1,200", "EUR 1,200 per month", PASSED),
        ("USD 50", "EUR 50", NOT_IN_QUOTE),
        ("5 kg", "5 g", NOT_IN_QUOTE),
        ("5 kg", "5", UNCHECKABLE),
        ("5 kg", "5 kg", PASSED),
        ("VAT 10%", "VAT [%] = 10%", PASSED),
        ("5399 and more", "Tax Id: 5399\nIBAN", PASSED),
        ("5 pcs", "5 box", NOT_IN_QUOTE),
        ("5 PSI", "PSI 5", PASSED),
        ("5 dB", "USD 5", UNCHECKABLE),
        ("quantity 3,00", "3., Qty = 1,00", NOT_IN_QUOTE),
        ("item 3", "3., Qty = 1,00", PASSED),
        ("EUR 50", "50", UNCHECKABLE),
        ("12", "12%", PASSED),
        ("12 in total", "12 pieces in total", PASSED),
        ("5 kg", "5 units are ordered. The label kg is printed separately.", UNCHECKABLE),
        ("5 kg", "The order contains 5 packages weighing 20 kg.", UNCHECKABLE),
        ("5 kg", "The order contains 5 packages with the mass listed elsewhere in kg.", UNCHECKABLE),
        ("5", "The order was worth 5 million.", UNCHECKABLE),
        ("5", "5 million units, and 5 spares", PASSED),
    ],
)
def test_currency_unit_and_regional_formats(asserted, quote, expected):
    assert _results(asserted, quote) == [expected]


@pytest.mark.parametrize(
    ("asserted", "quote", "expected"),
    [
        ("6 Aug 2024", "dated 06.08.2024", PASSED),
        ("2024-08-06", "6 August 2024", PASSED),
        ("Aug 6, 2024", "6th of Aug 2024 and 06/08/2024", PASSED),
        ("6 Aug 2024", "signed in 2024", NOT_IN_QUOTE),
        ("August 2024", "6 Aug 2024", PASSED),
        ("6 Aug 2024", "August 2024", NOT_IN_QUOTE),
        ("31 Feb 2024", "31 Feb 2024", UNCHECKABLE),
        ("6 Aug 2024", "7 Aug 2024", NOT_IN_QUOTE),
        ("6 juin 2024", "6 juin 2024", UNCHECKABLE),
        ("6 de agosto de 2024", "6 de junio de 2024", UNCHECKABLE),
        ("6 d'agost de 2024", "6 d'agost de 2024", UNCHECKABLE),
        ("La livraison est prévue en août 2024.", "La livraison est prévue en juin 2024.", UNCHECKABLE),
        ("agosto 6, 2024", "junio 6, 2024", UNCHECKABLE),
        ("entrega en agosto de 2024", "entrega en junio de 2024", UNCHECKABLE),
        ("outubro de 2024", "dezembro de 2024", UNCHECKABLE),
        ("agosto del 2024", "junio del 2024", UNCHECKABLE),
        ("agosto of 2024", "junio of 2024", UNCHECKABLE),
    ],
)
def test_dates_compare_at_their_stated_precision(asserted, quote, expected):
    assert _results(asserted, quote) == [expected]


def test_a_count_and_a_year_in_one_phrase_are_two_numbers_not_an_unsupported_date():
    assert _results("12 monthly payments in 2025", "12 monthly payments in 2025") == [PASSED, PASSED]


def test_an_unsupported_month_word_is_not_certified_by_its_digits():
    assertions = [Assertion("statement", "Signed on 6 ao\u00fbt 2024.")]

    checks = check_values(assertions=assertions, quote="Signed on 6 juin 2024.", evidence_index=0)

    assert [(check.kind, check.result) for check in checks] == [("date", UNCHECKABLE)]
    assert flag_reasons(checks=checks) == [UNCHECKABLE]


def test_a_date_is_one_value_not_three_numbers():
    checks = check_values(assertions=[Assertion("time", "from 1 May 2025")], quote="from 1 May 2025", evidence_index=0)

    assert [(check.kind, check.result) for check in checks] == [("date", PASSED)]


def test_fact_without_numbers_or_dates_needs_no_match():
    assert _results("Acme Corp leases a unit.", "anything at all") == []


def test_values_are_not_borrowed_across_quotes():
    assertions = [Assertion("statement", "TenantCo may not sublet Unit 12.")]

    own = check_values(assertions=assertions, quote="The Lessee may not sublet the unit.", evidence_index=0)
    other = check_values(assertions=assertions, quote="Unit 12 is on the second floor.", evidence_index=1)

    assert flag_reasons(checks=own) == [NOT_IN_QUOTE]
    assert flag_reasons(checks=other) == []
    assert own[0].evidence_index == 0
    assert other[0].evidence_index == 1


def test_diagnostic_keeps_the_asserted_text_and_candidates():
    check = check_values(assertions=[Assertion("literals.rent", "408,66")], quote="408.66", evidence_index=2)[0]

    assert check.as_diagnostic() == {
        "kind": "number",
        "field": "literals.rent",
        "asserted_literal": "408,66",
        "candidates": ["408.66"],
        "evidence_index": 2,
        "result": PASSED,
    }


def test_flag_reasons_list_each_failure_once():
    assertions = [Assertion("statement", "5 and 6 and 2000000"), Assertion("time", "31 Feb 2024")]

    checks = check_values(assertions=assertions, quote="7 and $2M", evidence_index=0)

    assert flag_reasons(checks=checks) == [UNCHECKABLE]
    assert find_numbers(text="no digits") == []
