# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The current scope of a run's graph handles, read again from the library instead of remembered."""

from __future__ import annotations

from dataclasses import dataclass, replace

from docpipe.core.operators.graph.domain.ports.graph_read import GraphReadPort
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ReadScope
from docpipe.core.retrieval.application.graph_handles import GraphHandleTable
from docpipe.core.retrieval.application.graph_target_resolution import GraphTargetResolver, TargetResolution


@dataclass(frozen=True, kw_only=True)
class CurrentTarget:
    """An open reader and the scope the caller holds on it right now."""

    reader: GraphReadPort
    scope: ReadScope


class CurrentTargets:
    """Resolves the library once, on first use, and answers for every handle from that one resolution.

    Make one per tool call and one per revalidation. A new object reads the membership, revisions and
    ACLs again, so a set that left the library or a revoked caller is seen by the next call.
    """

    def __init__(
        self,
        *,
        handles: GraphHandleTable,
        resolver: GraphTargetResolver,
        library_id: str,
        caller: str,
        deadline: CallDeadline,
    ) -> None:
        self._handles = handles
        self._resolver = resolver
        self._library_id = library_id
        self._caller = caller
        self._deadline = deadline
        self._resolution: TargetResolution | None = None

    def get(self, *, graph_id: str) -> CurrentTarget | None:
        """The target of a handle with its current scope, or None for an unknown handle or a target that is gone.

        The scope keeps only the sets the handle was issued for, so a set added to the library later never widens it.
        """
        binding = self._handles.binding(graph_id=graph_id)
        if binding is None:
            return None
        current = next((target for target in self._resolve().targets if target.key == binding.key), None)
        if current is None:
            return None
        grants = tuple(grant for grant in current.scope.grants if grant.set_id in binding.member_set_ids)
        scope = replace(current.scope, grants=grants)
        return CurrentTarget(reader=binding.reader, scope=scope) if scope.active_grants else None

    def _resolve(self) -> TargetResolution:
        """Resolve the library once for this object and cache the targets by their key."""
        if self._resolution is None:
            self._resolution = self._resolver.resolve(
                library_id=self._library_id, caller=self._caller, deadline=self._deadline
            )
        return self._resolution
