# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Pure identity rules: name normalization, stable entity ids and cross-document grouping."""

import hashlib
import math
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from docpipe.core.operators.graph.domain.models import DECISION_AMBIGUOUS, DECISION_MERGED, DECISION_NEW

# A local entity is addressed by (document_id, producer-local entity id).
LocalKey = tuple[str, str]


@dataclass(frozen=True)
class Assignment:
    """Namespace entity chosen for one local entity, with the candidates it was weighed against."""

    entity_id: str
    decision: str
    candidates: tuple[tuple[str, float], ...] = ()


def normalize_name(name: str) -> str:
    """Casefold a name and collapse whitespace, counting every Unicode space (such as U+00A0) as a space."""
    spaced = "".join(" " if unicodedata.category(char) == "Zs" else char for char in name)
    return " ".join(spaced.split()).casefold()


def canonical_entity_id(*, namespace: str, name_key: str, first_member: LocalKey) -> str:
    """Return the entity id of a group, derived from its first member in `(document_id, local_id)` order."""
    seed = "\x1f".join((namespace, name_key, *first_member))
    return hashlib.sha256(seed.encode()).hexdigest()[:32]


def cosine(*, left: Sequence[float], right: Sequence[float]) -> float:
    """Return the cosine similarity of two vectors."""
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    return dot / (math.sqrt(sum(a * a for a in left)) * math.sqrt(sum(b * b for b in right)))


def pair_key(*, first: LocalKey, second: LocalKey) -> frozenset[LocalKey]:
    """Return the order-independent key of two local entities."""
    return frozenset((first, second))


def assign_name_group(
    *,
    namespace: str,
    name_key: str,
    members: Iterable[LocalKey],
    qualifying_pairs: Mapping[frozenset[LocalKey], float],
) -> dict[LocalKey, Assignment]:
    """Assign the same-name local entities of a namespace to entities, independent of arrival order.

    Members are taken in `(document_id, local_id)` order. One qualifying group merges, none starts a new
    entity, several start a separate entity marked ambiguous. A group never takes two entities of one document.

    Args:
        namespace: Graph namespace, part of every entity id.
        name_key: Normalized name shared by all members.
        members: Every current local entity with that name.
        qualifying_pairs: Score of each pair of members from different documents that reached the merge threshold.
    """
    clusters: list[list[LocalKey]] = []
    cluster_ids: list[str] = []
    assignments: dict[LocalKey, Assignment] = {}
    for member in sorted(members):
        scored = _qualifying_clusters(clusters=clusters, member=member, qualifying_pairs=qualifying_pairs)
        if len(scored) == 1:
            index = scored[0][0]
            clusters[index].append(member)
            assignments[member] = Assignment(cluster_ids[index], DECISION_MERGED)
            continue
        entity_id = canonical_entity_id(namespace=namespace, name_key=name_key, first_member=member)
        clusters.append([member])
        cluster_ids.append(entity_id)
        decision = DECISION_AMBIGUOUS if scored else DECISION_NEW
        candidates = tuple((cluster_ids[index], round(score, 6)) for index, score in scored)
        assignments[member] = Assignment(entity_id, decision, candidates)
    return assignments


def _qualifying_clusters(
    *,
    clusters: list[list[LocalKey]],
    member: LocalKey,
    qualifying_pairs: Mapping[frozenset[LocalKey], float],
) -> list[tuple[int, float]]:
    """Return `(cluster index, best pair score)` for each cluster the member qualifies against."""
    scored = []
    for index, cluster in enumerate(clusters):
        if any(other[0] == member[0] for other in cluster):
            continue
        scores = [
            qualifying_pairs[key]
            for other in cluster
            if (key := pair_key(first=other, second=member)) in qualifying_pairs
        ]
        if scores:
            scored.append((index, max(scores)))
    return scored
