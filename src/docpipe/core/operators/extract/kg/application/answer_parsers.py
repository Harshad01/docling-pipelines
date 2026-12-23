# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Parsers of the four model answers: extraction, admission, table shape and document card.

The parsers do not rely on the schema, because some providers cannot enforce it.
"""

from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any

from docpipe.core.operators.extract.kg.application.answer_json import (
    ResponseError,
    entries_of,
    read_entries,
    read_object,
    text_of,
)
from docpipe.core.operators.extract.kg.application.answer_schemas import DROP_REASONS, SHAPE_CONTINUES, SHAPES
from docpipe.core.operators.graph.domain.identity import normalize_name

_UNNAMED_ROLE = "participant"


@dataclass(frozen=True)
class ParsedEntity:
    """A named thing. `ref` is its normalized name, which facts, parties and aliases of the same answer point to."""

    ref: str
    chunk: int
    name: str
    entity_type: str | None
    quote: str


@dataclass(frozen=True)
class ParsedAlias:
    """A short name the text defines."""

    ref: str
    chunk: int
    short_name: str
    full_name: str
    quote: str


@dataclass(frozen=True)
class ParsedParty:
    """The role a named thing has in the document."""

    ref: str
    chunk: int
    role: str
    quote: str


@dataclass(frozen=True)
class ParsedFact:
    """A fact with its participants as (role, ref) and its values as (key, value). An empty ref names nothing."""

    chunk: int
    predicate: str
    statement: str
    quote: str
    roles: list[tuple[str, str]]
    details: list[tuple[str, str]]
    time: str | None


@dataclass
class ParsedExtraction:
    """The entries of one extraction answer.

    `none_chunks` were answered without facts, `unanswered` are missing or hold only unusable facts, and `left_out`
    counts the entries that lacked a required field or belong to no chunk of the call.
    """

    entities: list[ParsedEntity] = field(default_factory=list)
    aliases: list[ParsedAlias] = field(default_factory=list)
    parties: list[ParsedParty] = field(default_factory=list)
    facts: list[ParsedFact] = field(default_factory=list)
    none_chunks: set[int] = field(default_factory=set)
    unanswered: set[int] = field(default_factory=set)
    left_out: int = 0


def parse_extraction(*, text: str, chunks: Collection[int]) -> ParsedExtraction:
    """Parse an extraction answer for the chunks of one call. An unusable entry is left out on its own.

    Raises:
        ResponseError: When the answer as a whole is malformed.
    """
    parsed = ParsedExtraction()
    proposed_facts: set[int] = set()
    for entry in read_entries(text=text, key="chunks"):
        chunk = _chunk_number(entry=entry)
        if chunk is None or chunk not in chunks or not isinstance(entry.get("facts"), list):
            parsed.left_out += 1
            continue
        _add_names(entry=entry, chunk=chunk, parsed=parsed)
        _add_facts(entry=entry, chunk=chunk, parsed=parsed)
        parsed.none_chunks.add(chunk)
        if entry["facts"]:
            proposed_facts.add(chunk)
    parsed.none_chunks -= proposed_facts
    parsed.unanswered = set(chunks) - parsed.none_chunks - {fact.chunk for fact in parsed.facts}
    return parsed


def _chunk_number(*, entry: dict[str, Any]) -> int | None:
    """Return the chunk number of an entry, also when a model wrote it as text."""
    number = text_of(entry=entry, key="chunk")
    return int(number) if number.isdecimal() else None


def _add_names(*, entry: dict[str, Any], chunk: int, parsed: ParsedExtraction) -> None:
    """Add the named things, aliases and parties of one chunk."""
    for item in entries_of(entry=entry, key="entities"):
        name, quote = text_of(entry=item, key="name"), text_of(entry=item, key="quote")
        if name and quote:
            entity_type = text_of(entry=item, key="type") or None
            parsed.entities.append(ParsedEntity(normalize_name(name), chunk, name, entity_type, quote))
        else:
            parsed.left_out += 1
    for item in entries_of(entry=entry, key="aliases"):
        short_name, full_name, quote = (text_of(entry=item, key=key) for key in ("short_name", "full_name", "quote"))
        if short_name and full_name and quote:
            parsed.aliases.append(ParsedAlias(normalize_name(full_name), chunk, short_name, full_name, quote))
        else:
            parsed.left_out += 1
    for item in entries_of(entry=entry, key="parties"):
        name, role, quote = (text_of(entry=item, key=key) for key in ("name", "role", "quote"))
        if name and role and quote:
            parsed.parties.append(ParsedParty(normalize_name(name), chunk, role, quote))
        else:
            parsed.left_out += 1


def _add_facts(*, entry: dict[str, Any], chunk: int, parsed: ParsedExtraction) -> None:
    """Add the facts of one chunk."""
    for item in entries_of(entry=entry, key="facts"):
        predicate, statement, quote = (text_of(entry=item, key=key) for key in ("predicate", "statement", "quote"))
        if not (predicate and statement and quote):
            parsed.left_out += 1
            continue
        participants = _pairs(entry=item, key="participants", first="role", second="name")
        values = _pairs(entry=item, key="values", first="key", second="value")
        details = [(name, value) for name, value in values if name and value]
        parsed.left_out += len(values) - len(details) + sum(not name for _, name in participants)
        parsed.facts.append(
            ParsedFact(
                chunk=chunk,
                predicate=predicate,
                statement=statement,
                quote=quote,
                # A participant without a name keeps its place with an empty reference, so the fact is flagged for it.
                roles=[(role or _UNNAMED_ROLE, normalize_name(name)) for role, name in participants],
                details=details,
                time=text_of(entry=item, key="time") or None,
            )
        )


def _pairs(*, entry: dict[str, Any], key: str, first: str, second: str) -> list[tuple[str, str]]:
    """Return the two fields of each entry of a nested list. A missing field is empty."""
    return [
        (text_of(entry=item, key=first), text_of(entry=item, key=second)) for item in entries_of(entry=entry, key=key)
    ]


@dataclass(frozen=True)
class AdmissionDecision:
    """KEEP (with a type) or DROP (with a reason) for one candidate."""

    keep: bool
    entity_type: str | None = None
    reason: str | None = None


def parse_admission(*, text: str, candidate_ids: Collection[str]) -> dict[str, AdmissionDecision]:
    """Parse an admission answer. Every candidate must be answered exactly once.

    Raises:
        ResponseError: On any unknown, duplicate or missing id or an invalid decision.
    """
    decisions: dict[str, AdmissionDecision] = {}
    for entry in read_entries(text=text, key="decisions"):
        candidate_id, keep = text_of(entry=entry, key="id"), entry.get("keep")
        if candidate_id not in candidate_ids or candidate_id in decisions:
            msg = "Admission answer names an unknown or repeated candidate"
            raise ResponseError(msg)
        reason = text_of(entry=entry, key="reason")
        if keep is True:
            decisions[candidate_id] = AdmissionDecision(keep=True, entity_type=text_of(entry=entry, key="type") or None)
        elif keep is False and reason in DROP_REASONS:
            decisions[candidate_id] = AdmissionDecision(keep=False, reason=reason)
        else:
            msg = "Admission answer has an invalid decision or drop reason"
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
    for entry in read_entries(text=text, key="tables"):
        table_id, shape = text_of(entry=entry, key="id"), text_of(entry=entry, key="shape")
        target = text_of(entry=entry, key="continues") if shape == SHAPE_CONTINUES else ""
        if table_id not in table_ids or table_id in seen:
            problems.append("answer names an unknown or repeated table")
            verdicts.pop(table_id, None)
            continue
        seen.add(table_id)
        if shape not in SHAPES or (shape == SHAPE_CONTINUES) != bool(target):
            problems.append(f"table {table_id} has an invalid shape answer")
            continue
        verdicts[table_id] = ShapeVerdict(shape=shape, target=target or None)
    problems.extend(f"table {table_id} was not answered" for table_id in table_ids if table_id not in seen)
    return verdicts, problems


@dataclass(frozen=True)
class ParsedCard:
    """A document card answer. A field the model left empty is None."""

    kind: str | None
    title: str | None
    summary: str | None
    party_ids: list[str]
    date_ids: list[str]


def parse_card(*, text: str) -> ParsedCard:
    """Parse a card answer.

    Raises:
        ResponseError: When the answer is malformed.
    """
    card = read_object(text=text)
    return ParsedCard(
        kind=text_of(entry=card, key="kind") or None,
        title=text_of(entry=card, key="title") or None,
        summary=text_of(entry=card, key="summary") or None,
        party_ids=_ids(card=card, key="party_ids"),
        date_ids=_ids(card=card, key="date_ids"),
    )


def _ids(*, card: dict[str, Any], key: str) -> list[str]:
    """Return the ids of a card list."""
    value = card.get(key)
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []
