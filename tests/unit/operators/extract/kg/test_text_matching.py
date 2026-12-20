# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Quote matching ignores whitespace only and recovers spans in the raw chunk text."""

import pytest

from docpipe.core.operators.extract.kg.application.text_matching import contains_folded, locate_all, locate_quote

CHUNK = "Intro.\nThe Lessor  leases\tUnit 12\u00a0to the Lessee. The Lessor leases Unit 12 to the Lessee."


def test_whitespace_variation_returns_the_raw_span():
    span = locate_quote(chunk_text=CHUNK, quote="The Lessor leases Unit 12 to the Lessee.")
    assert span is not None
    start, end = span

    assert CHUNK[start:end] == "The Lessor  leases\tUnit 12\u00a0to the Lessee."
    assert start == 7


def test_every_occurrence_is_found():
    assert len(locate_all(chunk_text=CHUNK, quote="The Lessor leases Unit 12 to the Lessee.")) == 2


@pytest.mark.parametrize("quote", ["the lessor leases", "The Lessor leases Unit 13", "Fabricated sentence.", "  "])
def test_text_that_differs_beyond_whitespace_is_not_found(quote):
    assert locate_quote(chunk_text=CHUNK, quote=quote) is None


def test_no_break_space_name_matches_its_plain_space_form():
    assert locate_quote(
        chunk_text="General\u00a0Electric\u00a0Capital Corporation", quote="General Electric Capital Corporation"
    ) == (0, 36)
    assert contains_folded(text="General\u00a0Electric Capital", needle="general electric  capital")
