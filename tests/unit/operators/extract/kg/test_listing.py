# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""`docling-pipelines --list-operators --verbose` shows kg_extract with its outputs and ten settings."""

import re
import sys
from unittest.mock import patch

from docpipe.cli.docpipe_cli import main


def listing(capsys) -> str:
    with patch.object(sys, "argv", ["docling-pipelines", "--list-operators", "--verbose"]):
        main()
    return capsys.readouterr().out


def test_the_verbose_listing_describes_the_operator(capsys):
    block = listing(capsys).split("Operator: Knowledge Extraction (kg_extract)")[1].split("Operator: ")[0]

    assert "Category: Extract" in block and "Owner: docpipe" in block
    assert "Output Features (5):" in block
    assert re.search(r"Configuration Parameters \(10\):", block)
    for name in ("provider", "model_name", "batch_chars", "kg_facts", "kg_document_card"):
        assert name in block


def test_the_summary_listing_names_the_operator(capsys):
    with patch.object(sys, "argv", ["docling-pipelines", "--list-operators"]):
        main()

    assert "kg_extract" in capsys.readouterr().out
