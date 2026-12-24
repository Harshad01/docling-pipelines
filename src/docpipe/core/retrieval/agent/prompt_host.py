# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Loads the agent's prompts from the files in ``prompts/`` next to this module."""

from functools import cache
from pathlib import Path

_PROMPT_DIRECTORY = Path(__file__).parent / "prompts"


class PromptHost:
    """Serves the system prompt, with an optional extension fragment, and the synthesis instruction."""

    @staticmethod
    def system_prompt(*, fragment: str | None = None) -> str:
        """Return the system prompt, followed by ``fragment`` when an extension adds one."""
        base = PromptHost._read(name="system")
        return base if not fragment else f"{base}\n\n{fragment.strip()}"

    @staticmethod
    def graph_fragment() -> str:
        """Return the fragment that explains the graph tools; only the graph arm adds it."""
        return PromptHost._read(name="graph")

    @staticmethod
    def tool_reminder() -> str:
        """Return the reminder for a model that replied before it called any tool."""
        return PromptHost._read(name="tool_reminder")

    @staticmethod
    def synthesis_prompt() -> str:
        """Return the instruction that ends exploration and asks for the final answer."""
        return PromptHost._read(name="synthesis")

    @staticmethod
    @cache
    def _read(*, name: str) -> str:
        return (_PROMPT_DIRECTORY / f"{name}.md").read_text(encoding="utf-8").strip()
