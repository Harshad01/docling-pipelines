# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Admission of names that code found in native structure, in batches where one batch can fail."""

from docpipe.core.operators.extract.kg.application.admission import admit
from docpipe.core.operators.extract.kg.domain.models import SOURCE_STRUCTURE, Mention
from docpipe.core.operators.graph.domain.models import Evidence
from tests.unit.operators.extract.kg.fakes import keep_every_name
from tests.unit.operators.extract.kg.notation import as_json


def native_company(number: int) -> Mention:
    """A row-header name of a native table. Names 0-99, 100-199 and 200-249 sit in chunks 0, 1 and 2."""
    name = f"Company {number}"
    evidence = Evidence("doc", number // 100, name, 0, len(name), ("#/tables/0",))
    return Mention(
        ref=f"structure:#/tables/0:{number}:0", name=name, entity_type=None, evidence=evidence, source=SOURCE_STRUCTURE
    )


def test_native_companies_around_a_failed_middle_batch_are_still_admitted():
    asked = []

    def ask(*, system: str, user: str, answer_format: dict) -> str:
        asked.append(user)
        if len(asked) == 2:
            raise TimeoutError("context limit")
        return as_json(kind="admission", notation=keep_every_name(user))

    result = admit(document_id="doc", mentions=[native_company(number) for number in range(250)], aliases=[], ask=ask)

    assert result.calls == 3
    assert [group.admitted for group in result.groups].count(True) == 150
    assert {group.admitted for group in result.groups[100:200]} == {None}
    assert set(result.failed_chunks) == {1}
