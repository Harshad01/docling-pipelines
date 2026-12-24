# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the prompt host: prompts come from the files next to the agent code."""

from pathlib import Path

from docpipe.core.retrieval.agent import prompt_host
from docpipe.core.retrieval.agent.prompt_host import PromptHost


def test_the_system_prompt_names_both_baseline_tools_and_the_citation_format():
    prompt = PromptHost.system_prompt()

    assert "describe_library" in prompt
    assert "vector_search" in prompt
    assert "[doc:<document_id>]" in prompt
    assert '"incomplete": true' in prompt


def test_an_extension_fragment_is_appended_and_the_base_prompt_is_unchanged():
    base = PromptHost.system_prompt()

    extended = PromptHost.system_prompt(fragment="  Extra tools exist.\n")

    assert extended == f"{base}\n\nExtra tools exist."


def test_a_missing_or_blank_fragment_changes_nothing():
    assert PromptHost.system_prompt(fragment=None) == PromptHost.system_prompt(fragment="")


def test_the_synthesis_prompt_forbids_more_tool_use():
    assert "Stop using tools" in PromptHost.synthesis_prompt()


def test_prompts_are_files_in_the_prompts_directory_next_to_the_agent_code():
    directory = Path(prompt_host.__file__).parent / "prompts"

    assert sorted(path.name for path in directory.glob("*.md")) == [
        "graph.md",
        "synthesis.md",
        "system.md",
        "tool_reminder.md",
    ]
