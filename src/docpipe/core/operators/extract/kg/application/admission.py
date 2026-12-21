# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""One specific-thing admission check for every proposed name, run in fixed-size batches.

Names are grouped into candidates first: identical local mentions share a candidate, same-name mentions that the model
gave different ids in one answer stay apart. The check decides each candidate from its source text, whatever source
proposed it.
"""

import hashlib
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import batched

from docpipe.core.operators.extract.kg.application.answer_parsers import AdmissionDecision, parse_admission
from docpipe.core.operators.extract.kg.application.model_calls import AskModel
from docpipe.core.operators.extract.kg.application.prompts import (
    ADMISSION_BATCH_SIZE,
    ADMISSION_EXCERPTS,
    AdmissionCandidate,
    load_prompt,
    render_admission_message,
)
from docpipe.core.operators.extract.kg.domain.models import SOURCE_OPEN, SOURCE_SCHEMA, AliasClaim, Mention
from docpipe.core.operators.graph.domain.identity import normalize_name
from docpipe.core.operators.graph.domain.models import Evidence

REASON_ADMISSION_FAILED = "admission_failed"


@dataclass
class MentionGroup:
    """Mentions of one referent in a document. `admitted` is None until decided, and stays None when the batch failed."""

    key: str
    document_id: str
    mentions: list[Mention]
    admitted: bool | None = None
    entity_type: str | None = None
    drop_reason: str | None = None

    @property
    def name(self) -> str:
        """The name as the first mention wrote it."""
        return self.mentions[0].name

    @property
    def refs(self) -> set[str]:
        """The source-local references of all mentions."""
        return {mention.ref for mention in self.mentions}

    @property
    def entity_id(self) -> str:
        """A deterministic document-local id."""
        seed = f"{self.document_id}\x1f{self.key}"
        return f"ent_{hashlib.sha256(seed.encode()).hexdigest()[:20]}"


@dataclass
class AdmissionResult:
    """Decisions for entity candidates and for alias short names, and the names whose batch failed."""

    groups: list[MentionGroup] = field(default_factory=list)
    short_names: dict[str, AdmissionDecision | None] = field(default_factory=dict)
    failed_chunks: dict[int, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    calls: int = 0


def group_mentions(*, document_id: str, mentions: Sequence[Mention]) -> list[MentionGroup]:
    """Group the located mentions of a document into candidates, keeping homonyms apart.

    Mentions with one normalized name share a candidate. When one answer gives two different ids to one name, the
    name is ambiguous and each mention stays its own candidate, keyed by where it was found. When the quotes of one
    name carry different bracketed qualifiers, as in "Alex Lee (tenant)" and "Alex Lee (guarantor)", each qualifier
    is its own candidate.
    """
    refs_by_answer: dict[tuple[str, str], set[str]] = defaultdict(set)
    for mention in mentions:
        if mention.source in (SOURCE_OPEN, SOURCE_SCHEMA):
            refs_by_answer[(_answer_of(ref=mention.ref), normalize_name(mention.name))].add(mention.ref)
    ambiguous = {name for (_, name), refs in refs_by_answer.items() if len(refs) > 1}
    qualifiers: dict[str, set[str]] = defaultdict(set)
    for mention in mentions:
        if qualifier := _qualifier(mention=mention):
            qualifiers[normalize_name(mention.name)].add(qualifier)
    qualified = {name for name, found in qualifiers.items() if len(found) > 1}
    groups: dict[str, MentionGroup] = {}
    for mention in mentions:
        name = normalize_name(mention.name)
        if name in ambiguous:
            key = f"{name}\x1f{_place(evidence=mention.evidence)}"
        elif name in qualified:
            key = f"{name}\x1f{_qualifier(mention=mention)}"
        else:
            key = name
        groups.setdefault(key, MentionGroup(key=key, document_id=document_id, mentions=[])).mentions.append(mention)
    return list(groups.values())


def admit(
    *, document_id: str, mentions: Sequence[Mention], aliases: Sequence[AliasClaim], ask: AskModel
) -> AdmissionResult:
    """Decide every candidate name, in batches of `ADMISSION_BATCH_SIZE`, with the same prompt and rule.

    A batch that fails or answers wrongly leaves only its own names undecided (`admitted` None, `short_names` None) and
    names the chunks where those names occur in `failed_chunks`.
    """
    result = AdmissionResult(groups=group_mentions(document_id=document_id, mentions=mentions))
    candidates: list[_Candidate] = [_Candidate.of_group(group=group) for group in result.groups]
    seen: set[str] = set()
    for alias in aliases:
        short = normalize_name(alias.short_name)
        if short not in seen:
            seen.add(short)
            candidates.append(_Candidate.of_alias(alias=alias))
    system = load_prompt(name="admission")
    for batch in batched(candidates, ADMISSION_BATCH_SIZE):
        numbered = {f"n{number}": candidate for number, candidate in enumerate(batch, start=1)}
        message = render_admission_message(
            candidates=[candidate.prompt(candidate_id=cid) for cid, candidate in numbered.items()]
        )
        result.calls += 1
        try:
            decisions = parse_admission(text=ask(system=system, user=message), candidate_ids=list(numbered))
        except Exception as error:  # the batch's names stay unadmitted; the document is recorded failed
            _mark_failed(result=result, candidates=list(numbered.values()), error=error)
            continue
        for cid, candidate in numbered.items():
            candidate.apply(decision=decisions[cid], result=result)
    return result


@dataclass
class _Candidate:
    """A name sent to the check, from an entity group or an alias short name."""

    name: str
    proposed_type: str | None
    evidence: list[Evidence]
    group: MentionGroup | None = None

    @classmethod
    def of_group(cls, *, group: MentionGroup) -> "_Candidate":
        """Build the candidate of a mention group, with the first type any mention proposed."""
        types = [mention.entity_type for mention in group.mentions if mention.entity_type]
        return cls(
            name=group.name,
            proposed_type=types[0] if types else None,
            evidence=[mention.evidence for mention in group.mentions],
            group=group,
        )

    @classmethod
    def of_alias(cls, *, alias: AliasClaim) -> "_Candidate":
        """Build the candidate of an alias short name."""
        return cls(name=alias.short_name, proposed_type=None, evidence=[alias.evidence])

    def prompt(self, *, candidate_id: str) -> AdmissionCandidate:
        """Return what the model sees: the name, its proposed type and up to two distinct source excerpts."""
        excerpts = list(dict.fromkeys(evidence.quote for evidence in self.evidence))[:ADMISSION_EXCERPTS]
        return AdmissionCandidate(candidate_id, self.name, self.proposed_type, excerpts)

    def apply(self, *, decision: AdmissionDecision, result: AdmissionResult) -> None:
        """Record the decision on the group, or on the alias short name."""
        if self.group is None:
            result.short_names[normalize_name(self.name)] = decision
            return
        self.group.admitted = decision.keep
        self.group.entity_type = decision.entity_type
        self.group.drop_reason = decision.reason


def _mark_failed(*, result: AdmissionResult, candidates: Sequence[_Candidate], error: Exception) -> None:
    """Leave a failed batch's names undecided and name the chunks that held them."""
    result.warnings.append(f"admission failed for {len(candidates)} names ({type(error).__name__})")
    for candidate in candidates:
        if candidate.group is None:
            result.short_names[normalize_name(candidate.name)] = None
        for evidence in candidate.evidence:
            result.failed_chunks[evidence.chunk_sequence_number] = (
                f"{REASON_ADMISSION_FAILED}: the admission check failed for a name in the chunk"
            )


def _answer_of(*, ref: str) -> str:
    """Name the model answer a reference came from: its part before the first colon, such as `c3` in `c3:e1`."""
    return ref.partition(":")[0]


def _qualifier(*, mention: Mention) -> str:
    """Return the unquoted bracketed text right after the name in the mention's quote, or an empty string."""
    name = r"\s+".join(re.escape(word) for word in mention.name.split())
    found = re.search(rf"{name}\s*\(([^()\"\u201c\u201d\u201e\u00ab\u00bb]+)\)", mention.evidence.quote, re.IGNORECASE)
    return normalize_name(found.group(1)) if found else ""


def _place(*, evidence: Evidence) -> str:
    """Return where a mention was found, to tell homonyms apart."""
    return f"{evidence.chunk_sequence_number}:{evidence.quote_start}"
