# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the citation guard."""

import pytest

from docpipe.core.retrieval.agent.citation_guard import CitationGuard

RETRIEVED = {"doc-1", "doc-2"}


def guard(text: str):
    return CitationGuard.apply(text=text, retrieved_document_ids=RETRIEVED)


def test_citations_of_retrieved_documents_are_kept():
    answer = guard("It is red [doc:doc-1] and round [doc: doc-2 ].")

    assert (answer.text, answer.rejected) == ("It is red [doc:doc-1] and round [doc: doc-2 ].", 0)


def test_a_citation_of_a_document_no_tool_returned_is_removed_with_its_space():
    answer = guard("It is red [doc:doc-1] and blue [doc:invented].")

    assert (answer.text, answer.rejected) == ("It is red [doc:doc-1] and blue.", 1)


def test_every_invented_citation_is_counted():
    answer = guard("A [doc:x] B [doc:y][doc:doc-1] C [doc:x]")

    assert (answer.text, answer.rejected) == ("A B[doc:doc-1] C", 3)


def test_text_without_citations_is_unchanged():
    assert guard("No sources here.").rejected == 0


def test_nothing_is_retrieved_so_every_citation_goes():
    answer = CitationGuard.apply(text="Claim [doc:doc-1].", retrieved_document_ids=set())

    assert (answer.text, answer.rejected) == ("Claim.", 1)


def test_a_combined_citation_is_kept_when_every_document_was_retrieved():
    answer = guard("Both agree [doc:doc-1, doc:doc-2] and [doc: doc-1,doc-2 ].")

    assert (answer.text, answer.rejected) == ("Both agree [doc:doc-1, doc:doc-2] and [doc: doc-1,doc-2 ].", 0)


def test_a_combined_citation_with_an_invented_document_is_removed_whole():
    answer = guard("Both agree [doc:doc-1, doc:invented].")

    assert (answer.text, answer.rejected) == ("Both agree.", 1)


CHUNKS = {("doc-1", 0), ("doc-1", 3)}


def guard_with_chunks(text: str):
    return CitationGuard.apply(text=text, retrieved_document_ids=RETRIEVED, retrieved_chunks=CHUNKS)


def test_a_chunk_citation_of_a_delivered_chunk_is_kept():
    answer = guard_with_chunks("Supplied [chunk:doc-1:3] and again [chunk: doc-1:0 ].")

    assert (answer.text, answer.rejected) == ("Supplied [chunk:doc-1:3] and again [chunk: doc-1:0 ].", 0)


def test_a_chunk_citation_of_a_chunk_nobody_delivered_is_removed():
    answer = guard_with_chunks("Supplied [chunk:doc-1:9] and [chunk:doc-2:0] and [chunk:doc-1:x].")

    assert (answer.text, answer.rejected) == ("Supplied and and.", 3)


def test_the_baseline_arm_accepts_no_chunk_citation_at_all():
    answer = guard("Claim [chunk:doc-1:0].")

    assert (answer.text, answer.rejected) == ("Claim.", 1)


def test_a_chunk_citation_does_not_make_the_document_form_valid():
    answer = guard_with_chunks("Claim [doc:doc-1:0].")

    assert (answer.text, answer.rejected) == ("Claim.", 1)


def test_a_combined_citation_mixes_both_forms_and_needs_all_of_them():
    kept = guard_with_chunks("Both [doc:doc-1, chunk:doc-1:3].")
    dropped = guard_with_chunks("Both [doc:doc-1, chunk:doc-1:4].")

    assert (kept.text, kept.rejected) == ("Both [doc:doc-1, chunk:doc-1:3].", 0)
    assert (dropped.text, dropped.rejected) == ("Both.", 1)


def test_a_chunk_number_written_in_non_ascii_digits_is_not_a_citation_of_the_chunk():
    answer = guard_with_chunks("Supplied [chunk:doc-1:\u0660].")

    assert (answer.text, answer.rejected) == ("Supplied.", 1)


@pytest.mark.parametrize(
    "text",
    [
        "Write 【doc: first, then [doc:d1].",
        "Write [doc: first, then 【doc:d1】 and [doc:d1].",
        "Write [doc: first, then [doc:d1] and 【doc:d1】.",
    ],
)
def test_an_opening_bracket_without_its_partner_does_not_swallow_a_valid_citation(text):
    guarded = CitationGuard.apply(text=text, retrieved_document_ids={"d1"})

    assert (guarded.text, guarded.rejected) == (text, 0)


def test_a_citation_in_other_brackets_is_checked_as_well():
    guarded = CitationGuard.apply(text="Acme【doc:d1】 and Beta【doc:set-1】.", retrieved_document_ids={"d1"})

    assert (guarded.text, guarded.rejected) == ("Acme【doc:d1】 and Beta.", 1)
