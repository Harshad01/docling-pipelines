# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""What a tool of the agent loop looks like: a schema for the model and a bounded call."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from docpipe.core.operators.graph.domain.read_contract import CallDeadline

INVALID_ARGUMENTS = "invalid_arguments"
UNKNOWN_TOOL = "unknown_tool"
TOOL_BUDGET_EXHAUSTED = "tool_budget_exhausted"


@dataclass(frozen=True)
class ToolOutcome:
    """The result of one tool call.

    ``items`` are JSON-ready records. ``reasons`` use the bounded reason codes of the graph read contract.
    ``error`` is set only for a call that did not run, and holds a fixed code, never an input or exception text.
    """

    items: Sequence[Mapping[str, Any]] = ()
    incomplete: bool = False
    reasons: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    error: str | None = None

    @classmethod
    def failed(cls, *, error: str) -> "ToolOutcome":
        """A call that was refused before it ran."""
        return cls(error=error)

    def to_json(self) -> str:
        """Serialize the envelope that the model reads."""
        if self.error is not None:
            return json.dumps({"error": self.error})
        envelope: dict[str, Any] = {"items": list(self.items), "incomplete": self.incomplete, "reasons": self.reasons}
        if self.notes:
            envelope["notes"] = self.notes
        return json.dumps(envelope)


class ToolRunner(Protocol):
    """A bounded tool call: the model's raw arguments in, an outcome out."""

    def __call__(self, *, raw_arguments: Mapping[str, Any], deadline: CallDeadline) -> ToolOutcome: ...


class TypedHandler(Protocol):
    """The body of a typed tool. It only sees arguments that already passed validation."""

    def __call__(self, *, arguments: Any, deadline: CallDeadline) -> ToolOutcome: ...


@dataclass(frozen=True, kw_only=True)
class AgentTool:
    """One function the model may call. ``run`` blocks, so the loop calls it in a worker thread."""

    name: str
    description: str
    parameters: Mapping[str, Any]
    run: ToolRunner

    @classmethod
    def typed(
        cls,
        *,
        name: str,
        description: str,
        arguments: type[BaseModel],
        handler: TypedHandler,
    ) -> "AgentTool":
        """Build a tool whose arguments are validated by a Pydantic model, which also supplies the schema.

        Arguments that fail validation get ``invalid_arguments`` and the handler never runs. The error does not
        repeat what the model sent.
        """

        def run(*, raw_arguments: Mapping[str, Any], deadline: CallDeadline) -> ToolOutcome:
            try:
                parsed = arguments.model_validate(raw_arguments)
            except ValidationError:
                return ToolOutcome.failed(error=INVALID_ARGUMENTS)
            return handler(arguments=parsed, deadline=deadline)

        schema = arguments.model_json_schema()
        schema.pop("title", None)
        return cls(name=name, description=description, parameters=schema, run=run)

    def as_schema(self) -> dict[str, Any]:
        """The function tool entry sent to the model."""
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": dict(self.parameters)},
        }
