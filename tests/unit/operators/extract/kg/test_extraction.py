# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Extraction of one document through the operator, with a scripted model: the worked example of the design and its edges."""

import json

import pytest

from docpipe.core.constants.constants import ExecutionStatus
from tests.unit.operators.extract.kg import prompt_examples as examples
from tests.unit.operators.extract.kg.fakes import (
    FixedClasses,
    ScriptedPort,
    chunk_numbers,
    decide_names,
    headed_tables,
    keep_every_name,
    lease_row,
    make_operator,
    none_for_every_chunk,
    run,
)
from tests.unit.operators.extract.kg.rows import recorded_row, text_row

SCHEMA = {
    "fields": [
        {"name": "monthly_rent", "description": "rent"},
        {"name": "status", "description": "state", "available_options": ["active", "ended"]},
    ]
}


def lease_port(**handlers):
    handlers.setdefault("extraction", lambda user: examples.LEASE_ANSWER)
    handlers.setdefault("admission", decide_names(Lessor="DROP|label", Lessee="DROP|label"))
    handlers.setdefault("card", lambda user: examples.CARD_ANSWER)
    return ScriptedPort(**handlers)


def facts_by_statement(row):
    return {fact["statement"]: fact for fact in row["kg_facts"]}


def envelope(fact):
    return json.loads(fact["attributes_json"])


class TestWorkedExample:
    @pytest.fixture
    def row(self):
        rows, _ = run(make_operator(lease_port()), lease_row())
        return rows[0]

    def test_supported_facts_are_accepted_and_the_unsupported_one_is_flagged(self, row):
        facts = facts_by_statement(row)

        assert [fact["disposition"] for fact in facts.values()] == ["accepted", "accepted", "flagged"]
        flagged = facts["TenantCo may not sublet Unit 12."]
        assert flagged["flag_reasons"] == ["role_not_in_quote", "value_not_in_quote"]

    def test_an_nary_fact_keeps_its_roles_in_order_and_anchors_on_the_first(self, row):
        fact = facts_by_statement(row)["Acme Corp leases Unit 12 to TenantCo for EUR 1,200 per month from 1 May 2025."]
        entities = {entity["entity_id"]: entity["name"] for entity in row["kg_entities"]}

        assert [(role["role"], entities[role["entity_id"]]) for role in fact["roles"]] == [
            ("lessor", "Acme Corp"),
            ("lessee", "TenantCo"),
            ("leased unit", "Unit 12"),
        ]
        assert fact["anchor_kind"] == "entity"
        assert entities[fact["anchor_id"]] == "Acme Corp"
        assert fact["sources"] == ["open_llm"]

    def test_the_envelope_has_exactly_literals_time_and_diagnostics(self, row):
        fact = facts_by_statement(row)["Acme Corp leases Unit 12 to TenantCo for EUR 1,200 per month from 1 May 2025."]
        payload = envelope(fact)

        assert list(payload) == ["literals", "time", "diagnostics"]
        assert payload["literals"] == {"rent": "EUR 1,200 per month"}
        assert payload["time"] == "from 1 May 2025"
        assert list(payload["diagnostics"]) == ["rejected_roles", "value_checks", "conflicting_proposals"]
        assert {check["result"] for check in payload["diagnostics"]["value_checks"]} == {"passed"}

    def test_evidence_keeps_the_raw_span_of_the_chunk(self, row):
        fact = facts_by_statement(row)["This lease is made between Acme Corp and TenantCo."]
        evidence = fact["evidence"][0]

        assert evidence["chunk_sequence_number"] == 4
        assert row["chunked_content"][0]["chunk"][evidence["quote_start"] : evidence["quote_end"]] == evidence["quote"]

    def test_defined_terms_become_aliases_and_party_roles(self, row):
        names = {entity["entity_id"]: entity for entity in row["kg_entities"]}

        assert {alias["short_name"]: alias["disposition"] for alias in row["kg_aliases"]} == {
            "Lessor": "accepted",
            "Lessee": "accepted",
        }
        assert {entity["name"]: entity["party_roles"] for entity in names.values()} == {
            "Acme Corp": ["Lessor"],
            "TenantCo": ["Lessee"],
            "Unit 12": [],
        }

    def test_every_chunk_has_one_outcome(self, row):
        assert row["kg_chunk_status"] == [
            {
                "chunk_sequence_number": 4,
                "status": "extracted",
                "sources": ["open_llm"],
                "accepted_facts": 2,
                "flagged_facts": 1,
                "reason": None,
            },
            {
                "chunk_sequence_number": 5,
                "status": "empty",
                "sources": ["open_llm"],
                "accepted_facts": 0,
                "flagged_facts": 0,
                "reason": "no facts found",
            },
        ]

    def test_the_card_selects_only_shown_parties_and_a_checked_date_fact(self, row):
        card = row["kg_document_card"]
        date_fact = facts_by_statement(row)[
            "Acme Corp leases Unit 12 to TenantCo for EUR 1,200 per month from 1 May 2025."
        ]

        assert card["title"] == "Lease of Unit 12" and card["generated_text"] is True
        assert card["date_fact_ids"] == [date_fact["fact_id"]]
        assert len(card["party_entity_ids"]) == 2

    def test_ids_are_the_same_on_every_run(self, row):
        again, _ = run(make_operator(lease_port()), lease_row())

        assert [e["entity_id"] for e in again[0]["kg_entities"]] == [e["entity_id"] for e in row["kg_entities"]]
        assert [f["fact_id"] for f in again[0]["kg_facts"]] == [f["fact_id"] for f in row["kg_facts"]]


class TestRowsWithoutFacts:
    def test_a_valid_row_with_no_facts_is_processed_and_nothing_is_skipped(self):
        rows, metadata = run(make_operator(lease_port(extraction=none_for_every_chunk)), lease_row())

        assert (metadata["processed_docs"], metadata["skipped_docs_count"], metadata["failed_docs_count"]) == (1, 0, 0)
        assert rows[0]["kg_facts"] == []

    def test_missing_entity_and_type_columns_and_null_values_mean_open_extraction_without_hints(self):
        port = lease_port(extraction=none_for_every_chunk)

        _, metadata = run(make_operator(port), lease_row(entities=None, document_type=None))

        assert metadata["failed_docs_count"] == 0 and port.of_kind("admission") == []


class TestMetadata:
    def test_counts_split_anchors_sources_calls_and_names(self):
        _, metadata = run(make_operator(lease_port()), lease_row())
        report = metadata["kg_extraction"]

        assert metadata["node_status"] == ExecutionStatus.COMPLETED.value
        assert (metadata["documents_in_scope"], metadata["processed_docs"], metadata["failed_docs_count"]) == (1, 1, 0)
        assert (report["accepted_facts"], report["flagged_facts"]) == (2, 1)
        assert (report["entity_anchored_facts"], report["document_anchored_facts"]) == (3, 0)
        assert (report["admitted_names"], report["rejected_names"]) == (3, 0)
        assert report["ambiguous_table_rows"] == 0
        assert report["calls"] == {"table_shape": 0, "extraction": 1, "admission": 1, "card": 1}
        assert report["sources"] == {"open_llm": 3}
        assert (report["chunks_extracted"], report["chunks_empty"], report["chunks_failed"]) == (1, 1, 0)
        assert set(report["timings_seconds"]) >= {"extraction", "admission", "assembly", "card"}
        assert report["prompt_versions"]["open_extraction"] == "v3"

    def test_sampling_settings_reach_every_call(self):
        port = lease_port()

        run(make_operator(port, temperature=0.2, max_output_tokens=777), lease_row())

        assert {(call.settings["temperature"], call.settings["max_tokens"]) for call in port.calls} == {(0.2, 777)}

    def test_every_call_asks_for_the_schema_of_its_step(self):
        row = recorded_row(name="invoice.pdf")
        port = lease_port(extraction=none_for_every_chunk, admission=keep_every_name, table_shape=headed_tables)

        run(make_operator(port), row)

        sent = {call.kind: call.settings["response_format"]["json_schema"]["name"] for call in port.calls}
        assert sent == {"table_shape": "table_shapes", "extraction": "extraction", "card": "document_card"} | (
            {"admission": "admission"} if port.of_kind("admission") else {}
        )

    def test_a_fact_with_a_nameless_participant_is_never_accepted(self):
        answer = 'FACT|f1|4|leases|Unit 12 is leased.|"The Lessor leases Unit 12 to the Lessee"\nROLE|f1|lessor|\nNONE|5\nEND\n'

        rows, metadata = run(make_operator(lease_port(extraction=lambda user: answer)), lease_row())

        assert "role_reference_malformed" in rows[0]["kg_facts"][0]["flag_reasons"]
        assert metadata["kg_extraction"]["entries_left_out"] == 1

    def test_only_the_chunk_that_the_answer_leaves_out_is_asked_again(self):
        answers = iter(["NONE|4\nEND\n", "NONE|5\nEND\n"])
        port = lease_port(extraction=lambda user: next(answers))

        rows, _ = run(make_operator(port), lease_row())

        first, second = (call.user for call in port.of_kind("extraction"))
        assert "<<CHUNK 4>>" in first and "<<CHUNK 5>>" in first
        assert "<<CHUNK 4>>" not in second and "<<CHUNK 5>>" in second
        assert [chunk["status"] for chunk in rows[0]["kg_chunk_status"]] == ["empty", "empty"]

    def test_an_incomplete_entry_is_counted_and_the_others_are_kept(self):
        answer = (
            'FACT|f1|4|rent|Unit 12 costs EUR 1,200.|"Unit 12 to the Lessee for EUR 1,200"\n'
            'FACT|f2|4|rent|The rent is due.|""\nNONE|5\nEND\n'
        )

        rows, metadata = run(make_operator(lease_port(extraction=lambda user: answer)), lease_row())

        assert len(rows[0]["kg_facts"]) == 1
        assert metadata["kg_extraction"]["entries_left_out"] == 1


class TestRoles:
    def run_with(self, answer, **handlers):
        port = lease_port(extraction=lambda user: answer, **handlers)
        rows, _ = run(make_operator(port), lease_row())
        return rows[0]

    def test_a_reversed_role_assignment_is_flagged(self):
        answer = (
            'ENTITY|e1|4|Acme Corp|company|"This lease is made between Acme Corp ("Lessor") and TenantCo ("Lessee")."\n'
            'ENTITY|e2|4|TenantCo|company|"This lease is made between Acme Corp ("Lessor") and TenantCo ("Lessee")."\n'
            'FACT|f1|4|is made between|TenantCo and Acme Corp made this lease.|"This lease is made between Acme Corp ("Lessor") and TenantCo ("Lessee")."\n'
            "ROLE|f1|party|e2\nROLE|f1|party|e1\nNONE|5\nEND\n"
        )

        fact = self.run_with(answer)["kg_facts"][0]

        assert fact["flag_reasons"] == ["role_order_unsupported"]
        assert fact["disposition"] == "flagged"

    def test_a_swapped_role_assignment_is_flagged_even_when_statement_and_quote_agree(self):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = "Alpha Corp paid Beta Ltd."
        answer = (
            'ENTITY|e1|4|Alpha Corp|company|"Alpha Corp paid Beta Ltd."\n'
            'ENTITY|e2|4|Beta Ltd|company|"Alpha Corp paid Beta Ltd."\n'
            'FACT|f1|4|paid|Alpha Corp paid Beta Ltd.|"Alpha Corp paid Beta Ltd."\n'
            "ROLE|f1|payer|e2\nROLE|f1|payee|e1\nNONE|5\nEND\n"
        )
        port = lease_port(extraction=lambda user: answer, admission=keep_every_name)

        rows, _ = run(make_operator(port), row)

        fact = rows[0]["kg_facts"][0]
        assert (fact["disposition"], fact["flag_reasons"]) == ("flagged", ["role_order_unsupported"])

    def test_the_same_roles_in_quote_order_are_accepted(self):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = "Alpha Corp paid Beta Ltd."
        answer = (
            'ENTITY|e1|4|Alpha Corp|company|"Alpha Corp paid Beta Ltd."\n'
            'ENTITY|e2|4|Beta Ltd|company|"Alpha Corp paid Beta Ltd."\n'
            'FACT|f1|4|paid|Alpha Corp paid Beta Ltd.|"Alpha Corp paid Beta Ltd."\n'
            "ROLE|f1|payer|e1\nROLE|f1|payee|e2\nNONE|5\nEND\n"
        )
        port = lease_port(extraction=lambda user: answer, admission=keep_every_name)

        rows, _ = run(make_operator(port), row)

        assert rows[0]["kg_facts"][0]["disposition"] == "accepted"

    def test_an_undeclared_role_id_without_a_surface_is_flagged_as_malformed(self):
        answer = (
            'FACT|f1|4|leases|Acme Corp leases the unit.|"The Lessor leases Unit 12 to the Lessee for EUR 1,200 per month from 1 May 2025."\n'
            "ROLE|f1|lessor|e9\nNONE|5\nEND\n"
        )

        fact = self.run_with(answer)["kg_facts"][0]

        assert fact["roles"] == [] and fact["anchor_kind"] == "document"
        assert fact["flag_reasons"] == ["role_reference_malformed"]
        assert envelope(fact)["diagnostics"]["rejected_roles"] == [
            {"role": "lessor", "model_id": "e9", "surface": None}
        ]

    def test_a_name_that_is_no_entity_stays_a_literal(self):
        answer = (
            'ENTITY|e1|4|Unit 12|rental unit|"The Lessor leases Unit 12 to the Lessee for EUR 1,200 per month from 1 May 2025."\n'
            'FACT|f1|4|leases|The unit is leased.|"The Lessor leases Unit 12 to the Lessee for EUR 1,200 per month from 1 May 2025."\n'
            "ROLE|f1|leased unit|e1\nNONE|5\nEND\n"
        )

        fact = self.run_with(answer, admission=decide_names(Unit_12="DROP|label"))["kg_facts"][0]

        assert fact["roles"] == [] and fact["disposition"] == "accepted"
        assert envelope(fact)["literals"] == {"leased unit": "Unit 12"}

    def test_a_value_only_in_an_entity_name_is_checked_against_the_quote_that_uses_its_alias(self):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = 'Building 12 ("Headquarters") is old. Headquarters opens.'
        answer = (
            'ENTITY|e1|4|Building 12|building|"Building 12 ("Headquarters")"\n'
            'ALIAS|e1|4|Headquarters|Building 12|"Building 12 ("Headquarters")"\n'
            'FACT|f1|4|opens|Headquarters opens.|"Headquarters opens."\nROLE|f1|site|e1\nNONE|5\nEND\n'
        )
        port = lease_port(extraction=lambda user: answer, admission=decide_names(Headquarters="DROP|label"))

        rows, _ = run(make_operator(port), row)

        fact = next(item for item in rows[0]["kg_facts"] if item["statement"] == "Headquarters opens.")
        checks = envelope(fact)["diagnostics"]["value_checks"]
        assert [(check["field"], check["asserted_literal"], check["result"]) for check in checks] == [
            ("site", "12", "value_not_in_quote")
        ]
        assert fact["disposition"] == "flagged" and fact["flag_reasons"] == ["value_not_in_quote"]

    def test_a_context_only_quote_cannot_ground_a_fact(self):
        answer = 'FACT|f1|4|signed|Copies were signed.|"signed in two copies."\nNONE|5\nEND\n'

        fact = self.run_with(answer)["kg_facts"][0]

        assert fact["flag_reasons"] == ["quote_not_found"]
        assert fact["evidence"][0]["quote_start"] is None

    @pytest.mark.parametrize(
        ("quote", "name"),
        [
            ("阿里巴巴租用了办公室。", "阿里巴巴"),
            ("東京商事がビルを借りた。", "東京商事"),
            ("บริษัทไทยเช่าสำนักงาน", "บริษัทไทย"),
        ],
    )
    def test_an_unspaced_script_name_grounds_a_role_when_followed_by_text(self, quote, name):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = quote
        answer = (
            f'ENTITY|e1|4|{name}|company|"{quote}"\nFACT|f1|4|rents|{name}|"{quote}"\nROLE|f1|tenant|e1\nNONE|5\nEND\n'
        )
        port = lease_port(extraction=lambda user: answer, admission=keep_every_name)

        rows, _ = run(make_operator(port), row)

        fact = rows[0]["kg_facts"][0]
        assert (fact["disposition"], fact["flag_reasons"]) == ("accepted", [])

    @pytest.mark.parametrize(
        ("quote", "name", "expected_disposition"),
        [
            ("Acme Corp's lease starts.", "Acme Corp", "accepted"),
            ("Acme GmbH-Anteile wurden verkauft.", "Acme GmbH", "accepted"),
            ("Acme Inc. signed the lease.", "Acme Inc.", "accepted"),
            ("AT&T signed the lease.", "AT&T", "accepted"),
            ("Acme_Corp signed the lease.", "Acme", "flagged"),
            ("AcmeCorp signed the lease.", "Acme", "flagged"),
        ],
    )
    def test_word_boundaries_hold_for_cased_letters_and_underscore(self, quote, name, expected_disposition):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = quote
        answer = (
            f'ENTITY|e1|4|{name}|company|"{quote}"\n'
            f'FACT|f1|4|signed|{name} signed.|"{quote}"\n'
            "ROLE|f1|signer|e1\nNONE|5\nEND\n"
        )
        port = lease_port(extraction=lambda user: answer, admission=keep_every_name)

        rows, _ = run(make_operator(port), row)

        assert rows[0]["kg_facts"][0]["disposition"] == expected_disposition


class TestIssuer:
    """An invoice that shows its seller only as the first line, without a label."""

    TEXT = "Orchard Lane Ltd\nBill to: M. Reyes\nInvoice number: 4471\nDue date: 2025-08-15"
    ENTITIES = (
        'ENTITY|e1|4|Orchard Lane Ltd|company|"Orchard Lane Ltd"\nENTITY|e2|4|M. Reyes|person|"Bill to: M. Reyes"\n'
    )

    def fact_of(self, *, fact):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = self.TEXT
        port = lease_port(
            extraction=lambda user: f"{self.ENTITIES}{fact}ROLE|f1|issuer|e1\nNONE|5\nEND\n", admission=keep_every_name
        )
        rows, _ = run(make_operator(port), row)
        return rows[0]["kg_facts"][0], rows[0]["kg_entities"][0]

    def test_a_name_at_the_head_is_linked_to_its_document_although_another_name_stands_in_between(self):
        fact, issuer = self.fact_of(
            fact="FACT|f1|4|issued|Orchard Lane Ltd issued invoice 4471.|"
            '"Orchard Lane Ltd Bill to: M. Reyes Invoice number: 4471"\nDETAIL|f1|invoice number|4471\n'
        )

        assert fact["disposition"] == "accepted"
        assert fact["roles"] == [{"role": "issuer", "entity_id": issuer["entity_id"]}]

    def test_an_issuer_that_the_quote_does_not_hold_is_flagged(self):
        fact, _ = self.fact_of(
            fact="FACT|f1|4|due date|The invoice issued by Orchard Lane Ltd is due on 2025-08-15.|"
            '"Due date: 2025-08-15"\n'
        )

        assert fact["flag_reasons"] == ["role_not_in_quote"]


class TestAliases:
    def test_a_pronoun_alias_is_flagged_and_not_linked_to_an_accepted_fact(self):
        answer = (
            'ENTITY|e1|4|Acme Corp|company|"This lease is made between Acme Corp ("Lessor") and TenantCo ("Lessee")."\n'
            'ALIAS|e1|4|Lessor|Acme Corp|"Acme Corp ("Lessor")"\nNONE|4\nNONE|5\nEND\n'
        )
        port = lease_port(extraction=lambda user: answer, admission=decide_names(Lessor="DROP|reference"))

        rows, _ = run(make_operator(port), lease_row())

        alias = rows[0]["kg_aliases"][0]
        assert (alias["disposition"], alias["flag_reasons"]) == ("flagged", ["alias_unproved"])

    def test_one_short_name_for_two_parties_is_a_conflict_and_neither_is_accepted(self):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = 'Acme Corp ("Lessor") and TenantCo ("Lessor") sign.'
        quote = 'Acme Corp ("Lessor") and TenantCo ("Lessor") sign.'
        answer = (
            f'ENTITY|e1|4|Acme Corp|company|"{quote}"\nENTITY|e2|4|TenantCo|company|"{quote}"\n'
            'ALIAS|e1|4|Lessor|Acme Corp|"Acme Corp ("Lessor")"\n'
            'ALIAS|e2|4|Lessor|TenantCo|"TenantCo ("Lessor")"\nNONE|4\nNONE|5\nEND\n'
        )
        port = lease_port(extraction=lambda user: answer, admission=decide_names(Lessor="DROP|label"))

        rows, metadata = run(make_operator(port), row)

        aliases = rows[0]["kg_aliases"]
        assert [alias["flag_reasons"] for alias in aliases] == [["alias_conflict"], ["alias_conflict"]]
        assert [alias["disposition"] for alias in aliases] == ["flagged", "flagged"]
        assert metadata["kg_extraction"]["alias_conflicts"] == 2

    def test_an_alias_of_a_thing_the_answer_does_not_list_is_kept_and_flagged(self):
        answer = 'ALIAS|e1|4|Lessor|Acme Corp|"Acme Corp ("Lessor")"\nNONE|4\nNONE|5\nEND\n'
        port = lease_port(extraction=lambda user: answer, admission=decide_names(Lessor="DROP|label"))

        rows, _ = run(make_operator(port), lease_row())

        (alias,) = rows[0]["kg_aliases"]
        assert (alias["entity_id"], alias["flag_reasons"]) == (None, ["alias_unproved"])

    def test_an_alias_whose_quote_lacks_the_full_name_is_flagged(self):
        answer = (
            'ENTITY|e1|4|Acme Corp|company|"This lease is made between Acme Corp ("Lessor") and TenantCo ("Lessee")."\n'
            'ALIAS|e1|4|Lessor|Acme Corp|"The Lessor leases Unit 12 to the Lessee"\nNONE|4\nNONE|5\nEND\n'
        )
        port = lease_port(extraction=lambda user: answer, admission=decide_names(Lessor="DROP|label"))

        rows, _ = run(make_operator(port), lease_row())

        assert rows[0]["kg_aliases"][0]["flag_reasons"] == ["alias_unproved"]

    def test_co_occurrence_in_a_sentence_is_not_an_alias_definition(self):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = "Acme Holding owns Acme Labs."
        answer = (
            'ENTITY|e1|4|Acme Holding|company|"Acme Holding owns Acme Labs."\n'
            'ENTITY|e2|4|Acme Labs|company|"Acme Holding owns Acme Labs."\n'
            'ALIAS|e1|4|Acme Labs|Acme Holding|"Acme Holding owns Acme Labs."\n'
            'FACT|f1|4|owns|Acme Holding owns Acme Labs.|"Acme Holding owns Acme Labs."\n'
            "ROLE|f1|owner|e1\nROLE|f1|owned|e2\nNONE|5\nEND\n"
        )
        port = lease_port(extraction=lambda user: answer, admission=keep_every_name)

        rows, _ = run(make_operator(port), row)

        alias = rows[0]["kg_aliases"][0]
        assert (alias["disposition"], alias["flag_reasons"]) == (
            "flagged",
            ["alias_unproved", "alias_matches_entity"],
        )

    @pytest.mark.parametrize(
        "quote",
        [
            'Acme Holding owns a subsidiary ("Acme Labs").',
            'Acme Holding, owner of "Acme Labs", approved the sale.',
        ],
    )
    def test_a_quoted_subsidiary_name_is_not_an_alias_definition(self, quote):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = quote
        answer = f'ENTITY|e1|4|Acme Holding|company|"{quote}"\nALIAS|e1|4|Acme Labs|Acme Holding|"{quote}"\nNONE|4\nNONE|5\nEND\n'
        port = lease_port(extraction=lambda user: answer, admission=keep_every_name)

        rows, _ = run(make_operator(port), row)

        alias = rows[0]["kg_aliases"][0]
        assert (alias["disposition"], alias["flag_reasons"]) == ("flagged", ["alias_unproved"])

    def test_a_name_defined_in_another_language_and_script_is_an_alias(self):
        definition = "\u041e\u041e\u041e \u00ab\u0420\u043e\u043c\u0430\u0448\u043a\u0430\u00bb (\u00ab\u0410\u0440\u0435\u043d\u0434\u043e\u0434\u0430\u0442\u0435\u043b\u044c\u00bb)"
        row = lease_row()
        row["chunked_content"][0]["chunk"] = f"{definition} signs."
        answer = (
            f'ENTITY|e1|4|\u041e\u041e\u041e \u00ab\u0420\u043e\u043c\u0430\u0448\u043a\u0430\u00bb|company|"{definition}"\n'
            f'ALIAS|e1|4|\u0410\u0440\u0435\u043d\u0434\u043e\u0434\u0430\u0442\u0435\u043b\u044c|\u041e\u041e\u041e \u00ab\u0420\u043e\u043c\u0430\u0448\u043a\u0430\u00bb|"{definition}"\n'
            "NONE|4\nNONE|5\nEND\n"
        )
        port = lease_port(
            extraction=lambda user: answer,
            admission=decide_names(Арендодатель="DROP|label"),
        )

        rows, _ = run(make_operator(port), row)

        assert rows[0]["kg_aliases"][0]["disposition"] == "accepted"

    def test_one_short_name_for_different_parties_in_different_documents_is_no_conflict(self):
        def extraction(user):
            party = "Acme Corp" if "Acme Corp" in user else "Other Ltd"
            quote = f'{party} ("Lessor") signs.'
            return f'ENTITY|e1|4|{party}|company|"{quote}"\nALIAS|e1|4|Lessor|{party}|"{quote}"\nNONE|4\nNONE|5\nEND\n'

        first, second = lease_row(document_id="first"), lease_row(document_id="second")
        first["chunked_content"][0]["chunk"] = 'Acme Corp ("Lessor") signs.'
        second["chunked_content"][0]["chunk"] = 'Other Ltd ("Lessor") signs.'
        port = lease_port(extraction=extraction, admission=decide_names(Lessor="DROP|label"))

        rows, metadata = run(make_operator(port), first, second)

        aliases = [row["kg_aliases"][0] for row in rows]
        assert [alias["disposition"] for alias in aliases] == ["accepted", "accepted"]
        assert aliases[0]["entity_id"] != aliases[1]["entity_id"]
        assert metadata["kg_extraction"]["alias_conflicts"] == 0

    def test_a_rejected_label_is_an_alias_only_where_the_quote_defines_it(self):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = "Acme Corp signs as Lessor."
        answer = (
            'ENTITY|e1|4|Acme Corp|company|"Acme Corp signs as Lessor."\n'
            'ALIAS|e1|4|Lessor|Acme Corp|"Acme Corp signs as Lessor."\nNONE|4\nNONE|5\nEND\n'
        )
        port = lease_port(extraction=lambda user: answer, admission=decide_names(Lessor="DROP|label"))

        rows, _ = run(make_operator(port), row)

        assert rows[0]["kg_aliases"][0]["flag_reasons"] == ["alias_unproved"]

    @pytest.mark.parametrize(
        "definition",
        [
            "Acme Corp (\u00ab Lessor \u00bb)",
            "Acme Corp (the \u201cLessor\u201d)",
            'Acme Corp (hereinafter "Lessor")',
            'Acme Corp (hereinafter referred to as the "Lessor")',
            'Acme Corp, hereinafter "Lessor"',
            'Acme Corp (hereafter "Lessor")',
            'Acme Corp (herein "Lessor")',
            'Acme Corp (referred to as "Lessor")',
            'Acme Corp (also known as "Lessor")',
            'Acme Corp (or "Lessor")',
            'Acme Corp (nachfolgend "Lessor")',
            'Acme Corp, "Lessor", signs',
            'Acme Corp (hereafter the "Lessor")',
            'Acme Corp (referred to as the "Lessor")',
            'Acme Corp, or the "Lessor", signs',
        ],
    )
    def test_a_short_name_in_brackets_or_typographic_quotes_defines_an_alias(self, definition):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = f"This lease is made by {definition}."
        answer = (
            f'ENTITY|e1|4|Acme Corp|company|"{definition}"\n'
            f'ALIAS|e1|4|Lessor|Acme Corp|"{definition}"\nNONE|4\nNONE|5\nEND\n'
        )
        port = lease_port(extraction=lambda user: answer, admission=decide_names(Lessor="DROP|label"))

        rows, _ = run(make_operator(port), row)

        assert rows[0]["kg_aliases"][0]["disposition"] == "accepted"

    def test_an_unspaced_script_alias_definition_is_accepted(self):
        quote = '我在阿里巴巴("阿里")签署了合同。'
        row = lease_row()
        row["chunked_content"][0]["chunk"] = quote
        answer = f'ENTITY|e1|4|阿里巴巴|company|"{quote}"\nALIAS|e1|4|阿里|阿里巴巴|"{quote}"\nNONE|4\nNONE|5\nEND\n'
        port = lease_port(extraction=lambda user: answer, admission=decide_names(阿里="DROP|label"))

        rows, _ = run(make_operator(port), row)

        assert rows[0]["kg_aliases"][0]["disposition"] == "accepted"

    @pytest.mark.parametrize(
        ("quote", "full_name", "short_name"),
        [
            ('Acme Holding, or "Acme Labs"', "Acme Holding", "Acme Labs"),
            ('Acme Holding (or "Acme Labs")', "Acme Holding", "Acme Labs"),
            ('Acme Holding, "Acme Labs", and Beta Ltd sign', "Acme Holding", "Acme Labs"),
            ('Acme Holding, "Acme Labs", signs', "Acme Holding", "Acme Labs"),
            ('Acme, Inc., or "Acme Labs"', "Acme, Inc.", "Acme Labs"),
        ],
    )
    def test_weak_alias_shape_rejects_sibling_company_name(self, quote, full_name, short_name):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = quote
        answer = (
            f'ENTITY|e1|4|{full_name}|company|"{quote}"\n'
            f'ALIAS|e1|4|{short_name}|{full_name}|"{quote}"\nNONE|4\nNONE|5\nEND\n'
        )
        port = lease_port(extraction=lambda user: answer, admission=keep_every_name)

        rows, _ = run(make_operator(port), row)

        alias = rows[0]["kg_aliases"][0]
        assert (alias["disposition"], alias["flag_reasons"]) == ("flagged", ["alias_unproved"])

    @pytest.mark.parametrize(
        ("quote", "full_name", "short_name", "decision"),
        [
            ('Acme Corp, "Lessor", signs', "Acme Corp", "Lessor", "DROP|label"),
            ('Acme Corp ("Lessor")', "Acme Corp", "Lessor", "DROP|label"),
            ('Acme Corp (hereinafter "Lessor")', "Acme Corp", "Lessor", "DROP|label"),
            ('Acme Corp (hereafter "Lessor")', "Acme Corp", "Lessor", "DROP|label"),
            ('Acme Corp (referred to as "Lessor")', "Acme Corp", "Lessor", "DROP|label"),
            ('Acme Corp (also known as "Acme")', "Acme Corp", "Acme", None),
            ('Acme GmbH (nachfolgend "Vermieter")', "Acme GmbH", "Vermieter", "DROP|label"),
            ('Acme Corp, or "Acme", signs', "Acme Corp", "Acme", None),
            ('Acme International Corp, "Acme Corp", signs', "Acme International Corp", "Acme Corp", None),
            ('Acme Holding, hereinafter "Acme Labs"', "Acme Holding", "Acme Labs", None),
        ],
    )
    def test_defined_terms_and_word_subsets_stay_accepted(self, quote, full_name, short_name, decision):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = quote
        answer = (
            f'ENTITY|e1|4|{full_name}|company|"{quote}"\n'
            f'ALIAS|e1|4|{short_name}|{full_name}|"{quote}"\nNONE|4\nNONE|5\nEND\n'
        )
        admission = decide_names(**{short_name: decision}) if decision else keep_every_name
        port = lease_port(extraction=lambda user: answer, admission=admission)

        rows, _ = run(make_operator(port), row)

        assert rows[0]["kg_aliases"][0]["disposition"] == "accepted"

    @pytest.mark.parametrize(
        ("quote", "expect_exact"),
        [
            ('Acme Holding (hereinafter "Acme Labs")', True),
            ('Acme Holding, or "Acme Labs"', False),
            ('Acme Holding (or "Acme Labs")', False),
            ('Acme Holding, "Acme Labs", and Beta Ltd sign', False),
            ('Acme Holding, "Acme Labs", signs', False),
        ],
    )
    @pytest.mark.parametrize("entity_order", ["first_before_second", "second_before_first"])
    def test_alias_matching_another_entity_name_is_flagged_regardless_of_order(self, quote, expect_exact, entity_order):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = quote
        first = f'ENTITY|e1|4|Acme Holding|company|"{quote}"'
        second = f'ENTITY|e2|4|Acme Labs|company|"{quote}"'
        alias_line = f'ALIAS|e1|4|Acme Labs|Acme Holding|"{quote}"'
        lines = [first, second, alias_line] if entity_order == "first_before_second" else [second, alias_line, first]
        answer = "\n".join(lines) + "\nNONE|4\nNONE|5\nEND\n"
        port = lease_port(extraction=lambda user: answer, admission=keep_every_name)

        rows, _ = run(make_operator(port), row)

        alias = rows[0]["kg_aliases"][0]
        assert alias["disposition"] == "flagged"
        assert "alias_matches_entity" in alias["flag_reasons"]
        if expect_exact:
            assert alias["flag_reasons"] == ["alias_matches_entity"]
        assert {entity["name"] for entity in rows[0]["kg_entities"]} == {"Acme Holding", "Acme Labs"}

    def test_alias_collision_normalizes_case_and_unicode_spaces(self):
        quote = 'Acme Holding (hereinafter "acme labs")'
        row = lease_row()
        row["chunked_content"][0]["chunk"] = quote
        answer = (
            f'ENTITY|e1|4|Acme Holding|company|"{quote}"\n'
            f'ENTITY|e2|4|Acme\u00a0Labs|company|"{quote}"\n'
            f'ALIAS|e1|4|acme labs|Acme Holding|"{quote}"\nNONE|4\nNONE|5\nEND\n'
        )
        port = lease_port(extraction=lambda user: answer, admission=keep_every_name)

        rows, _ = run(make_operator(port), row)

        alias = rows[0]["kg_aliases"][0]
        assert (alias["disposition"], alias["flag_reasons"]) == ("flagged", ["alias_matches_entity"])
        assert len(rows[0]["kg_entities"]) == 2

    def test_alias_collision_keeps_entity_surfaces_separate_for_role_checks(self):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = 'Acme Holding (hereinafter "Acme Labs"). Acme Labs signs.'
        answer = (
            'ENTITY|e1|4|Acme Holding|company|"Acme Holding (hereinafter "Acme Labs")."\n'
            'ENTITY|e2|4|Acme Labs|company|"Acme Labs signs."\n'
            'ALIAS|e1|4|Acme Labs|Acme Holding|"Acme Holding (hereinafter "Acme Labs")."\n'
            'FACT|f1|4|signs|Acme Holding signs.|"Acme Labs signs."\n'
            "ROLE|f1|signer|e1\nNONE|5\nEND\n"
        )
        port = lease_port(extraction=lambda user: answer, admission=keep_every_name)

        rows, _ = run(make_operator(port), row)

        assert rows[0]["kg_aliases"][0]["flag_reasons"] == ["alias_matches_entity"]
        assert (rows[0]["kg_facts"][0]["disposition"], rows[0]["kg_facts"][0]["flag_reasons"]) == (
            "flagged",
            ["role_not_in_quote"],
        )


class TestHomonyms:
    @staticmethod
    def person_answer(user):
        number = chunk_numbers(user)[0]
        qualifier, verb = {4: ("tenant", "pays"), 5: ("guarantor", "signs")}[number]
        quote = f"Alex Lee ({qualifier}) {verb}."
        return (
            f'ENTITY|e1|{number}|Alex Lee|person|"{quote}"\n'
            f'FACT|f1|{number}|{verb}|Alex Lee {verb}.|"{quote}"\nROLE|f1|actor|e1\nEND\n'
        )

    def test_one_name_with_different_qualifiers_is_two_entities_even_in_separate_answers(self):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = "Alex Lee (tenant) pays."
        row["chunked_content"][1]["chunk"] = "Alex Lee (guarantor) signs."
        port = lease_port(extraction=self.person_answer, admission=keep_every_name)

        rows, _ = run(make_operator(port, batch_chars=1), row)

        entity_ids = {entity["entity_id"] for entity in rows[0]["kg_entities"]}
        assert len(entity_ids) == 2
        assert {fact["anchor_id"] for fact in rows[0]["kg_facts"]} == entity_ids

    def test_one_name_with_a_single_qualifier_stays_one_entity(self):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = "Alex Lee (tenant) pays."
        row["chunked_content"][1]["chunk"] = "Alex Lee (tenant) signs."
        port = lease_port(extraction=self.person_answer, admission=keep_every_name)

        rows, _ = run(make_operator(port, batch_chars=1), row)

        assert len(rows[0]["kg_entities"]) == 1

    def test_a_name_that_stands_for_two_people_in_one_answer_is_not_linked_by_guess(self):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = "Alex Lee (tenant) pays."
        row["chunked_content"][1]["chunk"] = "Alex Lee (guarantor) signs."
        answer = (
            'ENTITY|e1|4|Alex Lee|person|"Alex Lee (tenant) pays."\n'
            'ENTITY|e2|5|Alex Lee|person|"Alex Lee (guarantor) signs."\n'
            'FACT|f1|4|pays|Alex Lee pays.|"Alex Lee (tenant) pays."\nROLE|f1|payer|e1\nNONE|5\nEND\n'
        )
        port = lease_port(extraction=lambda user: answer, admission=keep_every_name)

        rows, _ = run(make_operator(port), row)

        (fact,) = rows[0]["kg_facts"]
        assert len(rows[0]["kg_entities"]) == 2
        assert (fact["disposition"], fact["roles"], fact["flag_reasons"]) == ("flagged", [], ["unresolved_role"])


class TestPartyRoles:
    @pytest.mark.parametrize("other_party", ["Beta Ltd", "Alpha Corp Services"])
    def test_a_role_quote_that_names_another_entity_does_not_make_a_party_role(self, other_party):
        row = lease_row()
        quote = f"{other_party} is the guarantor."
        row["chunked_content"][0]["chunk"] = f"Alpha Corp signed. {quote}"
        answer = (
            'ENTITY|e1|4|Alpha Corp|company|"Alpha Corp signed."\n'
            f'ENTITY|e2|4|{other_party}|company|"{quote}"\n'
            f'PARTY|e1|4|guarantor|"{quote}"\n'
            f'PARTY|e2|4|guarantor|"{quote}"\n'
            f'FACT|f1|4|guarantor|Alpha Corp is the guarantor.|"{quote}"\n'
            "ROLE|f1|guarantor|e1\nNONE|5\nEND\n"
        )
        port = lease_port(extraction=lambda user: answer, admission=keep_every_name)

        rows, metadata = run(make_operator(port), row)

        assert {entity["name"]: entity["party_roles"] for entity in rows[0]["kg_entities"]} == {
            "Alpha Corp": [],
            other_party: ["guarantor"],
        }
        assert any("Alpha Corp" in warning for warning in metadata["kg_extraction"]["warnings"])
        assert rows[0]["kg_facts"][0]["flag_reasons"] == ["role_not_in_quote"]


class TestEnvelopeKeys:
    def test_class_fields_named_like_diagnostics_stay_literals(self):
        names = ["time", "rejected_roles", "value_checks", "conflicting_proposals", "diagnostics"]
        classes = FixedClasses({"lease": {"fields": [{"name": name, "description": name} for name in names]}})
        details = "".join(f"DETAIL|f1|{name}|monthly\n" for name in names)
        answer = (
            'FACT|f1|4|leases|The Lessor leases Unit 12 for EUR 1,200 per month.|"The Lessor leases Unit 12 to the Lessee for EUR 1,200 per month from 1 May 2025."\n'
            f"{details}TIME|f1|from 1 May 2025\nNONE|5\nEND\n"
        )
        port = lease_port(extraction=lambda user: answer)
        row = lease_row(document_type="lease")

        rows, _ = run(make_operator(port, classes), row)

        fact = rows[0]["kg_facts"][0]
        payload = envelope(fact)
        assert payload["literals"] == dict.fromkeys(names, "monthly")
        assert payload["time"] == "from 1 May 2025"
        assert list(payload["diagnostics"]) == ["rejected_roles", "value_checks", "conflicting_proposals"]
        assert fact["sources"] == ["schema_llm"]

    def test_repeated_keys_keep_their_values_in_order(self):
        answer = (
            'FACT|f1|4|leases|Acme Corp leases a unit.|"The Lessor leases Unit 12 to the Lessee for EUR 1,200 per month from 1 May 2025."\n'
            "DETAIL|f1|unit|Unit 12\nDETAIL|f1|unit|Unit 12\nNONE|5\nEND\n"
        )

        rows, _ = run(make_operator(lease_port(extraction=lambda user: answer)), lease_row())

        assert envelope(rows[0]["kg_facts"][0])["literals"] == {"unit": ["Unit 12", "Unit 12"]}


class TestSchemaGuidance:
    def test_a_class_with_fields_guides_the_prompt_and_marks_the_source(self):
        port = lease_port(extraction=lambda user: "".join(f"NONE|{n}\n" for n in chunk_numbers(user)) + "END\n")

        run(make_operator(port, FixedClasses({"lease": SCHEMA})), lease_row(document_type="lease"))

        call = port.of_kind("extraction")[0]
        assert "DOCUMENT TYPE: lease" in call.user and "- status: state (one of: active, ended)" in call.user

    def test_a_value_outside_the_closed_options_is_a_schema_violation(self):
        answer = (
            'FACT|f1|4|status|The lease is over.|"The Lessor leases Unit 12 to the Lessee for EUR 1,200 per month from 1 May 2025."\n'
            "DETAIL|f1|status|unknown\nNONE|5\nEND\n"
        )
        port = lease_port(extraction=lambda user: answer)

        rows, _ = run(make_operator(port, FixedClasses({"lease": SCHEMA})), lease_row(document_type="lease"))

        assert rows[0]["kg_facts"][0]["flag_reasons"] == ["schema_violation"]

    def test_a_closed_choice_field_without_a_detail_is_a_schema_violation(self):
        answer = (
            'FACT|f1|4|status|The lease is active.|"The Lessor leases Unit 12 to the Lessee for EUR 1,200 per month from 1 May 2025."\n'
            "NONE|5\nEND\n"
        )
        port = lease_port(extraction=lambda user: answer)

        rows, _ = run(make_operator(port, FixedClasses({"lease": SCHEMA})), lease_row(document_type="lease"))

        assert rows[0]["kg_facts"][0]["flag_reasons"] == ["schema_violation"]

    def test_an_unreadable_schema_fails_the_document_without_any_call(self):
        port = ScriptedPort()

        rows, metadata = run(make_operator(port, FixedClasses(fail=True)), lease_row(document_type="lease"))

        assert port.calls == []
        assert metadata["failed_docs_count"] == 1
        assert metadata["node_status"] == ExecutionStatus.COMPLETED_WITH_ERRORS.value
        assert {outcome["status"] for outcome in rows[0]["kg_chunk_status"]} == {"failed"}
        assert "schema" in rows[0]["kg_chunk_status"][0]["reason"]

    def test_a_class_without_a_field_list_fails_the_document(self):
        _, metadata = run(make_operator(ScriptedPort(), FixedClasses({"lease": {}})), lease_row(document_type="lease"))

        assert metadata["failed_docs_count"] == 1

    def test_a_class_with_an_empty_field_list_extracts_openly(self):
        port = lease_port()

        rows, _ = run(make_operator(port, FixedClasses({"lease": {"fields": []}})), lease_row(document_type="lease"))

        assert "DOCUMENT TYPE" not in port.of_kind("extraction")[0].user
        assert {fact["sources"][0] for fact in rows[0]["kg_facts"]} == {"open_llm"}

    def test_no_document_type_means_open_extraction(self):
        port = lease_port()

        run(make_operator(port), lease_row(document_type=None))

        assert "FIELDS" not in port.of_kind("extraction")[0].user


class TestMergingIdenticalStatements:
    QUOTE_A = '"The Lessor leases Unit 12 to the Lessee for EUR 1,200 per month from 1 May 2025."'

    def two_chunk_row(self):
        row = lease_row()
        row["chunked_content"][1]["chunk"] = "Acme Corp rents out the unit. Unit 12 costs EUR 1,200."
        return row

    def test_case_and_space_variants_share_one_fact_with_both_quotes(self):
        answer = (
            'FACT|f1|4|rent|Unit 12 costs EUR 1,200.|"Unit 12 to the Lessee for EUR 1,200"\n'
            'FACT|f2|5|rent|unit  12 costs eur 1,200.|"Unit 12 costs EUR 1,200."\nEND\n'
        )

        rows, _ = run(make_operator(lease_port(extraction=lambda user: answer)), self.two_chunk_row())

        facts = rows[0]["kg_facts"]
        assert len(facts) == 1 and facts[0]["statement"] == "Unit 12 costs EUR 1,200."
        assert [item["chunk_sequence_number"] for item in facts[0]["evidence"]] == [4, 5]
        assert facts[0]["disposition"] == "accepted"
        assert envelope(facts[0])["diagnostics"]["conflicting_proposals"] == []

    def test_incompatible_proposals_stay_one_flagged_fact_with_every_proposal(self):
        answer = (
            'FACT|f1|4|rent|Unit 12 costs EUR 1,200.|"Unit 12 to the Lessee for EUR 1,200"\nDETAIL|f1|unit|12\n'
            'FACT|f2|5|rent|Unit 12 costs EUR 1,200.|"Unit 12 costs EUR 1,200."\nDETAIL|f2|unit|Twelve\nEND\n'
        )

        rows, _ = run(make_operator(lease_port(extraction=lambda user: answer)), self.two_chunk_row())

        (fact,) = rows[0]["kg_facts"]
        proposals = envelope(fact)["diagnostics"]["conflicting_proposals"]
        assert fact["disposition"] == "flagged" and "conflicting_proposals" in fact["flag_reasons"]
        assert [(p["literals"], [e["chunk_sequence_number"] for e in p["evidence"]]) for p in proposals] == [
            ({"unit": "12"}, [4]),
            ({"unit": "Twelve"}, [5]),
        ]

    def test_a_conflicting_value_is_checked_against_its_own_quote_and_counted_in_its_chunk(self):
        answer = (
            'FACT|f1|4|rent|Unit 12 costs EUR 1,200.|"Unit 12 to the Lessee for EUR 1,200"\nDETAIL|f1|unit|12\n'
            'FACT|f2|5|rent|Unit 12 costs EUR 1,200.|"Unit 12 costs EUR 1,200."\nDETAIL|f2|unit|777\nEND\n'
        )

        rows, _ = run(make_operator(lease_port(extraction=lambda user: answer)), self.two_chunk_row())

        (fact,) = rows[0]["kg_facts"]
        proposals = envelope(fact)["diagnostics"]["conflicting_proposals"]
        assert {"conflicting_proposals", "value_not_in_quote"} <= set(fact["flag_reasons"])
        assert [[check["result"] for check in proposal["value_checks"]] for proposal in proposals] == [
            ["passed", "passed", "passed"],
            ["passed", "passed", "value_not_in_quote"],
        ]
        assert [(o["chunk_sequence_number"], o["flagged_facts"]) for o in rows[0]["kg_chunk_status"]] == [
            (4, 1),
            (5, 1),
        ]

    def test_a_table_row_and_a_model_proposal_with_other_literals_conflict_on_one_fact(self):
        row = recorded_row(name="invoice.pdf")
        quote = "Consulting, Qty = 10. Consulting, Unit price = 120.00. Consulting, Amount = 1200.00."
        answer = f'FACT|f1|1|line item|Consulting, 10, 120.00, 1200.00|"{quote}"\nNONE|0\nNONE|2\nEND\n'
        port = lease_port(extraction=lambda user: answer, admission=keep_every_name, table_shape=headed_tables)

        rows, _ = run(make_operator(port), row)

        (fact,) = [f for f in rows[0]["kg_facts"] if f["statement"] == "Consulting, 10, 120.00, 1200.00"]
        proposals = envelope(fact)["diagnostics"]["conflicting_proposals"]
        assert fact["disposition"] == "flagged" and "conflicting_proposals" in fact["flag_reasons"]
        assert [proposal["source"] for proposal in proposals] == ["structure", "open_llm"]
        assert all(len(proposal["evidence"]) == 1 for proposal in proposals)

    @pytest.mark.parametrize(
        "second",
        [
            'FACT|f2|5|rental|Unit 12 costs EUR 1,200.|"Unit 12 costs EUR 1,200."\nEND\n',
            'FACT|f2|5|rent|Unit 12 costs EUR 1,200.|"Unit 12 costs EUR 1,200."\nTIME|f2|in 2025\nEND\n',
            'FACT|f2|5|rent|Unit 12 costs EUR 1,200.|"Unit 12 costs EUR 1,200."\nROLE|f2|rented|e1\nEND\n',
        ],
        ids=["predicate", "root time", "role name"],
    )
    def test_a_different_predicate_time_or_role_makes_the_proposals_conflict(self, second):
        first = (
            'ENTITY|e1|4|Unit 12|rental unit|"Unit 12 to the Lessee for EUR 1,200"\n'
            'FACT|f1|4|rent|Unit 12 costs EUR 1,200.|"Unit 12 to the Lessee for EUR 1,200"\nROLE|f1|unit|e1\n'
        )
        answer = first + second

        rows, _ = run(
            make_operator(lease_port(extraction=lambda user: answer, admission=keep_every_name)), self.two_chunk_row()
        )

        (fact,) = rows[0]["kg_facts"]
        proposals = envelope(fact)["diagnostics"]["conflicting_proposals"]
        assert "conflicting_proposals" in fact["flag_reasons"] and len(proposals) == 2
        assert [[e["chunk_sequence_number"] for e in p["evidence"]] for p in proposals] == [[4], [5]]

    def test_near_wording_and_other_documents_never_merge(self):
        answer = (
            'FACT|f1|4|rent|Unit 12 costs EUR 1,200.|"Unit 12 to the Lessee for EUR 1,200"\n'
            'FACT|f2|4|rent|Unit 12 costs about EUR 1,200.|"Unit 12 to the Lessee for EUR 1,200"\nNONE|5\nEND\n'
        )

        rows, _ = run(
            make_operator(lease_port(extraction=lambda user: answer)), lease_row(), lease_row(document_id="other")
        )

        ids = [[fact["fact_id"] for fact in row["kg_facts"]] for row in rows]
        assert [len(found) for found in ids] == [2, 2]
        assert not set(ids[0]) & set(ids[1])

    def test_a_value_present_in_only_one_quote_cannot_be_borrowed(self):
        answer = (
            'FACT|f1|4|rent|Unit 12 costs EUR 1,200.|"for EUR 1,200 per month"\n'
            'FACT|f2|5|rent|Unit 12 costs EUR 1,200.|"Unit 12 costs EUR 1,200."\nEND\n'
        )
        row = self.two_chunk_row()

        rows, _ = run(make_operator(lease_port(extraction=lambda user: answer)), row)

        fact = rows[0]["kg_facts"][0]
        assert "value_not_in_quote" in fact["flag_reasons"]
        results = [(c["evidence_index"], c["result"]) for c in envelope(fact)["diagnostics"]["value_checks"]]
        assert (0, "value_not_in_quote") in results and (1, "passed") in results


class TestFailureHandling:
    def malformed_then(self, *answers):
        replies = iter(answers)
        return lambda user: next(replies)

    def test_a_malformed_answer_is_retried_once_and_a_good_retry_leaves_no_failure(self):
        good = 'FACT|f1|4|rent|Unit 12 costs EUR 1,200.|"Unit 12 to the Lessee for EUR 1,200"\nEND\n'
        port = lease_port(extraction=self.malformed_then("not an answer", good, "NONE|5\nEND\n"))

        rows, metadata = run(make_operator(port), lease_row())

        assert metadata["failed_docs_count"] == 0
        assert len(rows[0]["kg_facts"]) == 1

    def test_a_batch_failure_retries_each_chunk_alone(self):
        replies = ["garbage", "NONE|4\nEND\n", "NONE|5\nEND\n"]
        port = lease_port(extraction=self.malformed_then(*replies))

        rows, metadata = run(make_operator(port), lease_row())

        assert [len(call.user) > 0 for call in port.of_kind("extraction")] == [True] * 3
        assert [outcome["status"] for outcome in rows[0]["kg_chunk_status"]] == ["empty", "empty"]
        assert metadata["kg_extraction"]["calls"]["extraction"] == 3

    def test_a_single_chunk_is_retried_in_two_halves(self):
        row = lease_row()
        row["chunked_content"] = row["chunked_content"][:1]
        replies = ["garbage", 'FACT|f1|4|rent|Unit 12 costs EUR 1,200.|"EUR 1,200 per month"\nEND\n', "NONE|4\nEND\n"]
        port = lease_port(extraction=self.malformed_then(*replies))

        rows, _ = run(make_operator(port), row)

        calls = port.of_kind("extraction")
        assert len(calls) == 3
        assert calls[1].user != calls[2].user
        assert all(len(call.user) < len(calls[0].user) for call in calls[1:])
        assert len(rows[0]["kg_facts"]) == 1

    def test_an_unresolved_error_fails_the_chunk_and_the_document_once(self):
        port = lease_port(extraction=lambda user: "garbage")

        rows, metadata = run(make_operator(port), lease_row(), lease_row(document_id="other"))

        assert metadata["failed_docs_count"] == 2
        assert [doc["id"] for doc in metadata["failed_docs"]] == ["lease", "other"]
        assert {outcome["status"] for outcome in rows[0]["kg_chunk_status"]} == {"failed"}
        assert "malformed" in rows[0]["kg_chunk_status"][0]["reason"]
        assert metadata["node_status"] == ExecutionStatus.COMPLETED_WITH_ERRORS.value

    def test_one_failed_document_does_not_stop_the_next(self):
        calls = {"count": 0}

        def extraction(user):
            calls["count"] += 1
            if "lease" in user and calls["count"] <= 3:
                raise TimeoutError("provider timed out")
            return none_for_every_chunk(user)

        port = lease_port(extraction=extraction)
        good = lease_row(document_id="good")
        good["chunked_content"][0]["chunk"] = "Nothing to see."

        rows, metadata = run(make_operator(port), lease_row(), good)

        assert (metadata["processed_docs"], metadata["failed_docs_count"]) == (1, 1)
        assert rows[1]["kg_chunk_status"][0]["status"] == "empty"

    def test_a_scalar_chunk_value_fails_its_row_and_not_the_batch(self):
        row = {"id": "bad", "name": "bad.pdf", "chunked_content": 9}

        rows, metadata = run(make_operator(lease_port()), row)

        assert [doc["id"] for doc in metadata["failed_docs"]] == ["bad"]
        assert [outcome["status"] for outcome in rows[0]["kg_chunk_status"]] == ["failed"]

    @pytest.mark.parametrize("key", ["elements", "regions"])
    def test_a_recorded_invoice_with_a_scalar_structure_list_fails_its_row(self, key):
        row = recorded_row(name="invoice.pdf")
        for chunk in row["chunked_content"]:
            chunk["structure"][key] = 9

        rows, metadata = run(make_operator(lease_port()), row)

        assert [doc["id"] for doc in metadata["failed_docs"]] == ["invoice.pdf"]
        assert {outcome["status"] for outcome in rows[0]["kg_chunk_status"]} == {"failed"}

    @pytest.mark.parametrize("damage", ["missing_element_ref", "null_table_cells", "null_cell_text"])
    def test_an_incomplete_structure_record_fails_only_its_document(self, damage):
        broken = recorded_row(name="invoice.pdf")
        structures = [chunk["structure"] for chunk in broken["chunked_content"]]
        if damage == "missing_element_ref":
            for structure in structures:
                for element in structure["elements"]:
                    del element["ref"]
        else:
            table = next(table for structure in structures for table in structure["tables"])
            if damage == "null_table_cells":
                table["cells"] = None
            else:
                table["cells"][0]["text"] = None
        normal = text_row(document_id="valid", texts=["The next document is intact."])

        port = lease_port(extraction=none_for_every_chunk, table_shape=headed_tables)
        rows, metadata = run(make_operator(port), broken, normal)

        assert [doc["id"] for doc in metadata["failed_docs"]] == ["invoice.pdf"]
        assert {outcome["status"] for outcome in rows[0]["kg_chunk_status"]} == {"failed"}
        assert rows[1]["kg_chunk_status"][0]["status"] == "empty"

    def test_two_failed_chunks_among_thirty_fail_only_those_chunks(self):
        def extraction(user):
            number = chunk_numbers(user)[0]
            if number in (7, 21):
                raise TimeoutError("down")
            return (
                f'FACT|f1|{number}|costs|Item {number} costs EUR {number}.|"Item {number} costs EUR {number}."\nEND\n'
            )

        row = text_row(texts=[f"Item {number} costs EUR {number}." for number in range(30)])
        port = lease_port(extraction=extraction)

        rows, metadata = run(make_operator(port, batch_chars=1), row)

        statuses = [(o["chunk_sequence_number"], o["status"]) for o in rows[0]["kg_chunk_status"]]
        assert [number for number, status in statuses if status == "failed"] == [7, 21]
        assert [status for _, status in statuses].count("extracted") == 28
        assert len(rows[0]["kg_facts"]) == 28
        assert metadata["kg_extraction"]["chunks_failed"] == 2
        assert metadata["failed_docs"][0]["reason"].startswith("2 chunk(s) failed")

    @pytest.mark.parametrize("damage", ["table", "lead_in"])
    def test_an_unresolved_table_or_lead_in_ref_fails_its_row_and_the_next_row_still_runs(self, damage):
        broken = recorded_row(name="invoice.pdf")
        structure = broken["chunked_content"][1]["structure"]
        if damage == "table":
            structure["tables"][0]["ref"] = "#/tables/99"
        else:
            structure["elements"][0]["list_info"] = {"lead_in_ref": "#/texts/999", "lead_in_text": "Intro:"}

        rows, metadata = run(make_operator(lease_port()), broken, lease_row())

        assert [doc["id"] for doc in metadata["failed_docs"]] == ["invoice.pdf"]
        assert {o["status"] for o in rows[0]["kg_chunk_status"]} == {"failed"}
        assert rows[1]["kg_chunk_status"][0]["status"] == "extracted"

    def test_the_second_half_is_still_asked_when_the_first_half_fails(self):
        row = lease_row()
        row["chunked_content"] = row["chunked_content"][:1]
        good = 'FACT|f1|4|rent|Unit 12 costs EUR 1,200.|"EUR 1,200 per month"\nEND\n'
        port = lease_port(extraction=self.malformed_then("garbage", "garbage", good))

        rows, metadata = run(make_operator(port), row)

        assert len(port.of_kind("extraction")) == 3
        assert [fact["statement"] for fact in rows[0]["kg_facts"]] == ["Unit 12 costs EUR 1,200."]
        assert rows[0]["kg_chunk_status"][0]["status"] == "failed"
        assert metadata["failed_docs_count"] == 1

    def test_a_document_that_fails_before_extraction_carries_the_grade_and_the_failed_count(self):
        row = recorded_row(name="invoice.pdf")
        row["content_json"] = None
        row["chunked_content"][0]["structure"]["low_grade"] = "poor"

        rows, metadata = run(make_operator(lease_port()), row)

        outcomes = rows[0]["kg_chunk_status"]
        assert [outcome["status"] for outcome in outcomes] == ["failed"] * 3
        assert outcomes[0]["reason"] == "structure_json_missing; low_grade poor"
        assert all(outcome["reason"].startswith("structure_json_missing; low_grade") for outcome in outcomes)
        assert metadata["kg_extraction"]["chunks_failed"] == 3

    def test_a_rerun_after_a_failure_sends_every_original_chunk_again(self):
        outcomes = iter([TimeoutError("down"), TimeoutError("down"), TimeoutError("down")])

        def extraction(user):
            error = next(outcomes, None)
            if error:
                raise error
            return none_for_every_chunk(user)

        port = lease_port(extraction=extraction)
        operator = make_operator(port)

        _, first = run(operator, lease_row())
        rows, second = run(operator, lease_row())

        assert (first["failed_docs_count"], second["failed_docs_count"]) == (1, 0)
        assert chunk_numbers(port.of_kind("extraction")[-1].user) == [4, 5]
        assert [outcome["status"] for outcome in rows[0]["kg_chunk_status"]] == ["empty", "empty"]

    def test_a_provider_error_text_is_never_stored(self):
        def extraction(user):
            raise TimeoutError("secret-token-123")

        _, metadata = run(make_operator(lease_port(extraction=extraction)), lease_row())

        assert "secret-token-123" not in json.dumps(metadata, default=str)

    def test_a_failed_chunk_names_the_page_grade_and_is_never_empty_or_extracted(self):
        row = recorded_row(name="invoice.pdf")
        row["chunked_content"][0]["structure"]["low_grade"] = "poor"
        port = lease_port(extraction=lambda user: "garbage", table_shape=headed_tables)

        rows, _ = run(make_operator(port), row)

        outcomes = rows[0]["kg_chunk_status"]
        assert outcomes[0]["status"] == "failed" and outcomes[0]["reason"].endswith("; low_grade poor")
        assert [o["status"] for o in outcomes[1:]] == ["failed", "failed"]

    def test_the_empty_outcome_names_the_supplied_grade_and_no_grade_means_no_text(self):
        row = recorded_row(name="invoice.pdf")
        row["chunked_content"][0]["structure"]["low_grade"] = "fair"
        port = lease_port(extraction=none_for_every_chunk, table_shape=headed_tables)

        rows, _ = run(make_operator(port), row)
        plain, _ = run(make_operator(port), lease_row())

        assert rows[0]["kg_chunk_status"][0]["reason"] == "no facts found; low_grade fair"
        assert (
            plain[0]["kg_chunk_status"][0]["reason"] is None
            or plain[0]["kg_chunk_status"][1]["reason"] == "no facts found"
        )


class TestMixedOutcomes:
    def test_a_chunk_with_structure_facts_and_a_valid_empty_model_answer_names_both_sources(self):
        port = lease_port(extraction=none_for_every_chunk, admission=keep_every_name, table_shape=headed_tables)

        rows, _ = run(make_operator(port), recorded_row(name="invoice.pdf"))

        extracted = [outcome for outcome in rows[0]["kg_chunk_status"] if outcome["status"] == "extracted"]
        assert extracted
        assert all(outcome["sources"] == ["structure", "open_llm"] for outcome in extracted)
        assert all(outcome["accepted_facts"] + outcome["flagged_facts"] for outcome in extracted)


class TestContentsChunks:
    def test_a_contents_only_chunk_gives_no_hint_and_no_context_to_any_model_call(self):
        row = recorded_row(name="invoice.pdf")
        for element in row["chunked_content"][0]["structure"]["elements"]:
            element["label"] = "document_index"
        row["entities"] = json.dumps({"ORG": ["Acme Trading Ltd"]})
        port = lease_port(extraction=none_for_every_chunk, admission=keep_every_name, table_shape=headed_tables)

        rows, _ = run(make_operator(port), row)

        assert port.of_kind("admission") == []
        assert all("Acme Trading" not in call.user for call in port.of_kind("extraction"))
        assert rows[0]["kg_chunk_status"][0]["reason"].startswith("table of contents")


class TestAdmission:
    def test_a_failed_batch_leaves_its_names_unadmitted_and_fails_the_document(self):
        def admission(user):
            raise TimeoutError("context limit")

        port = lease_port(admission=admission)

        rows, metadata = run(make_operator(port), lease_row())

        assert rows[0]["kg_entities"] == []
        assert metadata["failed_docs_count"] == 1
        assert rows[0]["kg_chunk_status"][0]["status"] == "failed"
        assert rows[0]["kg_chunk_status"][0]["reason"].startswith("admission_failed")
        assert all("admission_failed" in fact["flag_reasons"] for fact in rows[0]["kg_facts"])

    def test_names_go_through_batches_of_one_hundred(self):
        names = [f"Company {number}" for number in range(205)]
        row = lease_row()
        row["chunked_content"][0]["chunk"] = " ".join(f"{name} signs." for name in names)
        answer = (
            "".join(f'ENTITY|e{number}|4|{name}|company|"{name} signs."\n' for number, name in enumerate(names))
            + "NONE|4\nNONE|5\nEND\n"
        )
        port = lease_port(extraction=lambda user: answer, admission=keep_every_name)

        rows, metadata = run(make_operator(port), row)

        assert [call.user.count("NAME ") for call in port.of_kind("admission")] == [100, 100, 5]
        assert metadata["kg_extraction"]["admitted_names"] == 205
        assert len(rows[0]["kg_entities"]) == 205

    def test_the_reasons_for_rejected_names_are_in_the_run_metadata(self):
        port = lease_port(admission=decide_names(Unit_12="DROP|label", TenantCo="DROP|reference"))

        _, metadata = run(make_operator(port), lease_row())

        assert metadata["kg_extraction"]["rejected_names"] == 2
        assert metadata["kg_extraction"]["name_rejection_reasons"] == {"label": 1, "reference": 1}

    def test_one_failed_admission_batch_leaves_the_batches_around_it_decided(self):
        names = [f"Company {number}" for number in range(205)]
        row = lease_row()
        row["chunked_content"][0]["chunk"] = " ".join(f"{name} signs." for name in names)
        answer = (
            "".join(f'ENTITY|e{number}|4|{name}|company|"{name} signs."\n' for number, name in enumerate(names))
            + "NONE|4\nNONE|5\nEND\n"
        )
        calls = {"count": 0}

        def admission(user):
            calls["count"] += 1
            if calls["count"] == 2:
                raise TimeoutError("context limit")
            return keep_every_name(user)

        port = lease_port(extraction=lambda user: answer, admission=admission)

        rows, metadata = run(make_operator(port), row)

        assert len(port.of_kind("admission")) == 3
        assert len(rows[0]["kg_entities"]) == 105
        assert metadata["failed_docs_count"] == 1
        assert metadata["failed_docs"][0]["reason"].startswith("1 chunk(s) failed: admission_failed")

    def test_no_name_means_no_admission_call(self):
        port = lease_port(extraction=none_for_every_chunk)

        run(make_operator(port), lease_row())

        assert port.of_kind("admission") == []

    def test_names_that_differ_only_in_case_and_unicode_spaces_are_one_entity(self):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = (
            "General\u00a0Electric\u00a0Capital Corporation and General Electric Capital Corporation."
        )
        answer = (
            'ENTITY|e1|4|General Electric Capital Corporation|company|"General Electric Capital Corporation and"\n'
            'ENTITY|e1|4|General\u00a0Electric Capital Corporation|company|"General Electric Capital Corporation."\n'
            "NONE|4\nNONE|5\nEND\n"
        )

        rows, _ = run(make_operator(lease_port(extraction=lambda user: answer, admission=keep_every_name)), row)

        (entity,) = rows[0]["kg_entities"]
        assert len(entity["evidence"]) == 2 and all(item["quote_start"] is not None for item in entity["evidence"])

    def test_two_referents_with_one_name_in_one_answer_stay_apart(self):
        row = lease_row()
        row["chunked_content"][0]["chunk"] = "Alex Lee (tenant) pays. Alex Lee (guarantor) signs."
        answer = (
            'ENTITY|e1|4|Alex Lee|person|"Alex Lee (tenant) pays."\n'
            'ENTITY|e2|4|Alex Lee|person|"Alex Lee (guarantor) signs."\nNONE|4\nNONE|5\nEND\n'
        )

        rows, _ = run(make_operator(lease_port(extraction=lambda user: answer, admission=keep_every_name)), row)

        assert len(rows[0]["kg_entities"]) == 2

    def test_an_unlocated_name_is_left_out_with_a_warning(self):
        answer = 'ENTITY|e1|4|Ghost Corp|company|"Ghost Corp invented this."\nNONE|4\nNONE|5\nEND\n'

        rows, metadata = run(
            make_operator(lease_port(extraction=lambda user: answer, admission=keep_every_name)), lease_row()
        )

        assert rows[0]["kg_entities"] == []
        assert any("left out" in warning for warning in metadata["kg_extraction"]["warnings"])

    def test_an_upstream_hint_found_in_a_chunk_is_a_candidate_and_one_found_nowhere_is_not(self):
        port = lease_port(extraction=none_for_every_chunk, admission=keep_every_name)
        row = lease_row(entities=json.dumps({"ORG": ["TenantCo", "Nowhere Ltd"]}))

        rows, _ = run(make_operator(port), row)

        assert [entity["name"] for entity in rows[0]["kg_entities"]] == ["TenantCo"]


class TestCard:
    def test_a_failed_card_call_leaves_a_null_card_and_a_warning(self):
        def card(user):
            raise TimeoutError("down")

        rows, metadata = run(make_operator(lease_port(card=card)), lease_row())

        assert rows[0]["kg_document_card"] is None
        assert rows[0]["kg_facts"]
        assert any("card" in warning for warning in metadata["kg_extraction"]["warnings"])

    def test_a_party_or_date_the_call_was_not_shown_is_omitted_with_a_warning(self):
        answer = "KIND|lease\nTITLE|t\nSUMMARY|s\nPARTY|e1\nPARTY|e99\nDATE|f1\nDATE|f99\nEND\n"

        rows, metadata = run(make_operator(lease_port(card=lambda user: answer)), lease_row())

        card = rows[0]["kg_document_card"]
        assert len(card["party_entity_ids"]) == 1
        assert card["date_fact_ids"] == []
        assert len([w for w in metadata["kg_extraction"]["warnings"] if "card" in w]) == 3

    def test_a_document_type_is_the_card_kind(self):
        classes = FixedClasses({"lease": {"fields": []}})

        rows, _ = run(make_operator(lease_port(), classes), lease_row(document_type="lease"))

        assert rows[0]["kg_document_card"]["kind"] == "lease"

    def test_the_call_is_bounded_and_skipped_without_accepted_evidence(self):
        port = lease_port(extraction=none_for_every_chunk)

        rows, _ = run(make_operator(port), lease_row())

        assert port.of_kind("card") == [] and rows[0]["kg_document_card"] is None

    def test_the_input_of_a_long_document_is_bounded_in_chunk_order(self):
        count = 60
        row = lease_row()
        row["chunked_content"][0]["chunk"] = " ".join(f"Item {number} is blue." for number in range(count))
        answer = (
            "".join(f'FACT|f{number}|4|is|Item {number} is blue.|"Item {number} is blue."\n' for number in range(count))
            + "NONE|5\nEND\n"
        )
        port = lease_port(extraction=lambda user: answer)

        run(make_operator(port), row)

        card_input = port.of_kind("card")[0].user
        assert card_input.count("FACT f") == 40
        assert "Item 0 is blue." in card_input and "Item 59 is blue." not in card_input
