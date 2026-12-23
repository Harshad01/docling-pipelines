# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Short quotes are extended to the one place that names what the fact is about, and to nothing else."""

import json

import pytest

from docpipe.core.operators.extract.kg.application.admission import MentionGroup
from docpipe.core.operators.extract.kg.application.document_structure import DocumentStructure
from docpipe.core.operators.extract.kg.application.entities import EntityIndex
from docpipe.core.operators.extract.kg.application.evidence import build_evidence
from docpipe.core.operators.extract.kg.application.facts import build_facts
from docpipe.core.operators.extract.kg.application.quote_extension import QuoteExtender
from docpipe.core.operators.extract.kg.domain.models import SOURCE_OPEN, SOURCE_STRUCTURE, FactClaim, Mention
from docpipe.core.operators.graph.domain.models import SourceChunk

RACK = "Wine Rack"
ROWS = [
    "1., Description = Wine Rack. 1., Qty = 2,00. 1., Net price = 27,00",
    "2., Description = Oak Table. 2., Qty = 2,00. 2., Net price = 90,00",
]
COLUMNS = (("Description", ""), ("Qty", ""), ("Net price", ""))
LEFT, RIGHT = {"l": 100, "r": 300}, {"l": 600, "r": 800}


class FormStructure(DocumentStructure):
    """Element texts by ref, for a form written by hand."""

    def element_text(self, *, ref: str) -> str:
        return ref


def form_chunk(*elements: tuple[str, dict | None]) -> SourceChunk:
    """Return a chunk of one region. Each element is a text and its horizontal position, from top to bottom."""
    listed = []
    for number, (text, sides) in enumerate(elements):
        box = {"page_no": 1, "t": 1000 - 10 * number, "coord_origin": "BOTTOMLEFT", **(sides or {})}
        listed.append({"ref": text, "label": "text", "region_ref": "#/groups/0", "provenance": [box] if sides else []})
    return SourceChunk(0, "\n".join(text for text, _ in elements), 0, (), {"elements": listed})


def claim(
    *,
    chunk: SourceChunk,
    statement: str,
    quote: str,
    about: tuple[str, ...] = (),
    literals: tuple[tuple[str, str], ...] = (),
    source: str = SOURCE_OPEN,
) -> FactClaim:
    return FactClaim(
        statement=statement,
        predicate="states",
        roles=tuple(zip(("subject", "other"), about, strict=False)),
        literals=literals,
        time=None,
        evidence=build_evidence(document_id="doc", chunk=chunk, quote=quote),
        source=source,
        chunk_sequence_number=0,
    )


def check(*, chunk, statement, quote, about=None, also=(), things=(), words=None, rows=()):
    """Return the finished fact. `things` are admitted names, `words` maps other names to why they were dropped."""
    index = EntityIndex()
    for name, reason in {**dict.fromkeys(things), **(words or {})}.items():
        mention = Mention(name, name, None, build_evidence(document_id="doc", chunk=chunk, quote=name), SOURCE_OPEN)
        group = MentionGroup(key=name, document_id="doc", mentions=[mention])
        group.admitted, group.drop_reason = reason is None, reason
        index.groups_by_ref[name] = group
        if group.admitted:
            index.surfaces[group.entity_id] = [name]
    claims = [claim(chunk=chunk, statement=row, quote=row, literals=COLUMNS, source=SOURCE_STRUCTURE) for row in rows]
    extender = QuoteExtender(chunks=[chunk], structure=FormStructure(chunks=(chunk,), document=None), claims=claims)
    asked = claim(chunk=chunk, statement=statement, quote=quote, about=(*filter(None, [about]), *also))
    found = build_facts(document_id="doc", claims=[asked], index=index, fields=(), extender=extender).facts[0].record
    evidence = found["evidence"][0]
    if evidence["quote_start"] is not None:
        assert chunk.text[evidence["quote_start"] : evidence["quote_end"]] == evidence["quote"]
    return found


def table_chunk(*rows: str) -> SourceChunk:
    return SourceChunk(0, ". ".join(rows), 0, ())


class TestTableRow:
    def test_the_quote_becomes_the_row_that_names_the_product(self):
        fact = check(
            chunk=table_chunk(*ROWS),
            statement="Wine Rack has quantity 2,00.",
            quote="Qty = 2,00",
            about=RACK,
            words={RACK: "label"},
            rows=ROWS,
        )

        assert fact["flag_reasons"] == []
        assert fact["evidence"][0]["quote"] == ROWS[0]
        assert json.loads(fact["attributes_json"])["literals"] == {"subject": RACK}

    @pytest.mark.parametrize(
        ("statement", "quote"),
        [
            ("Wine Rack has net price 90,00.", "Net price = 90,00"),
            ("Wine Rack has net price 27,00.", "Qty = 2,00"),
            ("Wine Rack has net price 2,00.", "Qty = 2,00"),
            ("Wine Rack has quantity 2.", "Net price = 2"),
            ("Oak Table has price 27,00.", "27,00. 2., Description ="),
        ],
        ids=["value of another row", "value missing", "value of another column", "half a number", "across two rows"],
    )
    def test_a_value_is_never_supplied_by_the_extension(self, statement, quote):
        fact = check(
            chunk=table_chunk(*ROWS),
            statement=statement,
            quote=quote,
            about="Oak Table" if "Oak" in statement else RACK,
            words={RACK: "label", "Oak Table": "label"},
            rows=ROWS,
        )

        assert "role_not_in_quote" in fact["flag_reasons"]
        assert fact["evidence"][0]["quote"] == quote

    def test_two_rows_that_both_fit_are_ambiguous(self):
        rows = [ROWS[0], ROWS[0].replace("27,00", "31,00")]

        fact = check(
            chunk=table_chunk(*rows),
            statement="Wine Rack has quantity 2,00.",
            quote="Qty = 2,00",
            about=RACK,
            things=[RACK],
            rows=rows,
        )

        assert fact["flag_reasons"] == ["role_not_in_quote"]

    def test_a_number_inside_the_name_needs_no_place_in_the_quote(self):
        row = "1., Description = 60 Inch Table. 1., Qty = 2,00"

        fact = check(
            chunk=table_chunk(row),
            statement="60 Inch Table has quantity 2,00.",
            quote="Qty = 2,00",
            about="60 Inch Table",
            words={"60 Inch Table": "label"},
            rows=[row],
        )

        assert fact["flag_reasons"] == []

    def test_a_number_inside_the_name_does_not_prove_a_value(self):
        row = "Description = PC with 1 TB disk. Qty = 4,00"

        fact = check(
            chunk=table_chunk(row),
            statement="PC with 1 TB disk has quantity 1,00.",
            quote="Qty = 4,00",
            about="PC with 1 TB disk",
            words={"PC with 1 TB disk": "label"},
            rows=[row],
        )

        assert "role_not_in_quote" in fact["flag_reasons"]

    @pytest.mark.parametrize(
        ("quote", "reasons"),
        [
            ("Qty = 2,00. 1., Net price = 27,00. 2., Description = Oak Table", ["quote_joins_row_parts"]),
            (f"{ROWS[0]}. 2., Description = Oak Table", []),
        ],
        ids=["parts of two rows", "one complete row"],
    )
    def test_the_end_of_one_row_and_the_start_of_the_next_support_nothing(self, quote, reasons):
        fact = check(
            chunk=table_chunk(*ROWS),
            statement="Oak Table has net price 27,00.",
            quote=quote,
            about="Oak Table",
            words={"Oak Table": "label"},
            rows=ROWS,
        )

        assert fact["flag_reasons"] == reasons

    @pytest.mark.parametrize(
        ("quote", "reasons"),
        [
            ("Qty = 2,00. 1., Net price = 27,00. 2., Description = Oak Table", ["quote_joins_row_parts"]),
            ("2., Description = Oak Table. 2., Qty = 5,00", []),
        ],
        ids=["two rows", "one row"],
    )
    def test_rows_cut_by_the_end_of_a_chunk_are_told_apart_by_their_columns(self, quote, reasons):
        header = {"column_header": True, "start_row": 0}
        cells = [
            {**header, "text": name, "start_col": at, "end_col": at + 1}
            for at, (name, _) in enumerate(COLUMNS, start=1)
        ]
        structure = {
            "elements": [{"ref": "#/tables/0", "label": "table"}],
            "tables": [{"ref": "#/tables/0", "num_rows": 3, "cells": cells}],
        }
        text = "Qty = 2,00. 1., Net price = 27,00. 2., Description = Oak Table. 2., Qty = 5,00"

        fact = check(
            chunk=SourceChunk(0, text, 0, (), structure),
            statement="Oak Table is listed.",
            quote=quote,
            about="Oak Table",
            words={"Oak Table": "label"},
        )

        assert fact["flag_reasons"] == reasons


class TestFormBlock:
    PARTIES = ("Palmer Ltd", "Rios Group")

    def owner_of_the_number(self, *, name: str, sides: tuple) -> dict:
        columns = zip((*self.PARTIES, "Tax Id: 924-71"), sides, strict=True)
        return check(
            chunk=form_chunk(*columns),
            statement=f"{name} has Tax Id 924-71.",
            quote="Tax Id: 924-71",
            about=name,
            things=self.PARTIES,
        )

    def test_the_number_belongs_to_the_party_above_it_in_the_same_column(self):
        fact = self.owner_of_the_number(name="Palmer Ltd", sides=(LEFT, RIGHT, LEFT))

        assert fact["flag_reasons"] == []
        assert fact["evidence"][0]["quote"].startswith("Palmer Ltd")

    def test_the_party_of_the_other_column_does_not_get_the_number(self):
        fact = self.owner_of_the_number(name="Rios Group", sides=(LEFT, RIGHT, LEFT))

        assert fact["flag_reasons"] == ["role_not_in_quote"]

    @pytest.mark.parametrize(
        "sides",
        [(LEFT, LEFT, LEFT), (None, None, None), (None, RIGHT, None), (LEFT, {"l": 600}, LEFT)],
        ids=["one column", "no positions", "some positions", "incomplete position"],
    )
    def test_two_parties_above_the_number_are_ambiguous(self, sides):
        fact = self.owner_of_the_number(name="Palmer Ltd", sides=sides)

        assert fact["flag_reasons"] == ["role_not_in_quote"]

    def test_a_second_party_below_the_number_can_be_its_owner(self):
        fact = check(
            chunk=form_chunk(("Acme Corp", LEFT), ("Buyer Tax Id: 99-9", LEFT), ("Buyer: Beta LLC", LEFT)),
            statement="Acme Corp has Tax Id 99-9.",
            quote="Buyer Tax Id: 99-9",
            about="Acme Corp",
            things=["Acme Corp", "Beta LLC"],
        )

        assert fact["flag_reasons"] == ["role_not_in_quote"]


class TestSentence:
    @pytest.mark.parametrize(
        ("text", "subject", "accepted"),
        [
            ("Acme Corp pays a fee of 50 EUR.", "Acme Corp", True),
            ("Acme Corp is the seller. The fee is 50 EUR.", "Acme Corp", False),
            ("Acme Corp and Beta LLC share a fee of 50 EUR.", "Acme Corp", False),
            (
                "\u9752\u6728\u5546\u4e8b\u304c\u58f2\u4e3b\u3067\u3059\u3002\u6599\u91d1\u306f 50 EUR.",
                "\u9752\u6728\u5546\u4e8b",
                False,
            ),
        ],
        ids=["one sentence", "next sentence", "two parties", "sentence end without a space"],
    )
    def test_only_the_own_sentence_can_name_the_subject(self, text, subject, accepted):
        fact = check(
            chunk=SourceChunk(0, text, 0, ()),
            statement=f"{subject}: 50 EUR",
            quote="50 EUR",
            about=subject,
            things=[subject, "Beta LLC"],
        )

        assert (fact["disposition"] == "accepted") is accepted


class TestWords:
    def with_reason(self, reason: str, *, quote: str) -> dict:
        return check(
            chunk=SourceChunk(0, "The buyer pays 500.\nThe rest is due later.", 0, ()),
            statement="The buyer pays 500.",
            quote=quote,
            about="The buyer",
            words={"The buyer": reason},
        )

    def test_a_participant_that_is_no_entity_stays_as_words(self):
        fact = self.with_reason("label", quote="The buyer pays 500.")

        assert fact["disposition"] == "accepted" and fact["roles"] == [] and fact["anchor_kind"] == "document"
        assert json.loads(fact["attributes_json"])["diagnostics"]["rejected_roles"][0]["surface"] == "The buyer"

    @pytest.mark.parametrize("reason", ["reference", "blank"])
    def test_a_pronoun_or_an_empty_field_flags_the_fact(self, reason):
        assert self.with_reason(reason, quote="The buyer pays 500.")["flag_reasons"] == ["unresolved_role"]

    def test_words_follow_the_same_order_rule_as_entities(self):
        text = "Acme Corp pays the buyer."
        fact = check(
            chunk=SourceChunk(0, text, 0, ()),
            statement="The buyer pays Acme Corp.",
            quote=text,
            about="The buyer",
            things=["Acme Corp"],
            words={"The buyer": "label"},
            also=["Acme Corp"],
        )

        assert fact["flag_reasons"] == ["role_order_unsupported"]

    def test_the_words_must_be_in_the_quote(self):
        fact = check(
            chunk=SourceChunk(0, "The tenant pays 500.", 0, ()),
            statement="The buyer pays 500.",
            quote="The tenant pays 500.",
            about="The buyer",
            words={"The buyer": "label"},
        )

        assert fact["flag_reasons"] == ["role_not_in_quote"]
