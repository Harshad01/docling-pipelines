# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""A scripted inference port: answers come from the test, no model is called."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from docpipe.core.ports.document_class_provider import DocumentClassProvider
from docpipe.core.ports.llm_inference_port import LLMInferencePort
from tests.unit.operators.extract.kg.notation import as_json

_KINDS = {
    "You extract facts": "extraction",
    "You decide which candidate": "admission",
    "You classify the layout": "table_shape",
    "You write a short card": "card",
}


@dataclass(frozen=True)
class Call:
    """One call the operator made."""

    kind: str
    user: str
    settings: dict[str, Any]


class ScriptedPort(LLMInferencePort):
    """Answers each call with the handler of its kind, and records it. A kind without a handler is a test error.

    Handlers write their answers in the notation of `notation.py`.
    """

    def __init__(self, **handlers: Callable[[str], str]) -> None:
        self._handlers = handlers
        self.calls: list[Call] = []

    def chat(self, *, messages: list[dict[str, str]], **kwargs: Any) -> str:
        system, user = messages[0]["content"], messages[1]["content"]
        kind = next(name for start, name in _KINDS.items() if system.startswith(start))
        self.calls.append(Call(kind, user, kwargs))
        if kind not in self._handlers:
            msg = f"Unexpected {kind} call"
            raise AssertionError(msg)
        return as_json(kind=kind, notation=self._handlers[kind](user))

    def generate(self, *, prompt: str, **kwargs: Any) -> str:
        raise AssertionError("The operator only chats")

    def of_kind(self, kind: str) -> list[Call]:
        """Return the recorded calls of one kind."""
        return [call for call in self.calls if call.kind == kind]


class FixedClasses(DocumentClassProvider):
    """Class schemas given by the test."""

    def __init__(self, schemas: dict[str, dict] | None = None, *, fail: bool = False) -> None:
        self._schemas = schemas or {}
        self._fail = fail

    def get_document_types(self) -> dict[str, str]:
        return {name: name for name in self._schemas}

    def get_schema_templates(self, *, document_types: list[str]) -> dict[str, dict]:
        if self._fail:
            raise OSError("no classes")
        return {name: self._schemas[name] for name in document_types if name in self._schemas}


def chunk_numbers(user: str) -> list[int]:
    """Return the numbers of the chunks an extraction message holds."""
    return [int(number) for number in re.findall(r"^<<CHUNK (\d+)>>$", user, flags=re.MULTILINE)]


def none_for_every_chunk(user: str) -> str:
    """Answer an extraction call: nothing to extract in any chunk."""
    return "".join(f"NONE|{number}\n" for number in chunk_numbers(user)) + "END\n"


def drop_every_name(user: str) -> str:
    """Answer an admission call: no candidate is a specific thing."""
    return "".join(f"DROP|{name}|label\n" for name in re.findall(r"^NAME (\w+):", user, flags=re.MULTILINE)) + "END\n"


def keep_every_name(user: str) -> str:
    """Answer an admission call: every candidate is a specific thing of an unknown kind."""
    return "".join(f"KEEP|{name}|thing\n" for name in re.findall(r"^NAME (\w+):", user, flags=re.MULTILINE)) + "END\n"


def headed_tables(user: str) -> str:
    """Answer a table-shape call: every table has its own header."""
    return "".join(f"SHAPE|{name}|headed\n" for name in re.findall(r"^TABLE (\w+)", user, flags=re.MULTILINE)) + "END\n"


def decide_names(**decisions: str) -> Callable[[str], str]:
    """Answer admission calls from a table of `name -> answer line rest`, keeping any name not listed as a thing."""

    def answer(user: str) -> str:
        lines = []
        for candidate, name in re.findall(r"^NAME (\w+): (.*)$", user, flags=re.MULTILINE):
            lines.append(f"{decisions.get(name.replace(' ', '_'), 'KEEP|thing').replace('|', f'|{candidate}|', 1)}")
        return "\n".join(lines) + "\nEND\n"

    return answer


LEASE_TEXT = (
    'This lease is made between Acme Corp ("Lessor") and TenantCo ("Lessee"). The Lessor leases Unit 12 to the '
    "Lessee for EUR 1,200 per month from 1 May 2025. The Lessee may not sublet the unit."
)


def lease_row(*, document_id: str = "lease", **extra: Any) -> dict[str, Any]:
    """Return a two-chunk row whose chunk numbers (4 and 5) match the worked example of the design."""
    chunks = [
        {"chunk": LEASE_TEXT, "chunk_sequence_number": 4, "start_index": 0, "structure": None},
        {"chunk": "Page 2 of 6", "chunk_sequence_number": 5, "start_index": 0, "structure": None},
    ]
    return {"id": document_id, "name": f"{document_id}.pdf", "chunked_content": chunks, **extra}


def make_operator(port: ScriptedPort, classes: DocumentClassProvider | None = None, **config: Any):
    """Return a kg_extract operator on a scripted port, with the two required settings filled in."""
    from docpipe.core.operators.extract.kg.kg_extract_operator import KGExtractOperator

    settings = {"provider": "litellm", "model_name": "test-model", **config}
    return KGExtractOperator(config=settings, inference_port=port, document_class_provider=classes or FixedClasses())


def run(operator, *rows: dict[str, Any]):
    """Transform rows and return the output rows with the metadata."""
    import pyarrow as pa

    tables, metadata = operator.transform(pa.Table.from_pylist(list(rows)))
    return tables[0].to_pylist(), metadata
