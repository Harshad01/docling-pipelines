# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Issues graph handles for the targets that are reachable and hold something the caller may read."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from docpipe.core.operators.graph.domain.ports.graph_read import GraphReadPort
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ReasonCode, RecordBudget
from docpipe.core.retrieval.application.graph_connections import GraphConnection
from docpipe.core.retrieval.application.graph_handles import GraphBinding, GraphHandleTable
from docpipe.core.retrieval.application.graph_target_resolution import GraphTargetResolver, ResolvedGraphTarget
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()


class GraphReaderOpener(Protocol):
    """Opens a read-only reader for one mapped connection and namespace. It may raise when the store is unusable."""

    def __call__(self, *, connection: GraphConnection, namespace: str) -> GraphReadPort: ...


@dataclass(frozen=True, kw_only=True)
class GraphInitialization:
    """The handles of one run, and why some targets have none. Notes hold fixed codes only."""

    handles: GraphHandleTable
    reasons: tuple[ReasonCode, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def incomplete(self) -> bool:
        """True when some target got no handle."""
        return bool(self.reasons)


class GraphTargetInitializer:
    """Opens each target within the call deadline and keeps it only when the caller can read a completed document."""

    def __init__(self, *, resolver: GraphTargetResolver, open_reader: GraphReaderOpener) -> None:
        self._resolver = resolver
        self._open_reader = open_reader

    def initialize(self, *, library_id: str, caller: str, deadline: CallDeadline) -> GraphInitialization:
        """Issue a handle for every target that opens and passes the probe; the rest are reported as unavailable."""
        resolution = self._resolver.resolve(library_id=library_id, caller=caller, deadline=deadline)
        handles = GraphHandleTable()
        reasons = list(resolution.reasons)
        for target in resolution.targets:
            reader = self._open_and_probe(target=target, deadline=deadline)
            if reader is None:
                reasons.append("unavailable")
                continue
            handles.issue(binding=GraphBinding(key=target.key, member_set_ids=target.member_set_ids, reader=reader))
        return GraphInitialization(handles=handles, reasons=tuple(dict.fromkeys(reasons)), notes=resolution.notes)

    def _open_and_probe(self, *, target: ResolvedGraphTarget, deadline: CallDeadline) -> GraphReadPort | None:
        """The open reader, or None when the target has nothing to read, cannot be opened or fails the probe."""
        if not target.scope.active_grants:
            return None
        try:
            reader = self._open_reader(connection=target.connection, namespace=target.scope.namespace)
        except Exception as exc:
            # Only the type is logged: the message may carry a host, a path or a credential.
            logger.warning("A graph store could not be opened: %s", type(exc).__name__)
            return None
        if self._holds_readable_document(reader=reader, target=target, deadline=deadline):
            return reader
        reader.close()
        return None

    @staticmethod
    def _holds_readable_document(*, reader: GraphReadPort, target: ResolvedGraphTarget, deadline: CallDeadline) -> bool:
        """The probe result: at least one completed document the caller may read."""
        try:
            probe = reader.has_authorized_completed_document(
                scope=target.scope, deadline=deadline, budget=RecordBudget()
            )
        except Exception as exc:
            logger.warning("A graph store probe failed: %s", type(exc).__name__)
            return False
        return not probe.incomplete and probe.items == (True,)
