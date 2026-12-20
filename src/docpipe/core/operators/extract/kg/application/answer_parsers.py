# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Parsers of the four model answers: extraction, admission, table shape and document card."""

from collections.abc import Collection
from dataclasses import dataclass, field

from docpipe.core.operators.extract.kg.application.response_parser import (
    Record,
    RecordSpec,
    ResponseError,
    split_records,
    to_int,
    unquote,
)
from docpipe.core.operators.graph.domain.identity import normalize_name

DROP_REASONS = ("label", "value", "blank", "reference")
SHAPE_HEADED = "headed"
SHAPE_LABEL_VALUE = "label_value"
SHAPE_CONTINUES = "continues"
SHAPE_UNCERTAIN = "uncertain"
_SHAPES = (SHAPE_HEADED, SHAPE_LABEL_VALUE, SHAPE_CONTINUES, SHAPE_UNCERTAIN)

_EXTRACTION_SPECS = {
    "ENTITY": RecordSpec(count=5, optional=frozenset({3})),
    "ALIAS": RecordSpec(count=5),
    "PARTY": RecordSpec(count=4),
    "FACT": RecordSpec(count=5),
    "ROLE": RecordSpec(count=3),
    "DETAIL": RecordSpec(count=3),
    "TIME": RecordSpec(count=2),
    "NONE": RecordSpec(count=1),
}
_ADMISSION_SPECS = {"KEEP": RecordSpec(count=2, optional=frozenset({1}), min_count=1), "DROP": RecordSpec(count=2)}
_SHAPE_SPECS = {"SHAPE": RecordSpec(count=3, optional=frozenset({2}), min_count=2)}
_CARD_SPECS = {
    "KIND": RecordSpec(count=1),
    "TITLE": RecordSpec(count=1),
    "SUMMARY": RecordSpec(count=1),
    "PARTY": RecordSpec(count=1),
    "DATE": RecordSpec(count=1),
}


@dataclass(frozen=True)
class ParsedEntity:
    """An ENTITY line."""

    ref: str
    chunk: int
    name: str
    entity_type: str | None
    quote: str


@dataclass(frozen=True)
class ParsedAlias:
    """An ALIAS line."""

    ref: str
    chunk: int
    short_name: str
    full_name: str
    quote: str


@dataclass(frozen=True)
class ParsedParty:
    """A PARTY line."""

    ref: str
    chunk: int
    role: str
    quote: str


@dataclass
class ParsedFact:
    """A FACT line with the ROLE, DETAIL and TIME lines that belong to it."""

    ref: str
    chunk: int
    predicate: str
    statement: str
    quote: str
    roles: list[tuple[str, str]] = field(default_factory=list)
    details: list[tuple[str, str]] = field(default_factory=list)
    time: str | None = None


@dataclass
class ParsedExtraction:
    """The lines of one extraction answer. `unanswered` lists chunks the answer left malformed for that chunk."""

    entities: list[ParsedEntity] = field(default_factory=list)
    aliases: list[ParsedAlias] = field(default_factory=list)
    parties: list[ParsedParty] = field(default_factory=list)
    facts: list[ParsedFact] = field(default_factory=list)
    none_chunks: set[int] = field(default_factory=set)
    unanswered: set[int] = field(default_factory=set)


def parse_extraction(*, text: str, chunks: Collection[int]) -> ParsedExtraction:
    """Parse an extraction answer for the chunks of one call.

    Raises:
        ResponseError: When the answer as a whole is malformed.
    """
    records = split_records(text=text, specs=_EXTRACTION_SPECS)
    parsed = ParsedExtraction()
    facts: dict[str, ParsedFact] = {}
    entity_names: dict[str, str] = {}
    for record in records:
        _add_record(record=record, parsed=parsed, facts=facts, entity_names=entity_names, chunks=chunks)
    covered = {fact.chunk for fact in parsed.facts}
    for chunk in chunks:
        if (chunk in covered) == (chunk in parsed.none_chunks):
            parsed.unanswered.add(chunk)
    return parsed


def _add_record(
    *,
    record: Record,
    parsed: ParsedExtraction,
    facts: dict[str, ParsedFact],
    entity_names: dict[str, str],
    chunks: Collection[int],
) -> None:
    """Add one extraction record, checking the references it makes to the rest of the answer."""
    fields = record.fields
    if record.tag in ("ENTITY", "ALIAS", "PARTY", "FACT", "NONE"):
        chunk = to_int(fields[1] if record.tag != "NONE" else fields[0])
        if chunk not in chunks:
            msg = "Answer names a chunk that was not in the call"
            raise ResponseError(msg)
    if record.tag == "ENTITY":
        known = entity_names.setdefault(fields[0], normalize_name(fields[2]))
        if known != normalize_name(fields[2]):
            msg = "Answer gives one entity id two different names"
            raise ResponseError(msg)
        parsed.entities.append(ParsedEntity(fields[0], chunk, fields[2], fields[3] or None, unquote(fields[4])))
    elif record.tag == "ALIAS":
        parsed.aliases.append(ParsedAlias(fields[0], chunk, fields[2], fields[3], unquote(fields[4])))
    elif record.tag == "PARTY":
        parsed.parties.append(ParsedParty(fields[0], chunk, fields[2], unquote(fields[3])))
    elif record.tag == "FACT":
        if fields[0] in facts:
            msg = "Answer repeats a fact id"
            raise ResponseError(msg)
        fact = ParsedFact(fields[0], chunk, fields[2], fields[3], unquote(fields[4]))
        facts[fields[0]] = fact
        parsed.facts.append(fact)
    elif record.tag == "NONE":
        parsed.none_chunks.add(chunk)
    else:
        _add_fact_detail(record=record, facts=facts)


def _add_fact_detail(*, record: Record, facts: dict[str, ParsedFact]) -> None:
    """Attach a ROLE, DETAIL or TIME line to its fact. The fact line may come after it, so unresolved ids wait."""
    fact = facts.get(record.fields[0])
    if fact is None:
        msg = "Answer has a detail line for a fact that is not declared before it"
        raise ResponseError(msg)
    if record.tag == "ROLE":
        fact.roles.append((record.fields[1], record.fields[2]))
    elif record.tag == "DETAIL":
        fact.details.append((record.fields[1], record.fields[2]))
    elif fact.time is not None:
        msg = "Answer gives a fact two TIME lines"
        raise ResponseError(msg)
    else:
        fact.time = record.fields[1]


@dataclass(frozen=True)
class AdmissionDecision:
    """KEEP (with a type) or DROP (with a reason) for one candidate."""

    keep: bool
    entity_type: str | None = None
    reason: str | None = None


def parse_admission(*, text: str, candidate_ids: Collection[str]) -> dict[str, AdmissionDecision]:
    """Parse an admission answer. Every candidate must be answered exactly once.

    Raises:
        ResponseError: On any unknown, duplicate or missing id or an invalid reason.
    """
    decisions: dict[str, AdmissionDecision] = {}
    for record in split_records(text=text, specs=_ADMISSION_SPECS):
        candidate_id = record.fields[0]
        if candidate_id not in candidate_ids or candidate_id in decisions:
            msg = "Admission answer names an unknown or repeated candidate"
            raise ResponseError(msg)
        if record.tag == "KEEP":
            decisions[candidate_id] = AdmissionDecision(keep=True, entity_type=record.fields[1] or None)
        elif record.fields[1] in DROP_REASONS:
            decisions[candidate_id] = AdmissionDecision(keep=False, reason=record.fields[1])
        else:
            msg = "Admission answer has an invalid drop reason"
            raise ResponseError(msg)
    if set(decisions) != set(candidate_ids):
        msg = "Admission answer leaves a candidate unanswered"
        raise ResponseError(msg)
    return decisions


@dataclass(frozen=True)
class ShapeVerdict:
    """The layout of one table; `target` names the earlier table of a `continues` verdict."""

    shape: str
    target: str | None = None


def parse_table_shapes(*, text: str, table_ids: Collection[str]) -> tuple[dict[str, ShapeVerdict], list[str]]:
    """Parse a table-shape answer.

    A table that is missing, unknown, duplicated or given an invalid shape is left out of the verdicts and named in
    the returned problems; the caller reads it as uncertain.

    Raises:
        ResponseError: When the answer as a whole is malformed.
    """
    verdicts: dict[str, ShapeVerdict] = {}
    seen: set[str] = set()
    problems: list[str] = []
    for record in split_records(text=text, specs=_SHAPE_SPECS):
        table_id, shape, target = record.fields
        if table_id not in table_ids or table_id in seen:
            problems.append("answer names an unknown or repeated table")
            verdicts.pop(table_id, None)
            continue
        seen.add(table_id)
        if shape not in _SHAPES or (shape == SHAPE_CONTINUES) != bool(target):
            problems.append(f"table {table_id} has an invalid shape answer")
            continue
        verdicts[table_id] = ShapeVerdict(shape=shape, target=target or None)
    problems.extend(f"table {table_id} was not answered" for table_id in table_ids if table_id not in seen)
    return verdicts, problems


@dataclass
class ParsedCard:
    """The lines of a document card answer."""

    kind: str | None = None
    title: str | None = None
    summary: str | None = None
    party_ids: list[str] = field(default_factory=list)
    date_ids: list[str] = field(default_factory=list)


def parse_card(*, text: str) -> ParsedCard:
    """Parse a card answer. KIND, TITLE and SUMMARY may each appear once.

    Raises:
        ResponseError: When the answer is malformed.
    """
    card = ParsedCard()
    for record in split_records(text=text, specs=_CARD_SPECS):
        value = record.fields[0]
        if record.tag == "PARTY":
            card.party_ids.append(value)
        elif record.tag == "DATE":
            card.date_ids.append(value)
        else:
            attribute = record.tag.lower()
            if getattr(card, attribute) is not None:
                msg = "Card answer repeats a line"
                raise ResponseError(msg)
            setattr(card, attribute, value)
    return card
