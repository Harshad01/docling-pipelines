# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the retrieval config section shape check."""

import logging

import pytest

from docpipe.core.retrieval.domain.config_section import mapping_section
from tests.unit.core.retrieval.config_shapes import NOT_A_MAPPING


def test_a_mapping_is_returned_as_is():
    section = {"neo4j": {"uri": "bolt://db:7687"}}

    assert mapping_section(value=section, name="retrieval.graph_stores") is section


def test_an_unset_section_is_empty_without_a_warning(caplog):
    with caplog.at_level(logging.WARNING):
        section = mapping_section(value=None, name="retrieval.graph_stores")

    assert section == {}
    assert caplog.text == ""


@pytest.mark.parametrize("value", NOT_A_MAPPING)
def test_a_non_mapping_is_empty_and_the_warning_names_only_the_section(*, value, caplog):
    with caplog.at_level(logging.WARNING):
        section = mapping_section(value=value, name="retrieval.graph_stores")

    assert section == {}
    assert "retrieval.graph_stores" in caplog.text
    assert "leaked" not in caplog.text
