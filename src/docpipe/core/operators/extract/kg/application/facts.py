# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Fact records of one document: role and anchor resolution, value checks, merging of identical statements."""

import hashlib
import json
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from docpipe.core.operators.extract.kg.application.admission import REASON_ADMISSION_FAILED
from docpipe.core.operators.extract.kg.application.entities import (
    REASON_QUOTE_NOT_FOUND,
    EntityIndex,
    position_of,
)
from docpipe.core.operators.extract.kg.application.quote_extension import QuoteExtender
from docpipe.core.operators.extract.kg.application.text_matching import contains_folded
from docpipe.core.operators.extract.kg.application.value_checks import (
    KIND_DATE,
    PASSED,
    Assertion,
    ValueCheck,
    check_values,
    flag_reasons,
)
from docpipe.core.operators.extract.kg.domain.models import (
    ANCHOR_DOCUMENT,
    ANCHOR_ENTITY,
    SOURCE_SCHEMA,
    SOURCE_STRUCTURE,
    ClassField,
    FactClaim,
)
from docpipe.core.operators.extract.kg.domain.results import evidence_record
from docpipe.core.operators.graph.domain.identity import normalize_name
from docpipe.core.operators.graph.domain.models import DISPOSITION_ACCEPTED, DISPOSITION_FLAGGED, Evidence

REASON_ROLE_NOT_IN_QUOTE = "role_not_in_quote"
REASON_ROLE_ORDER = "role_order_unsupported"
REASON_UNRESOLVED_ROLE = "unresolved_role"
REASON_ROLE_MALFORMED = "role_reference_malformed"
REASON_SCHEMA_VIOLATION = "schema_violation"
REASON_ROW_PARTS = "quote_joins_row_parts"
REASON_CONFLICTING = "conflicting_proposals"
# A product description or an amount says what takes part. A pronoun or an empty field does not.
_DROPS_THAT_STAY_WORDS = ("label", "value")


@dataclass(frozen=True)
class FinalFact:
    """A finished fact record with what the card and the counters need to know about it."""

    record: dict[str, Any]
    chunks: tuple[int, ...]
    has_checked_date: bool
    time: str | None

    @property
    def accepted(self) -> bool:
        """True when the fact passed every check."""
        return self.record["disposition"] == DISPOSITION_ACCEPTED


@dataclass(frozen=True)
class _Proposal:
    """One fact claim with its roles resolved against the admitted entities."""

    claim: FactClaim
    roles: tuple[tuple[str, str], ...]
    literals: tuple[tuple[str, str], ...]
    rejected_roles: tuple[dict[str, Any], ...]
    flags: tuple[str, ...]
    anchor: tuple[str, str]

    @property
    def signature(self) -> tuple[Any, ...]:
        """What must agree before two proposals of one statement share evidence."""
        literals = tuple((normalize_name(key), normalize_name(value)) for key, value in self.literals)
        return (
            normalize_name(self.claim.predicate),
            self.anchor,
            self.roles,
            literals,
            normalize_name(self.claim.time or ""),
        )


@dataclass
class FactSet:
    """The finished facts of a document."""

    facts: list[FinalFact] = field(default_factory=list)
    counts: Counter[str] = field(default_factory=Counter)
    accepted_by_chunk: Counter[int] = field(default_factory=Counter)
    flagged_by_chunk: Counter[int] = field(default_factory=Counter)


def build_facts(
    *,
    document_id: str,
    claims: Sequence[FactClaim],
    index: EntityIndex,
    fields: Sequence[ClassField],
    extender: QuoteExtender,
) -> FactSet:
    """Resolve every claim, merge identical statements and finish the records, in chunk order."""
    ordered = sorted(claims, key=lambda claim: claim.chunk_sequence_number)
    by_statement: dict[str, list[_Proposal]] = defaultdict(list)
    for claim in ordered:
        by_statement[normalize_name(claim.statement)].append(
            _resolve(claim=claim, document_id=document_id, index=index, fields=fields, extender=extender)
        )
    result = FactSet()
    for proposals in by_statement.values():
        fact = _finish(document_id=document_id, proposals=proposals, index=index)
        result.facts.append(fact)
        result.counts["accepted_facts" if fact.accepted else "flagged_facts"] += 1
        result.counts[f"{fact.record['anchor_kind']}_anchored_facts"] += 1
        for chunk in fact.chunks:
            (result.accepted_by_chunk if fact.accepted else result.flagged_by_chunk)[chunk] += 1
    return result


def _resolve(
    *,
    claim: FactClaim,
    document_id: str,
    index: EntityIndex,
    fields: Sequence[ClassField],
    extender: QuoteExtender,
) -> _Proposal:
    """Turn the model's role references into entity ids. A participant that is no entity stays in the fact as words."""
    flags: list[str] = list(claim.flags)
    literals = list(claim.literals)
    rejected: list[dict[str, Any]] = []
    roles: list[tuple[str, str]] = []
    # Every participant in the order of the roles: an entity id, or the words of one that is no entity.
    participants: list[str] = []
    for role, ref in claim.roles:
        group = index.groups_by_ref.get(ref)
        surface = group.name if group is not None else index.skipped_names.get(ref)
        if group is not None and group.admitted:
            roles.append((role, group.entity_id))
            participants.append(group.entity_id)
            continue
        rejected.append({"role": role, "model_id": ref.partition(":")[2] or ref, "surface": surface})
        if surface is None:
            flags.append(REASON_ROLE_MALFORMED)
            continue
        literals.append((role, surface))
        participants.append(surface)
        if group is not None and group.admitted is None:
            flags.append(REASON_ADMISSION_FAILED)
        elif group is None or group.drop_reason not in _DROPS_THAT_STAY_WORDS:
            flags.append(REASON_UNRESOLVED_ROLE)
    if claim.source == SOURCE_SCHEMA and fields:
        flags += _schema_problems(claim=claim, fields=fields)
    if claim.source != SOURCE_STRUCTURE and extender.joins_row_parts(evidence=claim.evidence):
        flags.append(REASON_ROW_PARTS)
    anchor = (ANCHOR_ENTITY, roles[0][1]) if roles else (ANCHOR_DOCUMENT, document_id)
    proposal = _Proposal(claim, tuple(roles), tuple(literals), tuple(rejected), (), anchor)
    participants = list(dict.fromkeys(participants))
    if not flags:
        proposal = _with_full_quote(proposal=proposal, participants=participants, index=index, extender=extender)
    flags += _role_support_problems(claim=proposal.claim, participants=participants, index=index)
    return replace(proposal, flags=tuple(dict.fromkeys(flags)))


def _with_full_quote(
    *, proposal: _Proposal, participants: list[str], index: EntityIndex, extender: QuoteExtender
) -> _Proposal:
    """Extend a quote that lacks a name of the fact.

    The quote must already hold every value, except for numbers that are part of a name. A value found further away
    could belong to something else.
    """
    claim = proposal.claim
    assertions = _assertions(proposal=proposal, index=index)

    def problems(quote: str) -> list[str]:
        shown = replace(claim, evidence=replace(claim.evidence, quote=quote))
        return [
            *_role_support_problems(claim=shown, participants=participants, index=index),
            *flag_reasons(checks=check_values(assertions=assertions, quote=quote, evidence_index=0)),
        ]

    if not claim.evidence.located or REASON_ROLE_NOT_IN_QUOTE not in problems(claim.evidence.quote):
        return proposal
    names = [name for participant in participants for name in index.surfaces.get(participant, [participant])]
    values = [replace(assertion, text=_without(text=assertion.text, names=names)) for assertion in assertions]
    if flag_reasons(checks=check_values(assertions=values, quote=claim.evidence.quote, evidence_index=0)):
        return proposal
    named = {*index.positions_in(text=claim.statement), *participants}
    evidence = extender.extend(
        evidence=claim.evidence,
        statement=claim.statement,
        supports=lambda text: not problems(text),
        names_others=lambda text: not index.positions_in(text=text).keys() <= named,
    )
    return replace(proposal, claim=replace(claim, evidence=evidence))


def _without(*, text: str, names: list[str]) -> str:
    """Take the given names out of a text, so that only the numbers outside of them are left."""
    longest_first = sorted(names, key=len, reverse=True)
    pattern = "|".join(r"\s+".join(map(re.escape, name.split())) for name in longest_first)
    return re.sub(pattern, " ", text, flags=re.IGNORECASE)


def _role_support_problems(*, claim: FactClaim, participants: list[str], index: EntityIndex) -> list[str]:
    """Check that each participant is in the quote, in the order the quote gives.

    A participant is an entity id, found by its name or a proved alias, or the words of a participant that is no
    entity. The first one is the subject. It must be the first one named in the quote, and the statement must name
    them in the quote's order.

    shortcut: only the first role and the statement are checked against the quote. Role labels are free text, so two
    labels swapped between entities that are listed in quote order pass, a swap among later roles passes, and a passive
    restatement of the quote is flagged although it is right. Upgrade with a model check of each role.
    """
    in_quote = _positions(text=claim.evidence.quote, participants=participants, index=index)
    if any(name not in in_quote for name in participants):
        return [REASON_ROLE_NOT_IN_QUOTE]
    if len(participants) < 2:
        return []
    quote_order = sorted(participants, key=in_quote.__getitem__)
    if quote_order[0] != participants[0]:
        return [REASON_ROLE_ORDER]
    in_statement = _positions(text=claim.statement, participants=participants, index=index)
    if all(name in in_statement for name in participants) and quote_order != sorted(
        participants, key=in_statement.__getitem__
    ):
        return [REASON_ROLE_ORDER]
    return []


def _positions(*, text: str, participants: list[str], index: EntityIndex) -> dict[str, int]:
    """Return where a text first names each admitted entity, and each participant that is only words."""
    positions = index.positions_in(text=text)
    for words in participants:
        if words not in index.surfaces and (position := position_of(text=text, words=words)) is not None:
            positions[words] = position
    return positions


def _schema_problems(*, claim: FactClaim, fields: Sequence[ClassField]) -> list[str]:
    """Flag a literal that is not a field of the class, or a value outside the field's closed options.

    A fact about a closed-choice field must also carry a value for it.
    """
    by_name = {item.name: item for item in fields}
    asked = by_name.get(claim.predicate)
    if asked is not None and asked.options and asked.name not in {key for key, _ in claim.literals}:
        return [REASON_SCHEMA_VIOLATION]
    for key, value in claim.literals:
        item = by_name.get(key)
        if item is None or (item.options and normalize_name(value) not in {normalize_name(o) for o in item.options}):
            return [REASON_SCHEMA_VIOLATION]
    return []


def _finish(*, document_id: str, proposals: list[_Proposal], index: EntityIndex) -> FinalFact:
    """Merge the proposals of one statement into one fact record."""
    first = proposals[0]
    same = [proposal for proposal in proposals if proposal.signature == first.signature]
    flags = [flag for proposal in same for flag in proposal.flags]
    evidence = list(dict.fromkeys(proposal.claim.evidence for proposal in same))
    if len(same) != len(proposals):
        flags.append(REASON_CONFLICTING)
    if not all(item.located for item in evidence):
        flags.append(REASON_QUOTE_NOT_FOUND)
    checks = _value_checks(proposal=first, evidence=evidence, index=index)
    conflict_checks = {}
    if len(same) != len(proposals):
        conflict_checks = {
            id(proposal): _value_checks(proposal=proposal, evidence=[proposal.claim.evidence], index=index)
            for proposal in proposals
        }
    flags += flag_reasons(checks=[*checks, *(check for found in conflict_checks.values() for check in found)])
    flags = list(dict.fromkeys(flags))
    envelope = _envelope(first=first, same=same, proposals=proposals, checks=checks, conflict_checks=conflict_checks)
    claim = first.claim
    record = {
        "fact_id": _fact_id(document_id=document_id, statement=claim.statement),
        "document_id": document_id,
        "statement": claim.statement,
        "predicate": claim.predicate,
        "roles": [{"role": role, "entity_id": entity_id} for role, entity_id in first.roles],
        "attributes_json": json.dumps(envelope, ensure_ascii=False),
        "anchor_kind": first.anchor[0],
        "anchor_id": first.anchor[1],
        "sources": list(dict.fromkeys(proposal.claim.source for proposal in same)),
        "evidence": [evidence_record(evidence=item) for item in evidence],
        "disposition": DISPOSITION_FLAGGED if flags else DISPOSITION_ACCEPTED,
        "flag_reasons": flags,
    }
    date_checks = [check for check in checks if check.kind == KIND_DATE]
    return FinalFact(
        record=record,
        chunks=tuple(dict.fromkeys(proposal.claim.evidence.chunk_sequence_number for proposal in proposals)),
        has_checked_date=bool(date_checks) and all(check.result == PASSED for check in date_checks),
        time=claim.time,
    )


def _value_checks(*, proposal: _Proposal, evidence: Sequence[Evidence], index: EntityIndex) -> list[ValueCheck]:
    """Check what a proposal asserts against each of the given quotes, one quote at a time."""
    assertions = _assertions(proposal=proposal, index=index)
    return [
        check
        for position, item in enumerate(evidence)
        for check in check_values(assertions=assertions, quote=item.quote, evidence_index=position)
    ]


def _assertions(*, proposal: _Proposal, index: EntityIndex) -> list[Assertion]:
    """List the values a fact asserts: its statement, literals, time and the names of role entities the statement omits.

    Ids, offsets and diagnostics are no claims.
    """
    statement = proposal.claim.statement
    assertions = [Assertion("statement", statement)]
    assertions += [Assertion(key, value) for key, value in proposal.literals]
    if proposal.claim.time:
        assertions.append(Assertion("time", proposal.claim.time))
    for role, entity_id in proposal.roles:
        name = index.surfaces[entity_id][0]
        if not contains_folded(text=statement, needle=name):
            assertions.append(Assertion(role, name))
    return assertions


def _envelope(
    *,
    first: _Proposal,
    same: list[_Proposal],
    proposals: list[_Proposal],
    checks: list[ValueCheck],
    conflict_checks: dict[int, list[ValueCheck]],
) -> dict[str, Any]:
    """Build the fixed attribute envelope. Model keys live only under `literals`."""
    conflicts = [
        _describe(proposal=proposal, checks=conflict_checks[id(proposal)])
        for proposal in proposals
        if id(proposal) in conflict_checks
    ]
    return {
        "literals": _literal_object(pairs=first.literals),
        "time": first.claim.time,
        "diagnostics": {
            "rejected_roles": [role for proposal in same for role in proposal.rejected_roles],
            "value_checks": [check.as_diagnostic() for check in checks],
            "conflicting_proposals": conflicts,
        },
    }


def _literal_object(*, pairs: Sequence[tuple[str, str]]) -> dict[str, Any]:
    """Return the literals as an object. A repeated key keeps its values, in input order, as a list."""
    values: dict[str, list[str]] = defaultdict(list)
    for key, value in pairs:
        values[key].append(value)
    return {key: items[0] if len(items) == 1 else items for key, items in values.items()}


def _describe(*, proposal: _Proposal, checks: list[ValueCheck]) -> dict[str, Any]:
    """Return one proposal with its own evidence and value checks, for the conflict diagnostics."""
    return {
        "source": proposal.claim.source,
        "predicate": proposal.claim.predicate,
        "anchor_kind": proposal.anchor[0],
        "anchor_id": proposal.anchor[1],
        "roles": [{"role": role, "entity_id": entity_id} for role, entity_id in proposal.roles],
        "literals": _literal_object(pairs=proposal.literals),
        "time": proposal.claim.time,
        "evidence": [evidence_record(evidence=proposal.claim.evidence)],
        "value_checks": [check.as_diagnostic() for check in checks],
    }


def _fact_id(*, document_id: str, statement: str) -> str:
    """Return the fact id: one per document and normalized statement."""
    seed = f"{document_id}\x1f{normalize_name(statement)}"
    return f"fact_{hashlib.sha256(seed.encode()).hexdigest()[:20]}"
