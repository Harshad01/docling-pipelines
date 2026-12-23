# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Open and schema-guided extraction by the model: batching, calls, one smaller recovery and proposals."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from docpipe.core.operators.extract.kg.application.answer_json import ResponseError
from docpipe.core.operators.extract.kg.application.answer_parsers import ParsedExtraction, parse_extraction
from docpipe.core.operators.extract.kg.application.answer_schemas import EXTRACTION_FORMAT
from docpipe.core.operators.extract.kg.application.document_structure import DocumentStructure
from docpipe.core.operators.extract.kg.application.evidence import build_evidence
from docpipe.core.operators.extract.kg.application.model_calls import AskModel
from docpipe.core.operators.extract.kg.application.prompts import (
    PromptChunk,
    extraction_system_prompt,
    render_extraction_message,
)
from docpipe.core.operators.extract.kg.domain.models import (
    SOURCE_OPEN,
    SOURCE_SCHEMA,
    AliasClaim,
    ClassField,
    DocumentInput,
    FactClaim,
    Mention,
    PartyClaim,
    SourceProposals,
)
from docpipe.core.operators.graph.domain.models import Evidence, SourceChunk


@dataclass
class SemanticOutcome:
    """What the model proposed for a document.

    `answered` are the chunks the model answered cleanly, with facts or an empty list. `failed` maps a chunk to why its
    answer could not be used. `left_out` counts the entries that were incomplete.
    """

    proposals: SourceProposals = field(default_factory=SourceProposals)
    answered: set[int] = field(default_factory=set)
    failed: dict[int, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    calls: int = 0
    left_out: int = 0


@dataclass(frozen=True)
class _Piece:
    """The text of one chunk (or one half of a long chunk) that a call asks about."""

    chunk: SourceChunk
    text: str
    context: str


class SemanticSource:
    """Asks the model for entities, aliases, parties and facts of the chunks of one document.

    A call that fails or answers wrongly is retried once on a smaller piece with the same model: a batch is retried
    chunk by chunk and a single chunk in two halves. Nothing is remembered after the document.
    """

    def __init__(
        self, *, document: DocumentInput, structure: DocumentStructure, fields: Sequence[ClassField], ask: AskModel
    ) -> None:
        self._document = document
        self._structure = structure
        self._fields = fields
        self._ask = ask
        self._source = SOURCE_SCHEMA if fields else SOURCE_OPEN
        self._system = extraction_system_prompt(with_fields=bool(fields))
        self._chunks: dict[int, SourceChunk] = {}
        self._outcome = SemanticOutcome()
        self._calls = 0
        self._reason = ""

    @property
    def source(self) -> str:
        """The source name of the proposals: `open_llm` or `schema_llm`."""
        return self._source

    def extract(
        self,
        *,
        chunks: Sequence[SourceChunk],
        context_chars: int,
        batch_chars: int,
        on_chunks_attempted: Callable[[int], None] | None = None,
    ) -> SemanticOutcome:
        """Extract the given chunks, batched by `batch_chars` of chunk text.

        Only the given chunks are quoted and shown as context, so a chunk left out never reaches the model.
        """
        self._chunks = {chunk.sequence: chunk for chunk in chunks}
        for batch in _pack(chunks=chunks, batch_chars=batch_chars):
            pieces = [self._piece(chunk=chunk, context_chars=context_chars, in_batch=batch) for chunk in batch]
            unanswered = self._call(pieces=pieces)
            if len(batch) > 1:
                for piece in pieces:
                    if piece.chunk.sequence in unanswered:
                        self._retry_alone(piece=piece)
            elif unanswered:
                self._retry_in_halves(piece=pieces[0])
            if on_chunks_attempted is not None:
                on_chunks_attempted(len(batch))
        self._outcome.calls = self._calls
        return self._outcome

    def _piece(self, *, chunk: SourceChunk, context_chars: int, in_batch: Sequence[SourceChunk]) -> _Piece:
        """Build a chunk's text and the context before it. The previous chunk is no context when it is in the batch."""
        previous = self._chunks.get(chunk.sequence - 1)
        shows_context = previous is not None and context_chars > 0 and previous not in in_batch
        context = previous.text[-context_chars:] if shows_context and previous else ""
        return _Piece(chunk=chunk, text=chunk.text, context=context)

    def _call(self, *, pieces: Sequence[_Piece]) -> set[int]:
        """Ask about the pieces and keep the answers that are usable. Return the chunks left unanswered."""
        self._calls += 1
        sequences = [piece.chunk.sequence for piece in pieces]
        namespace = f"c{self._calls}"
        try:
            answer = self._ask(system=self._system, user=self._message(pieces=pieces), answer_format=EXTRACTION_FORMAT)
            parsed = parse_extraction(text=answer, chunks=sequences)
        except ResponseError:
            self._reason = "the model answer was malformed"
            return set(sequences)
        except Exception as error:  # a provider error is retried smaller, then reported by type only
            self._reason = f"the model call failed ({type(error).__name__})"
            return set(sequences)
        self._add_proposals(parsed=parsed, namespace=namespace)
        self._outcome.left_out += parsed.left_out
        if parsed.unanswered:
            self._reason = "the model answer was incomplete for the chunk"
        return set(parsed.unanswered)

    def _message(self, *, pieces: Sequence[_Piece]) -> str:
        """Build the user message of a call."""
        chunks = [self._prompt_chunk(piece=piece) for piece in pieces]
        return render_extraction_message(
            chunks=chunks, document_type=self._document.document_type if self._fields else None, fields=self._fields
        )

    def _prompt_chunk(self, *, piece: _Piece) -> PromptChunk:
        """Add the heading path, lead-in and region blocks of a chunk to its text."""
        return PromptChunk(
            sequence=piece.chunk.sequence,
            text=piece.text,
            headings=piece.chunk.headings,
            context=piece.context,
            lead_in=self._structure.lead_in(chunk=piece.chunk),
            regions=self._structure.region_blocks(chunk=piece.chunk),
        )

    def _retry_alone(self, *, piece: _Piece) -> None:
        """Retry one chunk of a failed batch on its own."""
        if self._call(pieces=[piece]):
            self._fail(chunk=piece.chunk)

    def _retry_in_halves(self, *, piece: _Piece) -> None:
        """Retry a single chunk in two halves. Quotes are still checked against the whole chunk."""
        first, second = _halves(text=piece.text)
        halves = [_Piece(piece.chunk, first, piece.context), _Piece(piece.chunk, second, "")]
        unanswered = [self._call(pieces=[half]) for half in halves if half.text.strip()]
        if any(unanswered):
            self._fail(chunk=piece.chunk)

    def _fail(self, *, chunk: SourceChunk) -> None:
        """Record that a chunk has no usable answer after its one smaller retry."""
        self._outcome.failed[chunk.sequence] = f"extraction failed: {self._reason}"

    def _add_proposals(self, *, parsed: ParsedExtraction, namespace: str) -> None:
        """Turn the parsed entries of the answered chunks into proposals checked against their chunks."""
        answered = set(parsed.none_chunks) | {fact.chunk for fact in parsed.facts}
        usable = answered - parsed.unanswered
        self._outcome.answered |= usable
        proposals = self._outcome.proposals
        for entry in parsed.entities:
            if entry.chunk in usable:
                proposals.mentions.append(
                    Mention(
                        ref=f"{namespace}:{entry.ref}",
                        name=entry.name,
                        entity_type=entry.entity_type,
                        evidence=self._evidence(chunk=entry.chunk, quote=entry.quote),
                        source=self._source,
                    )
                )
        proposals.aliases.extend(
            AliasClaim(
                ref=f"{namespace}:{entry.ref}",
                short_name=entry.short_name,
                full_name=entry.full_name,
                evidence=self._evidence(chunk=entry.chunk, quote=entry.quote),
                source=self._source,
            )
            for entry in parsed.aliases
            if entry.chunk in usable
        )
        proposals.parties.extend(
            PartyClaim(
                ref=f"{namespace}:{entry.ref}",
                role=entry.role,
                evidence=self._evidence(chunk=entry.chunk, quote=entry.quote),
            )
            for entry in parsed.parties
            if entry.chunk in usable
        )
        for fact in parsed.facts:
            if fact.chunk in usable:
                proposals.facts.append(
                    FactClaim(
                        statement=fact.statement,
                        predicate=fact.predicate,
                        roles=tuple((role, f"{namespace}:{ref}") for role, ref in fact.roles),
                        literals=tuple(fact.details),
                        time=fact.time,
                        evidence=self._evidence(chunk=fact.chunk, quote=fact.quote),
                        source=self._source,
                        chunk_sequence_number=fact.chunk,
                    )
                )

    def _evidence(self, *, chunk: int, quote: str) -> Evidence:
        """Check a quote against its chunk and note the native elements it quotes."""
        source_chunk = self._chunks[chunk]
        refs = self._structure.refs_in_quote(chunk=source_chunk, quote=quote)
        return build_evidence(document_id=self._document.document_id, chunk=source_chunk, quote=quote, source_refs=refs)


def _pack(*, chunks: Sequence[SourceChunk], batch_chars: int) -> list[list[SourceChunk]]:
    """Pack chunks in order into batches of about `batch_chars` of text. A longer chunk is alone and never cut."""
    batches: list[list[SourceChunk]] = []
    size = 0
    for chunk in chunks:
        if batches and size + len(chunk.text) <= batch_chars:
            batches[-1].append(chunk)
            size += len(chunk.text)
        else:
            batches.append([chunk])
            size = len(chunk.text)
    return batches


def _halves(*, text: str) -> tuple[str, str]:
    """Split a text in two at the space nearest its middle."""
    middle = len(text) // 2
    left, right = text.rfind(" ", 0, middle), text.find(" ", middle)
    cut = left if left != -1 and (right == -1 or middle - left <= right - middle) else right
    cut = middle if cut == -1 else cut
    return text[:cut], text[cut:]
