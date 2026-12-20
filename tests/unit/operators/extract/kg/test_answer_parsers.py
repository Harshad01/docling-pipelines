# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The line grammar of the model answers is parsed strictly: malformed answers never read as empty."""

import pytest

from docpipe.core.operators.extract.kg.application.answer_parsers import (
    SHAPE_CONTINUES,
    SHAPE_HEADED,
    parse_admission,
    parse_card,
    parse_extraction,
    parse_table_shapes,
)
from docpipe.core.operators.extract.kg.application.response_parser import ResponseError

LEASE_ANSWER = """\
ENTITY|e1|4|Acme Corp|company|"This lease is made between Acme Corp ("Lessor") and TenantCo ("Lessee")."
ENTITY|e2|4|Unit 12||"The Lessor leases Unit 12 to the Lessee."
ALIAS|e1|4|Lessor|Acme Corp|"Acme Corp ("Lessor")"
PARTY|e1|4|Lessor|"Acme Corp ("Lessor")"
FACT|f1|4|leases|Acme Corp leases Unit 12.|"The Lessor leases Unit 12 to the Lessee."
ROLE|f1|lessor|e1
DETAIL|f1|rent|EUR 1,200 | per month
DETAIL|f1|rent|EUR 1,300
TIME|f1|from 1 May 2025
NONE|5
END
trailing text is ignored
"""


def test_extraction_answer_maps_every_record_type():
    parsed = parse_extraction(text=LEASE_ANSWER, chunks=[4, 5])

    assert [(e.ref, e.name, e.entity_type) for e in parsed.entities] == [
        ("e1", "Acme Corp", "company"),
        ("e2", "Unit 12", None),
    ]
    assert parsed.entities[0].quote.startswith("This lease")
    assert (parsed.aliases[0].short_name, parsed.aliases[0].full_name) == ("Lessor", "Acme Corp")
    assert (parsed.parties[0].role, parsed.parties[0].chunk) == ("Lessor", 4)
    fact = parsed.facts[0]
    assert (fact.predicate, fact.roles, fact.time) == ("leases", [("lessor", "e1")], "from 1 May 2025")
    assert fact.details == [("rent", "EUR 1,200 | per month"), ("rent", "EUR 1,300")]
    assert parsed.none_chunks == {5}
    assert parsed.unanswered == set()


@pytest.mark.parametrize(
    "text",
    [
        'FACT|f1|4|leases|Acme leases.|"x"\nROLE|f1|lessor|e1',  # truncated: no END
        "Here are the facts:\nEND",  # prose
        "```\nEND\n```",  # code fence
        'FACT|f1|4|leases|"x"\nEND',  # too few fields
        'FACT|f1|9|leases|Acme leases.|"x"\nEND',  # chunk not in the call
        "FACT|f1|4|leases|Acme leases.|x\nEND",  # quote not wrapped
        "ROLE|f9|lessor|e1\nEND",  # detail for an undeclared fact
        'ENTITY|e1|4|Acme||"q"\nENTITY|e1|4|Beta||"q"\nEND',  # one id, two names
        'FACT|f1|4|a|b|"q"\nFACT|f1|4|a|c|"q"\nEND',  # repeated fact id
        "TIME|f1|x\nEND",
    ],
)
def test_malformed_extraction_answers_are_rejected(text):
    with pytest.raises(ResponseError):
        parse_extraction(text=text, chunks=[4])


def test_chunk_with_both_none_and_fact_or_with_neither_is_unanswered():
    text = 'FACT|f1|1|a|b|"q"\nNONE|1\nENTITY|e1|2|Acme||"q"\nEND'

    parsed = parse_extraction(text=text, chunks=[1, 2, 3])

    assert parsed.unanswered == {1, 2, 3}


def test_valid_empty_answer_is_none_for_every_chunk_not_an_empty_string():
    assert parse_extraction(text="NONE|1\nNONE|2\nEND", chunks=[1, 2]).unanswered == set()
    with pytest.raises(ResponseError):
        parse_extraction(text="", chunks=[1])


def test_admission_answer_decides_every_candidate_once():
    text = "KEEP|n1|company\nDROP|n2|label\nKEEP|n3\nEND"

    decisions = parse_admission(text=text, candidate_ids=["n1", "n2", "n3"])

    assert (decisions["n1"].keep, decisions["n1"].entity_type) == (True, "company")
    assert (decisions["n2"].keep, decisions["n2"].reason) == (False, "label")
    assert decisions["n3"].entity_type is None


@pytest.mark.parametrize(
    "text",
    [
        "KEEP|n1|company\nEND",
        "KEEP|n1\nKEEP|n1\nDROP|n2|label\nEND",
        "KEEP|n1\nDROP|n2|junk\nEND",
        "KEEP|n1\nKEEP|n9\nEND",
    ],
)
def test_admission_answer_with_a_missing_repeated_or_unknown_candidate_is_malformed(text):
    with pytest.raises(ResponseError):
        parse_admission(text=text, candidate_ids=["n1", "n2"])


def test_table_shapes_report_only_the_tables_with_a_problem():
    text = "SHAPE|t1|headed\nSHAPE|t2|continues|t1\nSHAPE|t3|round\nSHAPE|t9|headed\nEND"

    verdicts, problems = parse_table_shapes(text=text, table_ids=["t1", "t2", "t3", "t4"])

    assert verdicts["t1"].shape == SHAPE_HEADED
    assert (verdicts["t2"].shape, verdicts["t2"].target) == (SHAPE_CONTINUES, "t1")
    assert "t3" not in verdicts
    assert len(problems) == 3  # invalid shape, unknown table, t4 unanswered


def test_table_shape_with_continues_but_no_target_is_a_problem():
    verdicts, problems = parse_table_shapes(text="SHAPE|t1|continues\nEND", table_ids=["t1"])

    assert verdicts == {}
    assert problems


def test_card_answer_lines_are_optional_but_not_repeatable():
    card = parse_card(text="KIND|lease\nTITLE|Lease of Unit 12\nPARTY|e1\nPARTY|e2\nDATE|f2\nEND")

    assert (card.kind, card.title, card.summary) == ("lease", "Lease of Unit 12", None)
    assert (card.party_ids, card.date_ids) == (["e1", "e2"], ["f2"])
    with pytest.raises(ResponseError):
        parse_card(text="TITLE|a\nTITLE|b\nEND")
