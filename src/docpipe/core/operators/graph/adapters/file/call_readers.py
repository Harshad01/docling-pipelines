# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The readers of one call, wired to the same session so every row is fetched and proved once."""

from __future__ import annotations

from dataclasses import dataclass

import duckdb

from docpipe.core.operators.graph.adapters.file.chunk_walk import ChunkWalk
from docpipe.core.operators.graph.adapters.file.fact_reader import FactReader
from docpipe.core.operators.graph.adapters.file.identity_reader import IdentityReader
from docpipe.core.operators.graph.adapters.file.path_search import PathSearch
from docpipe.core.operators.graph.adapters.file.read_session import ReadSession
from docpipe.core.operators.graph.adapters.file.source_reader import SourceReader
from docpipe.core.operators.graph.domain.ports.graph_read import ChunkBindingVerifier
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, GraphId, ReadScope, RecordBudget


@dataclass(frozen=True, kw_only=True)
class CallReaders:
    """Everything a tool read needs, sharing one session, budget and deadline."""

    session: ReadSession
    sources: SourceReader
    identity: IdentityReader
    facts: FactReader
    paths: PathSearch
    chunks: ChunkWalk

    @classmethod
    def open(
        cls,
        *,
        cursor: duckdb.DuckDBPyConnection,
        graph_id: GraphId,
        scope: ReadScope,
        verifier: ChunkBindingVerifier,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> CallReaders:
        """Start the readers of one call on its own cursor."""
        session = ReadSession(cursor=cursor, scope=scope, deadline=deadline, budget=budget)
        sources = SourceReader(session=session, verifier=verifier)
        identity = IdentityReader(session=session, sources=sources)
        facts = FactReader(session=session, sources=sources, identity=identity, graph_id=graph_id)
        paths = PathSearch(session=session, identity=identity, facts=facts)
        chunks = ChunkWalk(session=session, sources=sources, identity=identity, facts=facts)
        return cls(session=session, sources=sources, identity=identity, facts=facts, paths=paths, chunks=chunks)
