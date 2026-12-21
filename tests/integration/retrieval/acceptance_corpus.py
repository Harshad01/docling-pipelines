# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The shared corpus of the graph acceptance tests: six sources in four document sets, one graph.

Northwind Ltd occurs in every source, so the entity is merged across them and each source adds a hop, a fact or an
alias around it. Each source also introduces one entity that only that source mentions; if that name is ever
reachable by a caller who may not see the source, the access check failed.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from tests.integration.retrieval.graph_world import (
    CALLER,
    STRANGER,
    Claim,
    GraphTarget,
    Nickname,
    Party,
    ReadSide,
    SetWriter,
    Source,
)

NORTHWIND = Party("nw", "Northwind Ltd")

OPEN_DOC = Source(
    doc_id="open-1",
    paragraphs=(
        "Acme Corp supplies steel freight to Northwind Ltd every quarter.",
        "Northwind Ltd (the Buyer) pays within thirty days of delivery.",
    ),
    parties=(Party("acme", "Acme Corp"), NORTHWIND),
    claims=(
        Claim(
            "open-fact",
            "Acme Corp supplies steel freight to Northwind Ltd every quarter.",
            roles=(("supplier", "acme"), ("buyer", "nw")),
        ),
    ),
    nicknames=(
        Nickname("nw", "the Buyer", "Northwind Ltd", "Northwind Ltd (the Buyer) pays within thirty days of delivery."),
    ),
)
AUTHORISED_DOC = Source(
    doc_id="prot-ok",
    paragraphs=(
        "Northwind Ltd ships goods through Harbor Logistics each month.",
        "Northwind Ltd leases storage space from Dockside Ltd weekly.",
    ),
    parties=(NORTHWIND, Party("harbor", "Harbor Logistics"), Party("dock", "Dockside Ltd")),
    claims=(
        Claim(
            "ok-fact",
            "Northwind Ltd ships goods through Harbor Logistics each month.",
            roles=(("shipper", "nw"), ("carrier", "harbor")),
        ),
        Claim(
            "ok-fact-2",
            "Northwind Ltd leases storage space from Dockside Ltd weekly.",
            roles=(("lessee", "nw"), ("lessor", "dock")),
        ),
    ),
    users=(CALLER,),
)
DENIED_DOC = Source(
    doc_id="prot-denied",
    paragraphs=(
        "Obsidian Bank finances the purchases of Northwind Ltd each year.",
        "Northwind Ltd (the Obligor) owes Obsidian Bank annual interest.",
    ),
    parties=(NORTHWIND, Party("obsidian", "Obsidian Bank")),
    claims=(
        Claim(
            "denied-fact",
            "Obsidian Bank finances the purchases of Northwind Ltd each year.",
            roles=(("financier", "obsidian"), ("borrower", "nw")),
        ),
    ),
    nicknames=(
        Nickname(
            "nw", "the Obligor", "Northwind Ltd", "Northwind Ltd (the Obligor) owes Obsidian Bank annual interest."
        ),
    ),
    users=(STRANGER,),
)
EMPTY_DOC = Source(
    doc_id="prot-empty",
    paragraphs=("Northwind Ltd insures its cargo with Quartz Insurance yearly.",),
    parties=(NORTHWIND, Party("quartz", "Quartz Insurance")),
    claims=(
        Claim(
            "empty-fact",
            "Northwind Ltd insures its cargo with Quartz Insurance yearly.",
            roles=(("insured", "nw"), ("insurer", "quartz")),
        ),
    ),
    users=(),
)
NULL_DOC = Source(
    doc_id="prot-null",
    paragraphs=("Northwind Ltd audits its books with Basalt Auditors yearly.",),
    parties=(NORTHWIND, Party("basalt", "Basalt Auditors")),
    claims=(
        Claim(
            "null-fact",
            "Northwind Ltd audits its books with Basalt Auditors yearly.",
            roles=(("audited", "nw"), ("auditor", "basalt")),
        ),
    ),
    users=None,
)
UNKNOWN_DOC = Source(
    doc_id="unknown-1",
    paragraphs=("Northwind Ltd retains Zephyr Counsel for legal reviews.",),
    parties=(NORTHWIND, Party("zephyr", "Zephyr Counsel")),
    claims=(
        Claim(
            "unknown-fact",
            "Northwind Ltd retains Zephyr Counsel for legal reviews.",
            roles=(("client", "nw"), ("counsel", "zephyr")),
        ),
    ),
    users=(CALLER,),
)

# kind -> (sources, whether the flow carries source ACLs over). The unknown set is written like a protected one
# and then loses its flag, so its documents keep an allow-list that must not be honoured.
SET_SOURCES: dict[str, tuple[Source, ...]] = {
    "open": (OPEN_DOC,),
    "protected": (AUTHORISED_DOC, DENIED_DOC),
    "empty": (EMPTY_DOC, NULL_DOC),
    "unknown": (UNKNOWN_DOC,),
}
ACL_FLAG: dict[str, bool | None] = {"open": False, "protected": True, "empty": True, "unknown": None}


ALL_SOURCES = {source.doc_id: source for sources in SET_SOURCES.values() for source in sources}


@dataclass(frozen=True)
class Combination:
    """A library over some of the sets, and what the reader may take from it."""

    name: str
    kinds: tuple[str, ...]
    documents: frozenset[str]
    aliases: frozenset[str]

    @property
    def facts(self) -> frozenset[str]:
        return frozenset(claim.fact_id for claim in self._claims())

    def visible_names(self) -> set[str]:
        return {party.name for doc_id in self.documents for party in ALL_SOURCES[doc_id].parties}

    def facts_around(self, *, name: str) -> set[str]:
        """The visible facts that have the named entity in one of their roles."""
        found = set()
        for doc_id in self.documents:
            source = ALL_SOURCES[doc_id]
            local_ids = {party.local_id for party in source.parties if party.name == name}
            found |= {claim.fact_id for claim in source.claims if local_ids & {local for _, local in claim.roles}}
        return found

    def _claims(self) -> list[Claim]:
        return [claim for doc_id in self.documents for claim in ALL_SOURCES[doc_id].claims]


COMBINATIONS = (
    Combination("open+protected", ("open", "protected"), frozenset({"open-1", "prot-ok"}), frozenset({"the Buyer"})),
    Combination("open+unknown", ("open", "unknown"), frozenset({"open-1"}), frozenset({"the Buyer"})),
    Combination("protected+unknown", ("protected", "unknown"), frozenset({"prot-ok"}), frozenset()),
    Combination("open+protected-empty", ("open", "empty"), frozenset({"open-1"}), frozenset({"the Buyer"})),
)
ENTITY_NAMES = tuple(
    dict.fromkeys(party.name for source in ALL_SOURCES.values() for party in source.parties if party != NORTHWIND)
)


@dataclass
class World:
    """All document sets written into one graph target, with libraries made over chosen sets."""

    root: Path
    target: GraphTarget
    read: ReadSide
    set_ids: dict[str, str]
    connection: str | None = None

    @classmethod
    def build(
        cls,
        *,
        root: Path,
        target: GraphTarget,
        connection: str | None = None,
        kinds: Sequence[str] = tuple(SET_SOURCES),
        read: ReadSide | None = None,
    ) -> World:
        """Write one document set per kind; pass ``read`` to put several graphs under one document-set store."""
        set_ids = {
            kind: cls.writer_of(kind=kind, root=root, target=target, connection=connection).run(
                sources=SET_SOURCES[kind]
            )
            for kind in kinds
        }
        read = read or ReadSide(root=root)
        for kind, set_id in set_ids.items():
            read.set_acl_flag(document_set_id=set_id, flag=ACL_FLAG[kind])
        return cls(root=root, target=target, read=read, set_ids=set_ids, connection=connection)

    @staticmethod
    def writer_of(*, kind: str, root: Path, target: GraphTarget, connection: str | None) -> SetWriter:
        return SetWriter(
            root=root,
            target=target,
            set_name=f"{kind} {target.namespace} {connection or ''}".replace("-", "_").strip(),
            protected=kind != "open",
            connection=connection,
        )

    @property
    def graph_stores(self) -> dict[str, dict[str, dict]]:
        return {self.target.backend: {self.connection or "default": self.target.reader}}

    def rewrite(self, kind: str, *sources: Source, graph_fails_for: Sequence[str] = ()) -> None:
        """Run the writers of one set again with new revisions of its documents, as a later flow run does."""
        writer = self.writer_of(kind=kind, root=self.root, target=self.target, connection=self.connection)
        set_id = writer.run(sources=sources, job_run_id=f"run-{uuid4().hex[:8]}", graph_fails_for=graph_fails_for)
        assert set_id == self.set_ids[kind]
        self.read.set_acl_flag(document_set_id=set_id, flag=ACL_FLAG[kind])

    def delete_from_graph(self, kind: str, *, document_id: str) -> None:
        self.writer_of(kind=kind, root=self.root, target=self.target, connection=self.connection).delete_from_graph(
            document_id=document_id
        )

    def library(self, *kinds: str) -> str:
        """A new library over the sets of these kinds."""
        name = f"library {len(self.read.libraries.list_libraries())} {'_'.join(kinds)}"
        return self.read.library_of(name, *(self.set_ids[kind] for kind in kinds))

    @contextmanager
    def every_set_open(self) -> Iterator[None]:
        """Lift the access checks for a moment, so a test can learn the ids of entities it must never reach."""
        for set_id in self.set_ids.values():
            self.read.set_acl_flag(document_set_id=set_id, flag=False)
        try:
            yield
        finally:
            for kind, set_id in self.set_ids.items():
                self.read.set_acl_flag(document_set_id=set_id, flag=ACL_FLAG[kind])


def fact_ids(items: Sequence[dict]) -> set[str]:
    return {item["fact_id"] for item in items}


def alias_names(items: Sequence[dict]) -> set[str]:
    return {alias["short_name"] for item in items for alias in item["matched_aliases"]}


def source_documents(items: Sequence[dict]) -> set[str]:
    """Documents that an entity lookup cites, as a mention or as an alias."""
    return {ref["document_id"] for item in items for ref in (*item["sources"], *item["matched_aliases"])}


def path_facts(items: Sequence[dict]) -> set[tuple[str, ...]]:
    """Each path as the fact ids of its hops, in order."""
    return {tuple(step["fact"]["fact_id"] for step in item["steps"]) for item in items}
