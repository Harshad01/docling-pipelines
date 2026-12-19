# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Loaders for the docling-serve 1.38.2 results recorded in this folder.

Each `<source file name>.result.json` is the v1 convert result of that source file (kept in `sources/`),
requested with the `json` and `doclang` formats. See README.md for how they were recorded.
"""

import json
from pathlib import Path
from typing import Any

from docling_core.types.doc import DoclingDocument

FIXTURE_DIR = Path(__file__).parent


def load_result(name: str) -> dict[str, Any]:
    """Return the recorded v1 convert result for a source file name such as `invoice.pdf`."""
    return json.loads((FIXTURE_DIR / f"{name}.result.json").read_text())


def load_document(name: str) -> DoclingDocument:
    """Return the recorded `DoclingDocument` of a source file."""
    return DoclingDocument.model_validate(load_result(name)["document"]["json_content"])


def content_json(name: str) -> str:
    """Return the recorded Docling JSON as the string the extract operator stores in `content_json`."""
    return json.dumps(load_result(name)["document"]["json_content"])


def doclang(name: str) -> str:
    """Return the recorded DocLang text of a source file."""
    return load_result(name)["document"]["doclang_content"]
