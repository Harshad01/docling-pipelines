# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Prompts are versioned files; user messages reproduce the design's worked examples."""

import pytest

from docpipe.core.operators.extract.kg.application.answer_parsers import parse_extraction
from docpipe.core.operators.extract.kg.application.answer_schemas import (
    ADMISSION_FORMAT,
    CARD_FORMAT,
    EXTRACTION_FORMAT,
    TABLE_SHAPE_FORMAT,
)
from docpipe.core.operators.extract.kg.application.prompts import (
    PROMPT_FILES,
    AdmissionCandidate,
    ClassField,
    PromptChunk,
    RegionLine,
    TablePreview,
    extraction_system_prompt,
    load_prompt,
    prompt_versions,
    render_admission_message,
    render_chunk_block,
    render_extraction_message,
    render_shape_message,
)
from tests.unit.operators.extract.kg import prompt_examples as examples


def test_there_are_exactly_five_versioned_prompt_files():
    assert set(PROMPT_FILES) == {"open_extraction", "schema_section", "admission", "table_shape", "card"}
    assert prompt_versions() == {name: "v3" if name == "open_extraction" else "v2" for name in PROMPT_FILES}
    assert all(load_prompt(name=name).strip() for name in PROMPT_FILES)


def test_open_and_schema_guided_prompts_ask_for_the_issuer_in_the_letterhead():
    assert all("letterhead" in extraction_system_prompt(with_fields=guided) for guided in (False, True))


def test_schema_guided_prompt_adds_the_fields_section_after_named_things():
    open_prompt = extraction_system_prompt(with_fields=False)
    guided = extraction_system_prompt(with_fields=True)

    assert "Document fields" not in open_prompt
    assert open_prompt.index("Named things") < guided.index("Document fields") < guided.index("\nQuotes\n")
    assert guided.replace(load_prompt(name="schema_section").rstrip() + "\n\n", "") == open_prompt


def test_chunk_blocks_match_the_worked_example():
    chunks = [
        PromptChunk(sequence=4, text=_lease_text(), headings=["1 Parties"], context="...signed in two copies."),
        PromptChunk(sequence=5, text="Page 2 of 6", headings=["1 Parties"]),
    ]

    message = render_extraction_message(chunks=chunks, document_type=None, fields=[])

    assert message == examples.LEASE_INPUT.rstrip("\n")


def _lease_text() -> str:
    return examples.LEASE_INPUT.split("TEXT:\n")[1].split("\n<<END CHUNK 4>>")[0]


def test_schema_guided_message_lists_the_document_type_and_fields():
    fields = [
        ClassField("monthly_rent", "amount paid each month", ()),
        ClassField("start_date", "date the lease begins", ()),
    ]
    chunk = PromptChunk(
        sequence=2,
        text="Rent is EUR 1,200 per month, payable from 1 May 2025. Acme Corp insures the building.",
        headings=["3 Rent"],
    )

    message = render_extraction_message(chunks=[chunk], document_type="lease", fields=fields)

    assert message.split("\n")[:4] == [
        "DOCUMENT TYPE: lease",
        "FIELDS:",
        "- monthly_rent: amount paid each month (text)",
        "- start_date: date the lease begins (text)",
    ]
    assert message.endswith("<<END CHUNK 2>>")


def test_closed_options_are_part_of_the_field_description():
    message = render_extraction_message(
        chunks=[], document_type="form", fields=[ClassField("status", "state of the form", ("open", "closed"))]
    )

    assert "- status: state of the form (one of: open, closed)" in message


def test_lead_in_and_region_lines_precede_the_text_and_omit_unknown_positions():
    chunk = PromptChunk(
        sequence=1,
        text="Account Number 0123456789",
        lead_in="The tenant shall:",
        regions=[[RegionLine(1, 10, 20, "Account Number"), RegionLine(2, None, None, "Jun 03 2026")]],
    )

    lines = render_chunk_block(chunk=chunk).split("\n")

    assert lines[1:5] == ["LEAD-IN: The tenant shall:", "REGION 1:", "p1 y10 x20: Account Number", "p2: Jun 03 2026"]
    assert lines[5] == "TEXT:"


def test_admission_message_matches_the_worked_example_shape():
    message = render_admission_message(
        candidates=[
            AdmissionCandidate(
                "n1",
                "Acme Corp",
                "company",
                ['This lease is made between Acme Corp ("Lessor") and TenantCo ("Lessee").'],
            ),
            AdmissionCandidate("n2", "Coverage", None, ["Coverage | EUR 2,000,000"]),
        ]
    )

    assert message == examples.ADMISSION_INPUT.split("\n\nNAME n3")[0]


def test_shape_message_matches_the_worked_example_and_cuts_long_cells():
    message = render_shape_message(
        tables=[
            TablePreview("t1", 40, [["Item", "Qty", "Price"], ["Pump", "500", "2,000"], ["Valve", "20", "150"]]),
            TablePreview("t2", 2, [["Invoice number", "4471"], ["Due date", "30 June 2025"]]),
        ]
    )
    cut = render_shape_message(tables=[TablePreview("t1", 1, [["x" * 90]])])

    assert message == examples.SHAPE_INPUT.split("\n\nTABLE t3")[0]
    assert cut.split("\n")[1] == f"row 1: {'x' * 57}..."


@pytest.mark.parametrize(
    ("name", "answer_format"),
    [
        ("open_extraction", EXTRACTION_FORMAT),
        ("admission", ADMISSION_FORMAT),
        ("table_shape", TABLE_SHAPE_FORMAT),
        ("card", CARD_FORMAT),
    ],
)
def test_a_prompt_names_every_field_so_it_also_works_without_an_enforced_schema(name, answer_format):
    prompt = load_prompt(name=name)

    missing = [field for field in _fields(schema=answer_format["json_schema"]["schema"]) if f'"{field}"' not in prompt]

    assert missing == []


def _fields(*, schema: dict) -> set[str]:
    nested = [*schema.get("properties", {}).values(), *([schema["items"]] if "items" in schema else [])]
    return set(schema.get("properties", {})).union(*(_fields(schema=item) for item in nested))


def test_the_example_of_the_extraction_prompt_is_a_valid_answer_that_quotes_its_text():
    example = load_prompt(name="open_extraction").split("Example for a chunk 7 with the text: ")[1]
    text, answer = example.split("\n", 1)

    parsed = parse_extraction(text=answer, chunks=[7])

    assert (len(parsed.entities), len(parsed.aliases), len(parsed.facts), parsed.left_out) == (3, 1, 1, 0)
    assert all(item.quote in text for item in [*parsed.entities, *parsed.aliases, *parsed.facts])
    assert {ref for _, ref in parsed.facts[0].roles} == {entity.ref for entity in parsed.entities}
