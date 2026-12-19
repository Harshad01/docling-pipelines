# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The recorded docling-serve 1.38.2 results load under the locked docling-core."""

import pytest
from docling_core.types.doc import DoclingDocument

from tests.fixtures.docling_structure import FIXTURE_DIR, content_json, load_result

FIXTURE_NAMES = sorted(path.name.removesuffix(".result.json") for path in FIXTURE_DIR.glob("*.result.json"))


def test_every_recorded_document_is_present():
    assert FIXTURE_NAMES == [
        "bill.pdf",
        "checklist.docx",
        "contract.pdf",
        "invoice.pdf",
        "page.html",
        "sales.pptx",
        "stock.xlsx",
        "table.pdf",
    ]


@pytest.mark.parametrize("name", FIXTURE_NAMES)
def test_schema_1_11_json_loads_with_the_locked_docling_core(name):
    document = DoclingDocument.model_validate_json(content_json(name))

    assert load_result(name)["document"]["json_content"]["version"] == "1.11.0"
    assert document.texts or document.tables


@pytest.mark.parametrize("name", FIXTURE_NAMES)
def test_result_has_confidence_beside_the_document_and_both_artifacts(name):
    result = load_result(name)

    assert "confidence" in result
    assert {"json_content", "doclang_content"} <= result["document"].keys()
