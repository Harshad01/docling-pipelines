# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Per-call Neo4j row accounting and exact source proofs."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from neo4j import Transaction
from neo4j.exceptions import DriverError, Neo4jError

from docpipe.core.operators.graph.adapters.neo4j import read_queries as cypher
from docpipe.core.operators.graph.domain.ports.graph_read import ChunkBindingVerifier, GraphChunk
from docpipe.core.operators.graph.domain.projection import SetGrant
from docpipe.core.operators.graph.domain.read_contract import (
    CallDeadline,
    ChunkRef,
    ReadEnvelope,
    ReadScope,
    ReasonCode,
    RecordBudget,
    SourceGrant,
    merge_reasons,
)
from docpipe.core.operators.graph.domain.visible_identity import support_read_stop

Row = dict[str, Any]


def backend_reason(*, error: DriverError | Neo4jError, deadline: CallDeadline) -> ReasonCode:
    """Use the transaction timeout code without returning driver diagnostics."""
    if deadline.expired() or (isinstance(error, Neo4jError) and "TimedOut" in (error.code or "")):
        return "deadline"
    return "unavailable"


@dataclass(frozen=True, kw_only=True)
class ProvedChunk:
    """A graph chunk bound to at least one current attachment."""

    row: Row
    bindings: tuple[tuple[SourceGrant, str], ...]

    @property
    def text(self) -> str:
        """Return the matching attachment text used in citations."""
        return self.bindings[0][1]


class ReadSession:
    """Track records, proofs and completeness for the duration of one transaction."""

    def __init__(
        self,
        *,
        transaction: Transaction,
        scope: ReadScope,
        deadline: CallDeadline,
        budget: RecordBudget,
        verifier: ChunkBindingVerifier | None,
    ) -> None:
        self.scope = scope
        self.deadline = deadline
        self.budget = budget
        self.reasons: list[ReasonCode] = []
        self._transaction = transaction
        self._verifier = verifier
        self._failure: ReasonCode | None = None
        # Protected memberships carry the current attachment ACL decision from scope construction.
        revisions = {
            document: sorted(
                {candidate.source_revision for candidate in scope.membership_candidates(document_id=document)}
            )
            for document in scope.grants_by_document()
        }
        self._params = {"ns": scope.namespace, "documents": list(revisions), "revisions": revisions}
        self._chunks: dict[tuple[str, int], ProvedChunk | None] = {}

    def envelope[T](self, items: list[T]) -> ReadEnvelope[T]:
        """Expose only the bounded coverage reasons recorded during this call."""
        if self.deadline.expired():
            self.reasons.append("deadline")
        reasons = merge_reasons(self.reasons)
        return ReadEnvelope(items=tuple(items), incomplete=bool(reasons), reasons=reasons)

    def rows(self, *, query: str, **params: Any) -> tuple[list[Any], bool]:
        """Read at most the remaining budget and return whether the query finished."""
        if self._failure is not None:
            self.reasons.append(self._failure)
            return [], False
        if reason := support_read_stop(budget=self.budget, deadline=self.deadline):
            self.reasons.append(reason)
            return [], False
        # The database emits only an overflow marker for the first row beyond the budget.
        # Exactly filling the budget therefore completes this query without charging a peek.
        remaining = self.budget.remaining
        statement = f"""
            CALL {{ {query} }}
            WITH row LIMIT $record_probe
            WITH collect(row) AS rows
            RETURN rows[..$record_budget] AS rows, size(rows) > $record_budget AS overflow
        """
        try:
            result = self._transaction.run(
                statement, self._params | params | {"record_budget": remaining, "record_probe": remaining + 1}
            ).single(strict=True)
        except (DriverError, Neo4jError) as error:
            self._failure = backend_reason(error=error, deadline=self.deadline)
            self.reasons.append(self._failure)
            return [], False
        rows: list[Any] = result["rows"]
        self.budget.charge(rows=len(rows))
        if result["overflow"]:
            self.reasons.append("candidate_limit")
        if self.deadline.expired():
            self.reasons.append("deadline")
            return [], False
        return rows, not result["overflow"]

    def chunk(self, *, document: str, sequence: int, revision: str | None = None) -> ProvedChunk | None:
        """Reuse a proved exact chunk, checking its required revision at each use."""
        key = (document, sequence)
        if key not in self._chunks:
            rows, complete = self.rows(query=cypher.CHUNK, document=document, sequence=sequence)
            if not complete:
                return None
            if len(rows) == 1:
                self._chunks[key] = self.prove(row=rows[0])
            else:
                # Scope query found nothing. If the document is in the grant, distinguish a stale
                # revision (document stored at a different revision) from a missing sequence.
                # If the document is not in the grant at all, leave it as unavailable.
                grant_revisions = self._params.get("revisions", {}).get(document, [])
                if grant_revisions:
                    stored, _ = self.rows(query=cypher.DOCUMENT_STORED_REVISION, document=document)
                    if stored and stored[0] not in grant_revisions:
                        self.reasons.append("source_unavailable")
                self._chunks[key] = None
        chunk = self._chunks[key]
        if revision is not None and (chunk is None or chunk.row["revision"] != revision):
            self.reasons.append("source_unavailable")
            return None
        return chunk

    def load_chunks(self, *, keys: Iterable[tuple[str, int]]) -> None:
        """Read and prove many chunks together, so that ``chunk`` finds them.

        A chunk that the graph does not return here is left to ``chunk``, which knows the exact reason.
        """
        wanted = [
            {"document": document, "sequence": sequence}
            for document, sequence in dict.fromkeys(keys)
            if (document, sequence) not in self._chunks
        ]
        if wanted:
            rows, _ = self.rows(query=cypher.CHUNKS, wanted=wanted)
            self._prove_rows(rows=rows)

    def prove(self, *, row: Row) -> ProvedChunk | None:
        """Recheck each eligible attachment independently against current ACL and text."""
        self._prove_rows(rows=[row])
        return self._chunks.get((row["document_id"], row["sequence"]))

    def _prove_rows(self, *, rows: list[Row]) -> None:
        """Prove graph chunks against every set that grants them; at the deadline none of them is kept."""
        chunks = [
            GraphChunk(
                ref=ChunkRef(document_id=row["document_id"], chunk_sequence_number=row["sequence"]),
                source_revision=row["revision"],
                text=row.get("text"),
            )
            for row in rows
        ]
        bindings: dict[ChunkRef, list[tuple[SourceGrant, str]]] = defaultdict(list)
        for grant in self.scope.active_grants:
            for ref, proof in self._proofs(grant=grant, chunks=chunks).items():
                bindings[ref].append(proof)
            if self.deadline.expired():
                self.reasons.append("deadline")
                return
        for row, chunk in zip(rows, chunks, strict=True):
            proved = bindings.get(chunk.ref)
            if not proved:
                self.reasons.append("source_unavailable")
            self._chunks[(row["document_id"], row["sequence"])] = (
                ProvedChunk(row=row, bindings=tuple(proved)) if proved else None
            )

    def _proofs(self, *, grant: SetGrant, chunks: list[GraphChunk]) -> dict[ChunkRef, tuple[SourceGrant, str]]:
        """Ask the verifier about the chunks this set grants, and keep only proofs of exactly those chunks."""
        assert self._verifier is not None
        granted = [
            chunk
            for chunk in chunks
            if chunk.text and grant.documents.get(chunk.ref.document_id) == chunk.source_revision
        ]
        if not granted:
            return {}
        # The verifier checks the current ACL of every document before reading its text.
        proofs = self._verifier.prove_chunks(grant=grant, chunks=granted, deadline=self.deadline)
        kept = {}
        for chunk in granted:
            source = SourceGrant(
                set_id=grant.set_id, document_id=chunk.ref.document_id, source_revision=chunk.source_revision
            )
            if proofs.get(chunk.ref) == (source, chunk.text):
                kept[chunk.ref] = proofs[chunk.ref]
        return kept
