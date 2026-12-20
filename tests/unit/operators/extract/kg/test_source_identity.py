# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""A result whose records contradict their row is rejected instead of published."""

import copy

import pytest

from docpipe.core.operators.extract.kg.application.source_identity import find_identity_problem
from docpipe.core.operators.extract.kg.domain.results import DocumentResult
from tests.unit.operators.extract.kg import prompt_examples as examples
from tests.unit.operators.extract.kg.fakes import ScriptedPort, decide_names, lease_row, make_operator, run


def lease_result() -> DocumentResult:
    port = ScriptedPort(
        extraction=lambda user: examples.LEASE_ANSWER,
        admission=decide_names(Lessor="DROP|label", Lessee="DROP|label"),
        card=lambda user: examples.CARD_ANSWER,
    )
    rows, _ = run(make_operator(port), lease_row())
    row = rows[0]
    return DocumentResult(entities=row["kg_entities"], facts=row["kg_facts"], aliases=row["kg_aliases"])


def test_a_consistent_result_has_no_problem():
    assert find_identity_problem(document_id="lease", sequences={4, 5}, result=lease_result()) is None


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        (lambda r: r.facts[0].update(document_id="other"), "a record names another document"),
        (lambda r: r.aliases[0].update(document_id="other"), "a record names another document"),
        (lambda r: r.facts[0]["evidence"][0].update(document_id="other"), "evidence names another document"),
        (lambda r: r.entities[0]["evidence"][0].update(chunk_sequence_number=99), "a chunk the row does not have"),
        (lambda r: r.aliases[0]["evidence"].update(document_id="other"), "evidence names another document"),
    ],
)
def test_a_contradicting_id_or_chunk_is_reported(mutate, expected):
    result = copy.deepcopy(lease_result())
    mutate(result)

    problem = find_identity_problem(document_id="lease", sequences={4, 5}, result=result)

    assert problem is not None and problem.startswith("source_identity_mismatch") and expected in problem
