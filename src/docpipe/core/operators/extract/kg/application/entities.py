# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Entity and alias records of one document, built from the admission decisions."""

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from docpipe.core.operators.extract.kg.application.admission import (
    REASON_ADMISSION_FAILED,
    AdmissionResult,
    MentionGroup,
)
from docpipe.core.operators.extract.kg.application.text_matching import contains_folded
from docpipe.core.operators.extract.kg.domain.models import AliasClaim, PartyClaim
from docpipe.core.operators.extract.kg.domain.results import evidence_record
from docpipe.core.operators.graph.domain.identity import normalize_name
from docpipe.core.operators.graph.domain.models import DISPOSITION_ACCEPTED, DISPOSITION_FLAGGED, Evidence

REASON_ALIAS_UNPROVED = "alias_unproved"
REASON_ALIAS_CONFLICT = "alias_conflict"
REASON_ALIAS_MATCHES_ENTITY = "alias_matches_entity"
REASON_QUOTE_NOT_FOUND = "quote_not_found"
# A defined term such as "Lessor" is judged a label by admission; only the other drops make a bad short name.
_USABLE_SHORT_NAME_DROP = "label"
# Explicit definition phrases prove an alias even when the short name resembles another company name.
_STRONG_DEFINITION_INTRO = (
    r"(?:(?:hereinafter|hereafter|herein)(?:\s+referred\s+to\s+as)?"
    r"|referred\s+to\s+as"
    r"|also\s+known\s+as"
    r"|nachfolgend)\s+"
)
_OR_DEFINITION_INTRO = r"or\s+"
_CASED_OR_NUMERIC = frozenset({"Lu", "Ll", "Lt", "Nd"})
_DELIMITERS = (
    ('"', '"'),
    ("\u201c", "\u201d"),
    ("\u201e", "\u201c"),
    ("'", "'"),
    ("\u2018", "\u2019"),
    ("\u00ab", "\u00bb"),
    ("\u2039", "\u203a"),
    ("(", ")"),
    ("[", "]"),
)


@dataclass
class EntityIndex:
    """The admitted entities and aliases of a document, and how source-local references resolve to them."""

    entities: list[dict[str, Any]] = field(default_factory=list)
    aliases: list[dict[str, Any]] = field(default_factory=list)
    groups_by_ref: dict[str, MentionGroup] = field(default_factory=dict)
    surfaces: dict[str, list[str]] = field(default_factory=dict)
    skipped_names: dict[str, str] = field(default_factory=dict)
    counts: Counter[str] = field(default_factory=Counter)
    rejection_reasons: Counter[str] = field(default_factory=Counter)
    warnings: list[str] = field(default_factory=list)

    def entity_of(self, *, ref: str) -> MentionGroup | None:
        """Return the admitted group a source-local reference names, if there is one."""
        group = self.groups_by_ref.get(ref)
        return group if group is not None and group.admitted else None

    def positions_in(self, *, text: str) -> dict[str, int]:
        """Find the first mention of each admitted entity, preferring the longest name at each position."""
        pattern, names = self._surface_lookup
        positions: dict[str, int] = {}
        if pattern is None:
            return positions
        normalized = normalize_name(text)
        pos = 0
        while (match := pattern.search(normalized, pos)) is not None:
            if not _has_word_boundaries(text=normalized, start=match.start(), end=match.end()):
                pos = match.start() + 1
                continue
            for entity_id in names[match.group()]:
                positions.setdefault(entity_id, match.start())
            pos = match.end()
        return positions

    @cached_property
    def _surface_lookup(self) -> tuple[re.Pattern[str] | None, dict[str, list[str]]]:
        # Role checks start after all alias surfaces have been resolved.
        names: dict[str, list[str]] = defaultdict(list)
        for entity_id, surfaces in self.surfaces.items():
            for surface in surfaces:
                names[normalize_name(surface)].append(entity_id)
        if not names:
            return None, names
        alternatives = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
        return re.compile(rf"(?:{alternatives})"), names


def build_entities(
    *,
    document_id: str,
    admission: AdmissionResult,
    aliases: list[AliasClaim],
    parties: list[PartyClaim],
    skipped_names: dict[str, str],
) -> EntityIndex:
    """Build entity records for admitted groups, then resolve aliases against them.

    `skipped_names` maps the reference of every mention that was never a candidate (its quote was not found) to its name. A
    name that stands for two things of one answer is treated the same way, so its facts keep the words without a link.
    """
    index = EntityIndex(skipped_names=dict(skipped_names))
    ambiguous = set()
    for group in admission.groups:
        for ref in group.refs:
            if ref in index.groups_by_ref:
                ambiguous.add(ref)
            index.groups_by_ref[ref] = group
    for ref in ambiguous:  # one name for two things: a link by name would be a guess
        index.skipped_names[ref] = index.groups_by_ref.pop(ref).name
    admitted = [group for group in admission.groups if group.admitted]
    index.counts["admitted_names"] = len(admitted)
    rejected = [group for group in admission.groups if group.admitted is False]
    index.counts["rejected_names"] = len(rejected)
    index.rejection_reasons.update(group.drop_reason or "unspecified" for group in rejected)
    for group in admitted:
        index.surfaces[group.entity_id] = [group.name]
    _resolve_aliases(index=index, document_id=document_id, claims=aliases, admission=admission)
    roles = _party_roles(index=index, parties=parties)
    index.entities = [_entity_record(group=group, roles=roles[group.entity_id]) for group in admitted]
    return index


def _entity_record(*, group: MentionGroup, roles: dict[str, Evidence | None]) -> dict[str, Any]:
    """Return an entity record: its mention evidence, then the evidence of its supported party roles."""
    evidence = list(dict.fromkeys(mention.evidence for mention in group.mentions))
    evidence += [item for item in roles.values() if item is not None and item not in evidence]
    return {
        "entity_id": group.entity_id,
        "name": group.name,
        "entity_type": group.entity_type,
        "evidence": [evidence_record(evidence=item) for item in evidence],
        "party_roles": list(roles),
    }


def _party_roles(*, index: EntityIndex, parties: list[PartyClaim]) -> dict[str, dict[str, Evidence | None]]:
    """Keep each role whose own located quote holds the role text and the entity's name or a proved alias.

    The quote must name the entity itself: another entity's sentence says nothing about this one. Others are dropped
    with a warning.
    """
    roles: dict[str, dict[str, Evidence | None]] = defaultdict(dict)
    for party in parties:
        group = index.entity_of(ref=party.ref)
        if group is None:
            continue
        quote = party.evidence.quote
        if (
            party.evidence.located
            and group.entity_id in index.positions_in(text=quote)
            and contains_folded(text=quote, needle=party.role)
        ):
            roles[group.entity_id].setdefault(party.role, party.evidence)
        else:
            index.warnings.append(f"party role {party.role!r} of {group.name!r} is not in its quote and was omitted")
    return roles


def _resolve_aliases(
    *, index: EntityIndex, document_id: str, claims: list[AliasClaim], admission: AdmissionResult
) -> None:
    """Resolve every alias claim to an admitted entity, flagging unproved or colliding ones."""
    # Build from all admitted entity names upfront so line order cannot hide a collision.
    entity_owners: dict[str, set[str]] = defaultdict(set)
    for entity_id, surfaces in index.surfaces.items():
        for surface in surfaces:
            entity_owners[normalize_name(surface)].add(entity_id)

    resolved: list[tuple[AliasClaim, MentionGroup | None, list[str]]] = []
    for claim in claims:
        group = index.entity_of(ref=claim.ref)
        reasons = _alias_problems(claim=claim, group=group, admission=admission)
        if group is not None and entity_owners.get(normalize_name(claim.short_name), set()) - {group.entity_id}:
            reasons.append(REASON_ALIAS_MATCHES_ENTITY)
        if (
            group is None
            and index.groups_by_ref.get(claim.ref) is not None
            and index.groups_by_ref[claim.ref].admitted is None
        ):
            reasons.append(REASON_ADMISSION_FAILED)
        resolved.append((claim, group, reasons))
    owners: dict[str, set[str]] = defaultdict(set)
    for claim, group, reasons in resolved:
        if group is not None and not reasons:
            owners[normalize_name(claim.short_name)].add(group.entity_id)
    for claim, group, reasons in resolved:
        conflicted = len(owners[normalize_name(claim.short_name)]) > 1
        if conflicted and not reasons:
            reasons = [REASON_ALIAS_CONFLICT]
            index.counts["alias_conflicts"] += 1
        flags = list(dict.fromkeys(reasons))
        index.aliases.append(
            {
                "document_id": document_id,
                "entity_id": group.entity_id if group is not None else None,
                "short_name": claim.short_name,
                "full_name": claim.full_name,
                "evidence": evidence_record(evidence=claim.evidence),
                "disposition": DISPOSITION_FLAGGED if flags else DISPOSITION_ACCEPTED,
                "flag_reasons": flags,
            }
        )
        if group is not None and not flags:
            index.surfaces[group.entity_id].append(claim.short_name)


def _alias_problems(*, claim: AliasClaim, group: MentionGroup | None, admission: AdmissionResult) -> list[str]:
    """Return why an alias claim cannot link two names. Empty when the quote proves it."""
    problems = []
    quote = claim.evidence.quote
    if not claim.evidence.located:
        problems.append(REASON_QUOTE_NOT_FOUND)
    if group is None:
        problems.append(REASON_ALIAS_UNPROVED)
    elif normalize_name(claim.full_name) != normalize_name(group.name):
        problems.append(REASON_ALIAS_UNPROVED)
    if not _is_defined(quote=quote, full_name=claim.full_name, short_name=claim.short_name):
        problems.append(REASON_ALIAS_UNPROVED)
    short = normalize_name(claim.short_name)
    if short not in admission.short_names:
        return problems
    decision = admission.short_names[short]
    if decision is None:
        problems.append(REASON_ADMISSION_FAILED)
    elif not decision.keep and decision.reason != _USABLE_SHORT_NAME_DROP:
        problems.append(REASON_ALIAS_UNPROVED)
    return problems


def _is_defined(*, quote: str, full_name: str, short_name: str) -> bool:
    """Recognize a delimited short name directly after the full name or an explicit introductory phrase."""
    full = r"\s+".join(re.escape(word) for word in full_name.split())
    name = r"\s+".join(re.escape(word) for word in short_name.split())
    # Bare comma and "or" shapes match a sibling company name like "Acme Labs" for "Acme Holding".
    if _looks_like_sibling_name(full_name=full_name, short_name=short_name):
        lead_in = (
            rf"\s*(?:\(\s*(?:{_STRONG_DEFINITION_INTRO})?(?:the\s+)?"
            rf"|,\s*{_STRONG_DEFINITION_INTRO}(?:the\s+)?|)"
        )
    else:
        any_intro = rf"(?:{_STRONG_DEFINITION_INTRO}|{_OR_DEFINITION_INTRO})?(?:the\s+)?"
        lead_in = rf"\s*(?:\(\s*{any_intro}|,\s*{any_intro}|)"
    for a, b in _DELIMITERS:
        pattern = re.compile(rf"{full}{lead_in}{re.escape(a)}\s*{name}\s*{re.escape(b)}", re.IGNORECASE)
        for match in pattern.finditer(quote):
            if match.start() == 0 or not _joins_word(quote[match.start() - 1]):
                return True
    return False


def _looks_like_sibling_name(*, full_name: str, short_name: str) -> bool:
    """Return True when a multi-word short name reuses a word from `full_name` and adds a capitalized word."""
    full_words = set(re.findall(r"\w+", normalize_name(full_name)))
    short_tokens = re.findall(r"\w+", short_name)
    if len(short_tokens) < 2:
        return False
    shares_word = any(normalize_name(token) in full_words for token in short_tokens)
    adds_capitalized = any(token[0].isupper() and normalize_name(token) not in full_words for token in short_tokens)
    return shares_word and adds_capitalized


def _joins_word(char: str) -> bool:
    """Return True when `char` continues a word in spaced scripts, digits or identifiers."""
    # Unspaced scripts (CJK, Thai) use category Lo, so checking cased letters avoids blocking adjacent text.
    return char == "_" or unicodedata.category(char) in _CASED_OR_NUMERIC


def position_of(*, text: str, words: str) -> int | None:
    """Return where a text first holds the given words, ignoring case and spacing, or None."""
    text, words = normalize_name(text), normalize_name(words)
    start = text.find(words) if words else -1
    while start != -1:
        if _has_word_boundaries(text=text, start=start, end=start + len(words)):
            return start
        start = text.find(words, start + 1)
    return None


def _has_word_boundaries(*, text: str, start: int, end: int) -> bool:
    """Require a non-word neighbour on each side when the neighbour belongs to a spaced script, digit or underscore."""
    if start > 0 and _joins_word(text[start - 1]):
        return False
    return end == len(text) or not _joins_word(text[end])
