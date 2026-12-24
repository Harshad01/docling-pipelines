# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The graph prompt fragment and the graph tools guide agree with the generated tool schemas."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from docpipe.core.operators.graph.domain.read_contract import GRAPH_TOOL_NAMES, CallDeadline, RecordBudget
from docpipe.core.retrieval.agent import prompt_host
from docpipe.core.retrieval.agent.prompt_host import PromptHost
from docpipe.core.retrieval.agent.tool_graph import build_graph_tools

REPOSITORY = Path(__file__).resolve().parents[5]
GUIDE = REPOSITORY / "docs" / "guides" / "RETRIEVAL_GRAPH_TOOLS_GUIDE.md"
SCHEMAS = build_graph_tools(
    target_resolver=lambda graph_id: None, deadline=CallDeadline.start(), budget=RecordBudget()
).schemas


def _section(*, heading: str) -> str:
    text = GUIDE.read_text(encoding="utf-8")
    match = re.search(rf"^### `{heading}`\n(.*?)(?=^### |^## |\Z)", text, re.DOTALL | re.MULTILINE)
    assert match, heading
    return match.group(1)


class TestPromptFragment:
    def test_the_fragment_is_one_file_next_to_the_other_prompts(self):
        prompts = Path(prompt_host.__file__).parent / "prompts"

        assert (prompts / "graph.md").is_file()
        assert {path.name for path in prompts.iterdir()} == {
            "system.md",
            "synthesis.md",
            "graph.md",
            "tool_reminder.md",
        }

    def test_the_fragment_names_all_five_tools_and_their_selectors(self):
        text = PromptHost.graph_fragment()

        for tool in GRAPH_TOOL_NAMES:
            assert tool in text
        for argument in ("graph_id", "fact_ids", "document_id", "chunk_sequence_number", "neighbors"):
            assert argument in text

    def test_every_snake_case_word_of_the_fragment_is_a_known_name(self):
        known = {name for schema in SCHEMAS.values() for name in schema["properties"]}
        known |= set(GRAPH_TOOL_NAMES) | {"describe_library", "vector_search"}
        known |= {"entity_id", "fact_id", "document_id", "chunk_sequence_number", "fact_ids", "graph_id"}

        words = set(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", PromptHost.graph_fragment()))

        assert words <= known

    def test_the_fragment_states_both_citation_forms_and_the_completeness_rule(self):
        text = PromptHost.graph_fragment()

        assert "[doc:<document_id>]" in text
        assert "[chunk:<document_id>:<chunk_sequence_number>]" in text
        assert "incomplete" in text

    def test_the_vector_hit_line_requires_verified_sequence_provenance(self):
        text = PromptHost.graph_fragment()
        (line,) = [line for line in text.splitlines() if "vector" in line and "get_chunk_context" in line]

        assert "verified" in line
        assert "index mapping" in line
        assert "chunk_sequence_number" in line

    def test_the_base_prompt_is_unchanged_without_a_fragment(self):
        assert "graph" not in PromptHost.system_prompt().lower()


class TestGuideMatchesTheSchemas:
    @pytest.mark.parametrize("tool", GRAPH_TOOL_NAMES)
    def test_each_tool_section_lists_exactly_the_schema_arguments(self, tool):
        section = _section(heading=tool)
        listed = set(re.findall(r"^\| `([a-z_]+)` \|", section, re.MULTILINE))

        assert listed == set(SCHEMAS[tool]["properties"])

    @pytest.mark.parametrize("tool", GRAPH_TOOL_NAMES)
    def test_required_arguments_are_marked_required(self, tool):
        section = _section(heading=tool)
        required = set(SCHEMAS[tool]["required"])
        marked = set(re.findall(r"^\| `([a-z_]+)` \| [^|]+\| required \|", section, re.MULTILINE))

        assert marked == required

    @pytest.mark.parametrize(
        ("tool", "argument"),
        [
            ("find_entities", "limit"),
            ("expand_entity", "limit"),
            ("find_path", "limit"),
            ("get_chunk_context", "neighbors"),
        ],
    )
    def test_defaults_and_maxima_match(self, tool, argument):
        schema = SCHEMAS[tool]["properties"][argument]
        row = re.search(rf"^\| `{argument}` \|(.*)$", _section(heading=tool), re.MULTILINE)

        assert row is not None
        assert f"default {schema['default']}" in row.group(1)
        assert f"max {schema['maximum']}" in row.group(1)

    def test_the_guide_lists_the_conditional_availability_and_the_reason_codes(self):
        text = GUIDE.read_text(encoding="utf-8")

        for reason in (
            "result_limit",
            "fanout_limit",
            "candidate_limit",
            "output_limit",
            "deadline",
            "unavailable",
            "source_unavailable",
        ):
            assert f"`{reason}`" in text
        assert "native tool" in text
        assert "graph_id" in text

    def test_every_relative_link_of_the_guide_resolves(self):
        text = GUIDE.read_text(encoding="utf-8")

        for target in re.findall(r"\]\((?!https?:|#)([^)#]+)", text):
            assert (GUIDE.parent / target).exists(), target
