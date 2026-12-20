# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The one seam through which the graph arm adds to the baseline agent.

The baseline arm runs with no extension. An extension adds tools and a prompt fragment and changes nothing
else: the model, embeddings, base prompts, budgets and sources stay the same in both arms.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from docpipe.core.retrieval.agent.agent_tool import AgentTool
from docpipe.core.retrieval.domain.agent_run import AgentRunRequest


@dataclass(frozen=True, kw_only=True)
class AgentExtension:
    """Extra tools, built for each run, and the prompt text that explains them."""

    prompt_fragment: str
    tools_for_run: Callable[[AgentRunRequest], Sequence[AgentTool]]
