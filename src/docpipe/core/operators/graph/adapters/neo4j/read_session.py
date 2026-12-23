# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Per-call Neo4j row accounting and exact source proofs."""

from dataclasses import dataclass
from typing import Any

from neo4j import Transaction
from neo4j.exceptions import DriverError, Neo4jError

from docpipe.core.operators.graph.adapters.neo4j import read_queries as cypher
from docpipe.core.operators.graph.domain.ports.graph_read import ChunkBindingVerifier
from docpipe.core.operators.graph.domain.read_contract import (
    CallDeadline,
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
        self._grants = scope.grants_by_document()
        # Protected memberships carry the current attachment ACL decision from scope construction.
        revisions = {
            document: sorted(
                {candidate.source_revision for candidate in scope.membership_candidates(document_id=document)}
            )
            for document in self._grants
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

    def prove(self, *, row: Row) -> ProvedChunk | None:
        """Recheck each eligible attachment independently against current ACL and text."""
        document, revision = row["document_id"], row["revision"]
        text = row.get("text")
        if not text:
            self.reasons.append("source_unavailable")
            return None
        assert self._verifier is not None
        bindings = []
        for grant in self._grants[document]:
            if grant.documents[document] != revision:
                continue
            if self.deadline.expired():
                self.reasons.append("deadline")
                return None
            # The verifier checks the current ACL of this particular attachment before reading its text.
            proof = self._verifier.prove_chunk(
                grant=grant,
                document_id=document,
                source_revision=revision,
                chunk_sequence_number=row["sequence"],
                graph_text=text,
                deadline=self.deadline,
            )
            if self.deadline.expired():
                self.reasons.append("deadline")
                return None
            if (
                proof is not None
                and proof[0] == SourceGrant(set_id=grant.set_id, document_id=document, source_revision=revision)
                and proof[1] == text
            ):
                bindings.append(proof)
        if not bindings:
            self.reasons.append("source_unavailable")
            return None
        chunk = ProvedChunk(row=row, bindings=tuple(bindings))
        self._chunks[(document, row["sequence"])] = chunk
        return chunk
