# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Model answers are read entry by entry: a bad entry costs only itself, and a malformed answer never reads as empty."""

import json

import pytest

from docpipe.core.operators.extract.kg.application.answer_json import ResponseError
from docpipe.core.operators.extract.kg.application.answer_parsers import (
    parse_admission,
    parse_card,
    parse_extraction,
    parse_table_shapes,
)
from docpipe.core.operators.extract.kg.application.answer_schemas import SHAPE_CONTINUES, SHAPE_HEADED
from tests.unit.operators.extract.kg.notation import as_json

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
"""


def extraction(notation: str) -> str:
    return as_json(kind="extraction", notation=notation)


def fact(**changes) -> dict:
    return {"quote": "q", "predicate": "p", "statement": "s", "participants": [], "values": [], "time": ""} | changes


def answer(*chunks: dict) -> str:
    return json.dumps({"chunks": list(chunks)})


def test_extraction_answer_maps_every_entry():
    parsed = parse_extraction(text=extraction(LEASE_ANSWER), chunks=[4, 5])

    assert [(e.ref, e.name, e.entity_type) for e in parsed.entities] == [
        ("acme corp", "Acme Corp", "company"),
        ("unit 12", "Unit 12", None),
    ]
    assert parsed.entities[0].quote.startswith("This lease")
    assert (parsed.aliases[0].ref, parsed.aliases[0].short_name) == ("acme corp", "Lessor")
    assert (parsed.parties[0].ref, parsed.parties[0].role, parsed.parties[0].chunk) == ("acme corp", "Lessor", 4)
    (lease,) = parsed.facts
    assert (lease.predicate, lease.roles, lease.time) == ("leases", [("lessor", "acme corp")], "from 1 May 2025")
    assert lease.details == [("rent", "EUR 1,200 | per month"), ("rent", "EUR 1,300")]
    assert (parsed.none_chunks, parsed.unanswered, parsed.left_out) == ({5}, set(), 0)


@pytest.mark.parametrize("wrapped", ["```json\n{}\n```", "Here are the facts:\n{}", "{}\nDone {end}."])
def test_text_around_the_object_is_ignored(wrapped):
    text = wrapped.replace("{}", answer({"chunk": 1, "facts": [fact()]}))

    assert len(parse_extraction(text=text, chunks=[1]).facts) == 1


@pytest.mark.parametrize(
    "text", ["", "no facts", "[]", '{"chunks": 3}', '{"facts": []}', '{"chunks": [{"chunk": 1, "fa']
)
def test_a_malformed_answer_is_rejected_and_never_reads_as_empty(text):
    with pytest.raises(ResponseError):
        parse_extraction(text=text, chunks=[1])


@pytest.mark.parametrize("missing", ["quote", "predicate", "statement"])
@pytest.mark.parametrize("value", ["", "  ", None, ["x"], True])
def test_a_fact_without_a_required_field_is_left_out_on_its_own(missing, value):
    parsed = parse_extraction(text=answer({"chunk": 1, "facts": [fact(**{missing: value}), fact()]}), chunks=[1])

    assert len(parsed.facts) == 1
    assert (parsed.left_out, parsed.unanswered) == (1, set())


@pytest.mark.parametrize("participant", [{"role": "payer", "name": ""}, "Acme", {}])
def test_a_participant_without_a_name_is_counted_and_keeps_its_place_without_a_reference(participant):
    text = answer({"chunk": 1, "facts": [fact(participants=[{"role": "payee", "name": "Beta"}, participant])]})

    parsed = parse_extraction(text=text, chunks=[1])

    assert [ref for _, ref in parsed.facts[0].roles] == ["beta", ""]
    assert parsed.left_out == 1


def test_a_participant_without_a_role_stays_linked_under_a_neutral_role():
    text = answer({"chunk": 1, "facts": [fact(participants=[{"role": "", "name": "Acme"}])]})

    parsed = parse_extraction(text=text, chunks=[1])

    assert (parsed.facts[0].roles, parsed.left_out) == ([("participant", "acme")], 0)


@pytest.mark.parametrize("value", [{"key": "rent", "value": ""}, {"key": "", "value": "5"}, "5"])
def test_an_incomplete_value_is_left_out_and_counted(value):
    text = answer({"chunk": 1, "facts": [fact(values=[value, {"key": "rent", "value": "5"}])]})

    parsed = parse_extraction(text=text, chunks=[1])

    assert (parsed.facts[0].details, parsed.left_out) == ([("rent", "5")], 1)


def test_entries_that_are_no_objects_are_counted():
    text = json.dumps({"chunks": ["x", {"chunk": 1, "entities": ["Acme"], "facts": [fact(), "x"]}]})

    parsed = parse_extraction(text=text, chunks=[1])

    assert (len(parsed.facts), parsed.left_out) == (1, 3)


def test_incomplete_names_are_left_out_on_their_own():
    chunk = {
        "chunk": 1,
        "entities": [{"name": "Acme", "type": "", "quote": ""}, {"name": "Beta", "type": "", "quote": "Beta"}],
        "aliases": [{"short_name": "A", "full_name": "", "quote": "A"}],
        "parties": [{"name": "Beta", "role": "", "quote": "Beta"}],
        "facts": [],
    }

    parsed = parse_extraction(text=answer(chunk), chunks=[1])

    assert [entity.name for entity in parsed.entities] == ["Beta"]
    assert (parsed.aliases, parsed.parties, parsed.left_out) == ([], [], 3)


def test_a_chunk_is_unanswered_when_it_is_missing_or_holds_only_unusable_facts():
    text = answer({"chunk": 1, "facts": [fact(quote="")]}, {"chunk": 2, "facts": []}, {"chunk": 4})

    parsed = parse_extraction(text=text, chunks=[1, 2, 3, 4])

    assert parsed.unanswered == {1, 3, 4}
    assert parsed.none_chunks == {2}


def test_a_chunk_outside_the_call_is_left_out_and_a_number_written_as_text_is_read():
    parsed = parse_extraction(
        text=answer({"chunk": 9, "facts": [fact()]}, {"chunk": "1", "facts": [fact()]}), chunks=[1]
    )

    assert [item.chunk for item in parsed.facts] == [1]
    assert parsed.left_out == 1


def test_a_chunk_given_in_two_entries_keeps_the_facts_of_both():
    text = answer({"chunk": 1, "facts": []}, {"chunk": 1, "facts": [fact()]}, {"chunk": 1, "facts": [fact()]})

    parsed = parse_extraction(text=text, chunks=[1])

    assert (len(parsed.facts), parsed.none_chunks, parsed.unanswered) == (2, set(), set())


def admission(notation: str) -> str:
    return as_json(kind="admission", notation=notation)


def test_admission_answer_decides_every_candidate_once():
    text = admission("KEEP|n1|company\nDROP|n2|label\nKEEP|n3\nEND")

    decisions = parse_admission(text=text, candidate_ids=["n1", "n2", "n3"])

    assert (decisions["n1"].keep, decisions["n1"].entity_type) == (True, "company")
    assert (decisions["n2"].keep, decisions["n2"].reason) == (False, "label")
    assert decisions["n3"].entity_type is None


@pytest.mark.parametrize(
    "text",
    [
        admission("KEEP|n1|company\nEND"),
        admission("KEEP|n1\nKEEP|n1\nDROP|n2|label\nEND"),
        admission("KEEP|n1\nDROP|n2|junk\nEND"),
        admission("KEEP|n1\nDROP|n2|\nEND"),
        admission("KEEP|n1\nKEEP|n9\nEND"),
        '{"decisions": [{"id": "n1", "keep": "yes"}, {"id": "n2", "keep": true}]}',
    ],
    ids=["missing", "repeated", "unknown reason", "no reason", "unknown id", "keep is no boolean"],
)
def test_admission_answer_with_an_invalid_decision_is_malformed(text):
    with pytest.raises(ResponseError):
        parse_admission(text=text, candidate_ids=["n1", "n2"])


def tables(notation: str) -> str:
    return as_json(kind="table_shape", notation=notation)


def test_table_shapes_report_only_the_tables_with_a_problem():
    text = tables("SHAPE|t1|headed\nSHAPE|t2|continues|t1\nSHAPE|t3|round\nSHAPE|t9|headed\nEND")

    verdicts, problems = parse_table_shapes(text=text, table_ids=["t1", "t2", "t3", "t4"])

    assert verdicts["t1"].shape == SHAPE_HEADED
    assert (verdicts["t2"].shape, verdicts["t2"].target) == (SHAPE_CONTINUES, "t1")
    assert "t3" not in verdicts
    assert len(problems) == 3  # invalid shape, unknown table, t4 unanswered


def test_continues_needs_a_target_and_other_shapes_ignore_one():
    text = tables("SHAPE|t1|headed|t9\nSHAPE|t2|continues\nEND")

    verdicts, problems = parse_table_shapes(text=text, table_ids=["t1", "t2"])

    assert (verdicts["t1"].shape, verdicts["t1"].target) == (SHAPE_HEADED, None)
    assert "t2" not in verdicts and problems


def test_card_fields_may_be_empty_or_missing():
    card = parse_card(text='{"kind": "lease", "title": "", "party_ids": ["e1", "e2", 3], "date_ids": null}')

    assert (card.kind, card.title, card.summary) == ("lease", None, None)
    assert (card.party_ids, card.date_ids) == (["e1", "e2"], [])
    with pytest.raises(ResponseError):
        parse_card(text="a lease")
