# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Extracts one document: structure and model proposals, one admission check, then checked records and a card."""

import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from docpipe.core.operators.extract.kg.application.admission import admit
from docpipe.core.operators.extract.kg.application.card import build_card
from docpipe.core.operators.extract.kg.application.document_structure import DocumentStructure, StructureError
from docpipe.core.operators.extract.kg.application.entities import build_entities
from docpipe.core.operators.extract.kg.application.evidence import build_evidence
from docpipe.core.operators.extract.kg.application.facts import FactSet, build_facts
from docpipe.core.operators.extract.kg.application.model_calls import ModelCaller
from docpipe.core.operators.extract.kg.application.quote_extension import QuoteExtender
from docpipe.core.operators.extract.kg.application.semantic_source import SemanticSource
from docpipe.core.operators.extract.kg.application.source_identity import find_identity_problem
from docpipe.core.operators.extract.kg.application.structure_source import propose_structure
from docpipe.core.operators.extract.kg.application.table_shape import TableShapes, classify_tables
from docpipe.core.operators.extract.kg.application.text_matching import locate_quote
from docpipe.core.operators.extract.kg.domain.models import (
    SOURCE_HINT,
    SOURCE_OPEN,
    SOURCE_SCHEMA,
    SOURCE_STRUCTURE,
    STATUS_EMPTY,
    STATUS_EXTRACTED,
    STATUS_FAILED,
    AliasClaim,
    ClassField,
    DocumentInput,
    FactClaim,
    Mention,
    SourceProposals,
)
from docpipe.core.operators.extract.kg.domain.results import DocumentResult, chunk_outcome, grade_suffix
from docpipe.core.operators.graph.domain.models import SourceChunk
from docpipe.core.ports.document_class_provider import DocumentClassProvider

REASON_TABLE_OF_CONTENTS = "table of contents"
REASON_NO_FACTS = "no facts found"
SOURCE_ORDER = (SOURCE_STRUCTURE, SOURCE_OPEN, SOURCE_SCHEMA)
# A hint longer than a name is a sentence, not something to look up in the text.
_MAX_HINT_CHARS = 120


class ClassSchemaError(ValueError):
    """The document type has no readable class schema."""


@dataclass(frozen=True)
class ExtractionSettings:
    """The settings that shape the model calls of one document."""

    context_chars: int
    batch_chars: int


class DocumentExtractor:
    """Runs every step for one document. It keeps nothing between documents."""

    def __init__(
        self, *, model: ModelCaller, class_provider: DocumentClassProvider, settings: ExtractionSettings
    ) -> None:
        self._model = model
        self._class_provider = class_provider
        self._settings = settings

    def extract(
        self,
        *,
        document: DocumentInput,
        on_chunks_attempted: Callable[[int], None] | None = None,
    ) -> DocumentResult:
        """Extract a document. A failure of any chunk or of the document is on the result, with its outputs."""
        try:
            structure = DocumentStructure.load(document=document)
            fields = self._class_fields(document_type=document.document_type)
        except StructureError as error:
            if on_chunks_attempted is not None:
                on_chunks_attempted(len(document.chunks))
            return DocumentResult.failed(reason=str(error), chunks=document.chunks)
        except ClassSchemaError as error:
            if on_chunks_attempted is not None:
                on_chunks_attempted(len(document.chunks))
            return DocumentResult.failed(reason=f"schema: {error}", chunks=document.chunks)

        result = DocumentResult()
        if not structure.structured:
            result.warnings.append("missing_structure: the document has no native structure, only chunk text is used")
        with _timed(result=result, stage="structure"):
            tables = structure.tables()
            shapes = classify_tables(tables=tables, ask=self._model.ask) if tables else TableShapes()
            structured = propose_structure(document=document, structure=structure, shapes=shapes)
        result.call_counts["table_shape"] = shapes.calls
        result.counts["ambiguous_table_rows"] = structured.ambiguous_rows
        result.warnings += [*shapes.warnings, *structured.warnings]

        contents = {chunk.sequence for chunk in document.chunks if structure.is_table_of_contents(chunk=chunk)}
        if contents and on_chunks_attempted is not None:
            on_chunks_attempted(len(contents))
        source = SemanticSource(document=document, structure=structure, fields=fields, ask=self._model.ask)
        with _timed(result=result, stage="extraction"):
            semantic = source.extract(
                chunks=[chunk for chunk in document.chunks if chunk.sequence not in contents],
                context_chars=self._settings.context_chars,
                batch_chars=self._settings.batch_chars,
                on_chunks_attempted=on_chunks_attempted,
            )
        result.call_counts["extraction"] = semantic.calls
        result.counts["entries_left_out"] = semantic.left_out
        result.warnings += semantic.warnings

        proposals = SourceProposals()
        proposals.extend(structured.proposals)
        proposals.extend(semantic.proposals)
        proposals.mentions.extend(_hint_mentions(document=document, skipped=contents))
        located = [mention for mention in proposals.mentions if mention.evidence.located]
        skipped = {mention.ref: mention.name for mention in proposals.mentions if not mention.evidence.located}
        if skipped:
            result.warnings.append(
                f"{len(skipped)} proposed names were left out because their quote is not in the chunk"
            )

        with _timed(result=result, stage="admission"):
            admission = admit(
                document_id=document.document_id, mentions=located, aliases=proposals.aliases, ask=self._model.ask
            )
        result.call_counts["admission"] = admission.calls
        result.warnings += admission.warnings

        with _timed(result=result, stage="assembly"):
            index = build_entities(
                document_id=document.document_id,
                admission=admission,
                aliases=proposals.aliases,
                parties=proposals.parties,
                skipped_names=skipped,
            )
            facts = build_facts(
                document_id=document.document_id,
                claims=proposals.facts,
                index=index,
                fields=fields,
                extender=QuoteExtender(chunks=document.chunks, structure=structure, claims=proposals.facts),
            )
        result.entities, result.aliases = index.entities, index.aliases
        result.facts = [fact.record for fact in facts.facts]
        result.warnings += index.warnings
        result.counts.update(index.counts)
        result.rejection_reasons.update(index.rejection_reasons)
        result.counts.update(facts.counts)
        result.source_counts.update(source for fact in facts.facts for source in fact.record["sources"])

        failed = {**semantic.failed, **_merge_reasons(semantic.failed, admission.failed_chunks)}
        result.chunk_status = _chunk_outcomes(
            chunks=document.chunks,
            proposals=proposals,
            semantic_source=source.source,
            answered=semantic.answered,
            skipped=dict.fromkeys(contents, REASON_TABLE_OF_CONTENTS),
            failures=failed,
            facts=facts,
        )
        for outcome in result.chunk_status:
            result.counts[f"chunks_{outcome['status']}"] += 1
        failures = [outcome for outcome in result.chunk_status if outcome["status"] == STATUS_FAILED]
        if failures:
            reasons = dict.fromkeys(str(outcome["reason"]).split("; low_grade")[0] for outcome in failures)
            result.failure = f"{len(failures)} chunk(s) failed: {'; '.join(reasons)}"

        with _timed(result=result, stage="card"):
            card = build_card(
                ask=self._model.ask,
                document_type=document.document_type,
                entities=index.entities,
                facts=facts.facts,
            )
        result.card = card.card
        result.call_counts["card"] = card.calls
        result.warnings += card.warnings
        problem = find_identity_problem(
            document_id=document.document_id, sequences={chunk.sequence for chunk in document.chunks}, result=result
        )
        return DocumentResult.failed(reason=problem, chunks=document.chunks) if problem else result

    def _class_fields(self, *, document_type: str | None) -> tuple[ClassField, ...]:
        """Return the fields of the document's class. No document type means open extraction.

        Raises:
            ClassSchemaError: When the class is unknown or its schema has no readable field list.
        """
        if document_type is None:
            return ()
        try:
            schema = self._class_provider.get_schema_templates(document_types=[document_type]).get(document_type)
        except Exception as error:  # a provider failure must not fall back to open extraction
            msg = f"the schema of {document_type!r} could not be loaded ({type(error).__name__})"
            raise ClassSchemaError(msg) from None
        raw_fields = schema.get("fields") if isinstance(schema, dict) else None
        if not isinstance(raw_fields, list) or not all(_is_field(raw=raw) for raw in raw_fields):
            msg = f"the schema of {document_type!r} has no readable field list"
            raise ClassSchemaError(msg)
        return tuple(
            ClassField(
                name=raw["name"],
                description=str(raw.get("description") or ""),
                options=tuple(str(option) for option in raw.get("available_options") or ()),
            )
            for raw in raw_fields
        )


def _is_field(*, raw: Any) -> bool:
    """Tell whether a schema entry names a field."""
    return isinstance(raw, dict) and isinstance(raw.get("name"), str) and bool(raw["name"].strip())


def _hint_mentions(*, document: DocumentInput, skipped: set[int]) -> list[Mention]:
    """Turn upstream entity values that occur in a chunk into name candidates. A value found nowhere is dropped.

    A chunk in `skipped` (a table of contents) is not searched.
    """
    mentions = []
    for number, hint in enumerate(dict.fromkeys(document.entity_hints), start=1):
        if not hint.strip() or len(hint) > _MAX_HINT_CHARS:
            continue
        for chunk in document.chunks:
            if chunk.sequence in skipped:
                continue
            span = locate_quote(chunk_text=chunk.text, quote=hint)
            if span is not None:
                evidence = build_evidence(document_id=document.document_id, chunk=chunk, quote=hint)
                mentions.append(Mention(f"hint:{number}", chunk.text[span[0] : span[1]], None, evidence, SOURCE_HINT))
    return mentions


def _merge_reasons(*failures: dict[int, str]) -> dict[int, str]:
    """Join the reasons that different stages gave for one chunk."""
    merged: dict[int, list[str]] = {}
    for failure in failures:
        for sequence, reason in failure.items():
            merged.setdefault(sequence, [])
            if reason not in merged[sequence]:
                merged[sequence].append(reason)
    return {sequence: "; ".join(reasons) for sequence, reasons in merged.items()}


def _chunk_outcomes(
    *,
    chunks: Sequence[SourceChunk],
    proposals: SourceProposals,
    semantic_source: str,
    answered: set[int],
    skipped: dict[int, str],
    failures: dict[int, str],
    facts: FactSet,
) -> list[dict[str, Any]]:
    """Give every chunk one outcome: failed, else extracted if any source proposed something, else empty."""
    sources: dict[int, set[str]] = {}
    claims: list[Mention | AliasClaim | FactClaim] = [*proposals.mentions, *proposals.aliases, *proposals.facts]
    for item in claims:
        if item.source != SOURCE_HINT:
            sources.setdefault(item.evidence.chunk_sequence_number, set()).add(item.source)
    for party in proposals.parties:
        sources.setdefault(party.evidence.chunk_sequence_number, set()).add(semantic_source)
    for sequence in answered & sources.keys():
        sources[sequence].add(semantic_source)  # a valid empty answer still counts as a completed source
    outcomes = []
    for chunk in chunks:
        sequence = chunk.sequence
        suffix = grade_suffix(chunk=chunk)
        if sequence in failures:
            outcomes.append(chunk_outcome(sequence=sequence, status=STATUS_FAILED, reason=failures[sequence] + suffix))
        elif sequence in sources:
            outcomes.append(
                chunk_outcome(
                    sequence=sequence,
                    status=STATUS_EXTRACTED,
                    sources=[name for name in SOURCE_ORDER if name in sources[sequence]],
                    accepted_facts=facts.accepted_by_chunk[sequence],
                    flagged_facts=facts.flagged_by_chunk[sequence],
                )
            )
        else:
            reason = skipped.get(sequence, REASON_NO_FACTS)
            listed = [semantic_source] if sequence in answered else []
            outcomes.append(
                chunk_outcome(sequence=sequence, status=STATUS_EMPTY, sources=listed, reason=reason + suffix)
            )
    return outcomes


@contextmanager
def _timed(*, result: DocumentResult, stage: str) -> Iterator[None]:
    """Add the seconds a stage took to the result."""
    started = time.perf_counter()
    try:
        yield
    finally:
        result.timings[stage] += time.perf_counter() - started
