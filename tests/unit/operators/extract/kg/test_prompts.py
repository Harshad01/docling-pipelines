# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Prompts are versioned files; user messages reproduce the design's worked examples."""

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
    assert set(prompt_versions().values()) == {"v1"}
    assert all(load_prompt(name=name).strip() for name in PROMPT_FILES)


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
