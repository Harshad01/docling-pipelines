# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Source-scoped view of the stored evidence: which documents a caller may see, and what they support."""

import json
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from docpipe.core.operators.graph.domain.identity import LocalKey
from docpipe.core.operators.graph.domain.models import (
    ALIAS_LINKED,
    CONTENT_REVISION_PREFIX,
    DISPOSITION_ACCEPTED,
    DocumentRows,
)

ACL_PROTECTED = "protected"
ACL_UNPROTECTED = "unprotected"
ACL_UNKNOWN = "unknown"


@dataclass(frozen=True)
class SetGrant:
    """What one trusted document set contributes: its ACL state and the exact revision of each of its documents."""

    set_id: str
    acl_state: str
    documents: Mapping[str, str | None]


@dataclass
class EvidenceProjection:
    """Evidence visible to one caller.

    `entity_groups` join local entities only through direct qualifying pairs whose two documents are both visible.
    """

    documents: list[str] = field(default_factory=list)
    entities: list[dict[str, Any]] = field(default_factory=list)
    entity_groups: list[list[LocalKey]] = field(default_factory=list)
    facts: list[dict[str, Any]] = field(default_factory=list)
    aliases: list[dict[str, Any]] = field(default_factory=list)
    incomplete_coverage: bool = False


def project_evidence(*, stored: dict[str, DocumentRows], caller: str, grants: list[SetGrant]) -> EvidenceProjection:
    """Project the stored documents through the caller's grants.

    A document is visible when some grant names it at its exact stored revision and either leaves the user check
    off (`unprotected`) or lists the caller in the document's current `allowed_users` (`protected`). An `unknown`
    grant contributes nothing. An authorized document whose revision cannot be proved is left out and flagged.
    """
    visible: dict[str, DocumentRows] = {}
    projection = EvidenceProjection()
    for grant in grants:
        if grant.acl_state not in (ACL_PROTECTED, ACL_UNPROTECTED):
            continue
        for document_id, revision in grant.documents.items():
            rows = stored.get(document_id)
            if rows is not None and not _authorized(rows=rows, caller=caller, acl_state=grant.acl_state):
                continue
            if (
                rows is None
                or revision is None
                or not revision.startswith(CONTENT_REVISION_PREFIX)
                or rows.document["source_revision"] != revision
            ):
                projection.incomplete_coverage = True
                continue
            visible[document_id] = rows

    projection.documents = sorted(visible)
    links = _visible_links(visible=visible)
    for document_id in projection.documents:
        rows = visible[document_id]
        projection.entities.extend({"document_id": document_id, **row} for row in _entities_with_mentions(rows=rows))
        projection.facts.extend(_usable_facts(document_id=document_id, rows=rows))
        projection.aliases.extend(
            {"document_id": document_id, **row} for row in rows.aliases if row["status"] == ALIAS_LINKED
        )
    keys = [(row["document_id"], row["local_id"]) for row in projection.entities]
    projection.entity_groups = _group(keys=keys, links=links)
    return projection


def _authorized(*, rows: DocumentRows, caller: str, acl_state: str) -> bool:
    """Tell whether the caller may see a document under the grant's access state."""
    if acl_state == ACL_UNPROTECTED:
        return True
    allowed_users = rows.document["allowed_users"]
    return allowed_users is not None and caller in json.loads(allowed_users)


def _entities_with_mentions(*, rows: DocumentRows) -> list[dict[str, Any]]:
    """Return source-local data and located mentions for each visible entity."""
    located: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for mention in rows.mentions:
        if mention["quote_start"] is not None and mention["quote_end"] is not None:
            located[mention["local_id"]].append(mention)
    return [
        {
            "local_id": row["local_id"],
            "name": row["name"],
            "entity_type": row["entity_type"],
            "party_roles_json": row["party_roles_json"],
            "mentions": located[row["local_id"]],
        }
        for row in rows.local_entities
        if row["local_id"] in located
    ]


def _usable_facts(*, document_id: str, rows: DocumentRows) -> list[dict[str, Any]]:
    """Return the accepted, grounded facts of a document with roles and evidence."""
    groundings_by_fact: dict[str, list[dict[str, Any]]] = defaultdict(list)
    roles_by_fact: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows.groundings:
        groundings_by_fact[row["fact_id"]].append(row)
    for row in rows.roles:
        roles_by_fact[row["fact_id"]].append(row)
    facts = []
    for fact in rows.facts:
        groundings = groundings_by_fact.get(fact["fact_id"])
        if fact["disposition"] != DISPOSITION_ACCEPTED or not groundings:
            continue
        roles = sorted(roles_by_fact.get(fact["fact_id"], []), key=lambda row: row["position"])
        facts.append({"document_id": document_id, **fact, "roles": roles, "groundings": groundings})
    return facts


def _visible_links(*, visible: dict[str, DocumentRows]) -> list[tuple[LocalKey, LocalKey]]:
    """Return the stored pairs whose two documents are visible and still at the revision the pair was scored at."""
    links: dict[tuple[LocalKey, LocalKey], None] = {}
    for rows in visible.values():
        for pair in rows.support:
            first, second = visible.get(pair["document_a"]), visible.get(pair["document_b"])
            if first is None or second is None:
                continue
            if (first.document["source_revision"], second.document["source_revision"]) != (
                pair["revision_a"],
                pair["revision_b"],
            ):
                continue
            links[((pair["document_a"], pair["local_a"]), (pair["document_b"], pair["local_b"]))] = None
    return list(links)


def _group(*, keys: list[LocalKey], links: list[tuple[LocalKey, LocalKey]]) -> list[list[LocalKey]]:
    """Group local entities that are linked through direct pairs."""
    parent = {key: key for key in keys}

    def find(key: LocalKey) -> LocalKey:
        """Return the group representative of a key."""
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    for first, second in links:
        if first in parent and second in parent:
            parent[find(first)] = find(second)
    groups: dict[LocalKey, list[LocalKey]] = {}
    for key in sorted(keys):
        groups.setdefault(find(key), []).append(key)
    return sorted(groups.values())
