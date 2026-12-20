# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Fact records of one document: role and anchor resolution, value checks, merging of identical statements."""

import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from docpipe.core.operators.extract.kg.application.admission import REASON_ADMISSION_FAILED
from docpipe.core.operators.extract.kg.application.entities import REASON_QUOTE_NOT_FOUND, EntityIndex
from docpipe.core.operators.extract.kg.application.text_matching import collapse_spaces, contains_folded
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
REASON_CONFLICTING = "conflicting_proposals"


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
    *, document_id: str, claims: Sequence[FactClaim], index: EntityIndex, fields: Sequence[ClassField]
) -> FactSet:
    """Resolve every claim, merge identical statements and finish the records, in chunk order."""
    ordered = sorted(claims, key=lambda claim: claim.chunk_sequence_number)
    by_statement: dict[str, list[_Proposal]] = defaultdict(list)
    for claim in ordered:
        by_statement[normalize_name(claim.statement)].append(
            _resolve(claim=claim, document_id=document_id, index=index, fields=fields)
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


def _resolve(*, claim: FactClaim, document_id: str, index: EntityIndex, fields: Sequence[ClassField]) -> _Proposal:
    """Turn the model's role references into entity ids. A role that cannot be trusted becomes a literal or a diagnostic."""
    flags: list[str] = list(claim.flags)
    literals = list(claim.literals)
    rejected: list[dict[str, Any]] = []
    roles: list[tuple[str, str]] = []
    for role, ref in claim.roles:
        group = index.groups_by_ref.get(ref)
        surface = group.name if group is not None else index.skipped_names.get(ref)
        if group is not None and group.admitted:
            roles.append((role, group.entity_id))
            continue
        rejected.append({"role": role, "model_id": ref.partition(":")[2] or ref, "surface": surface})
        if surface is None:
            flags.append(REASON_ROLE_MALFORMED)
            continue
        literals.append((role, surface))
        flags.append(
            REASON_ADMISSION_FAILED if group is not None and group.admitted is None else REASON_UNRESOLVED_ROLE
        )
    flags += _role_support_problems(claim=claim, roles=roles, index=index)
    if claim.source == SOURCE_SCHEMA and fields:
        flags += _schema_problems(claim=claim, fields=fields)
    anchor = (ANCHOR_ENTITY, roles[0][1]) if roles else (ANCHOR_DOCUMENT, document_id)
    return _Proposal(claim, tuple(roles), tuple(literals), tuple(rejected), tuple(dict.fromkeys(flags)), anchor)


def _role_support_problems(*, claim: FactClaim, roles: list[tuple[str, str]], index: EntityIndex) -> list[str]:
    """Check that each role entity (or a proved alias of it) is in the quote, and in the order the quote gives.

    The first role is the subject. It must be the first role entity named in the quote, and the statement must name
    the entities in the quote's order.

    shortcut: only the first role and the statement are checked against the quote. Role labels are free text, so two
    labels swapped between entities that are listed in quote order pass, a swap among later roles passes, and a passive
    restatement of the quote is flagged although it is right. Upgrade with a model check of each role.
    """
    problems = []
    quote = claim.evidence.quote
    entity_ids = list(dict.fromkeys(entity_id for _, entity_id in roles))
    for entity_id in entity_ids:
        if not any(contains_folded(text=quote, needle=name) for name in index.surfaces[entity_id]):
            problems.append(REASON_ROLE_NOT_IN_QUOTE)
            break
    if len(entity_ids) > 1:
        in_quote = _order(text=quote, ids=entity_ids, index=index)
        in_statement = _order(text=claim.statement, ids=entity_ids, index=index)
        subject_moved = in_quote is not None and in_quote[0] != entity_ids[0]
        if subject_moved or (in_quote and in_statement and in_quote != in_statement):
            problems.append(REASON_ROLE_ORDER)
    return problems


def _order(*, text: str, ids: list[str], index: EntityIndex) -> list[str] | None:
    """Return the entity ids in the order their names first occur in a text, or None when one is absent."""
    folded = collapse_spaces(text)[0].casefold()
    positions = {}
    for entity_id in ids:
        found = [folded.find(name.casefold()) for name in index.surfaces[entity_id]]
        found = [position for position in found if position != -1]
        if not found:
            return None
        positions[entity_id] = min(found)
    return sorted(ids, key=positions.__getitem__)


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
