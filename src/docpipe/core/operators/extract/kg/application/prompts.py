# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The five versioned prompts and the user messages built for them."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import cache
from importlib import resources

from docpipe.core.operators.extract.kg.domain.models import ClassField

PROMPT_FILES = {
    "open_extraction": "open_extraction.v1.txt",
    "schema_section": "schema_section.v1.txt",
    "admission": "admission.v1.txt",
    "table_shape": "table_shape.v1.txt",
    "card": "card.v1.txt",
}

# Draft bounds of the design; evaluation fixes them, they are constants of the prompts and not settings.
ADMISSION_BATCH_SIZE = 100
ADMISSION_EXCERPTS = 2
ADMISSION_EXCERPT_CHARS = 200
SHAPE_BATCH_SIZE = 20
SHAPE_PREVIEW_ROWS = 5
SHAPE_PREVIEW_COLUMNS = 8
SHAPE_PREVIEW_CELL_CHARS = 60
CARD_ITEM_LIMIT = 40


@cache
def load_prompt(*, name: str) -> str:
    """Return the text of a prompt file."""
    return (resources.files("docpipe.core.operators.extract.kg") / "prompts" / PROMPT_FILES[name]).read_text("utf-8")


def prompt_versions() -> dict[str, str]:
    """Return each prompt's version, taken from its file name, for the run metadata."""
    return {name: file_name.split(".")[-2] for name, file_name in PROMPT_FILES.items()}


def extraction_system_prompt(*, with_fields: bool) -> str:
    """Return the open extraction prompt, with the document-fields section added for schema-guided extraction."""
    prompt = load_prompt(name="open_extraction")
    if not with_fields:
        return prompt
    return prompt.replace("\nQuotes\n", f"\n{load_prompt(name='schema_section').rstrip()}\n\nQuotes\n", 1)


@dataclass(frozen=True)
class RegionLine:
    """One element of a region with its page position, in percent of the page."""

    page: int | None
    top: int | None
    left: int | None
    text: str


@dataclass(frozen=True)
class PromptChunk:
    """What the extraction prompt shows for one chunk."""

    sequence: int
    text: str
    headings: Sequence[str] = ()
    context: str = ""
    lead_in: str | None = None
    regions: Sequence[Sequence[RegionLine]] = field(default_factory=tuple)


def render_chunk_block(*, chunk: PromptChunk) -> str:
    """Render one chunk block. Only the text after `TEXT:` may be quoted."""
    lines = [f"<<CHUNK {chunk.sequence}>>"]
    if chunk.headings:
        lines.append(f"HEADING: {' > '.join(chunk.headings)}")
    if chunk.context:
        lines.append(f"CONTEXT: {chunk.context}")
    if chunk.lead_in:
        lines.append(f"LEAD-IN: {chunk.lead_in}")
    for number, region in enumerate(chunk.regions, start=1):
        lines.append(f"REGION {number}:")
        lines.extend(_region_line(line=line) for line in region)
    lines += ["TEXT:", chunk.text, f"<<END CHUNK {chunk.sequence}>>"]
    return "\n".join(lines)


def _region_line(*, line: RegionLine) -> str:
    """Render one region element, leaving out a position the page size could not give."""
    parts = []
    if line.page is not None:
        parts.append(f"p{line.page}")
    if line.top is not None and line.left is not None:
        parts += [f"y{line.top}", f"x{line.left}"]
    return f"{' '.join(parts)}: {line.text}" if parts else line.text


def render_extraction_message(
    *, chunks: Sequence[PromptChunk], document_type: str | None, fields: Sequence[ClassField]
) -> str:
    """Render the user message of an extraction call. Class fields come first when the document has a class."""
    blocks = "\n\n".join(render_chunk_block(chunk=chunk) for chunk in chunks)
    if document_type is None:
        return blocks
    listed = "\n".join(f"- {field.name}: {field.description} ({_field_type(field=field)})" for field in fields)
    return f"DOCUMENT TYPE: {document_type}\nFIELDS:\n{listed}\n\n{blocks}"


def _field_type(*, field: ClassField) -> str:
    """Describe a class field's value for the model: its closed options when it has them, else text."""
    return f"one of: {', '.join(field.options)}" if field.options else "text"


@dataclass(frozen=True)
class AdmissionCandidate:
    """One name for the admission check."""

    candidate_id: str
    name: str
    proposed_type: str | None
    excerpts: Sequence[str]


def render_admission_message(*, candidates: Sequence[AdmissionCandidate]) -> str:
    """Render the user message of one admission batch."""
    blocks = []
    for candidate in candidates:
        lines = [f"NAME {candidate.candidate_id}: {candidate.name}"]
        if candidate.proposed_type:
            lines.append(f"TYPE: {candidate.proposed_type}")
        lines.extend(
            f'SOURCE: "{_clip(text=excerpt, limit=ADMISSION_EXCERPT_CHARS)}"' for excerpt in candidate.excerpts
        )
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


@dataclass(frozen=True)
class TablePreview:
    """The first rows of one table for the shape check."""

    table_id: str
    total_rows: int
    rows: Sequence[Sequence[str]]


def render_shape_message(*, tables: Sequence[TablePreview]) -> str:
    """Render the user message of one table-shape batch."""
    blocks = []
    for table in tables:
        lines = [f"TABLE {table.table_id} ({len(table.rows)} of {table.total_rows} rows shown)"]
        for number, row in enumerate(table.rows, start=1):
            cells = [_clip(text=cell, limit=SHAPE_PREVIEW_CELL_CHARS) for cell in row[:SHAPE_PREVIEW_COLUMNS]]
            lines.append(f"row {number}: {' | '.join(cells)}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def render_card_message(*, document_type: str | None, lines: Sequence[str]) -> str:
    """Render the user message of the card call from already formatted ENTITY, DATE and FACT lines."""
    head = [f"DOCUMENT TYPE: {document_type}"] if document_type else []
    return "\n".join([*head, *lines])


def _clip(*, text: str, limit: int) -> str:
    """Cut text to a limit, ending a cut text with `...`."""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else f"{flat[: limit - 3]}..."
