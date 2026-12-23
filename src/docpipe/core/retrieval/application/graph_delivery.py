# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The graph fields of a graph-arm response: the citable facts and the coverage of every graph call."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from docpipe.core.operators.graph.domain.read_contract import GraphFact, ReasonCode, merge_reasons
from docpipe.core.retrieval.application.evidence_assembly import graph_fact_to_public_dict
from docpipe.core.retrieval.application.graph_ledger import GraphCall
from docpipe.core.retrieval.application.graph_payloads import fit_whole_items


@dataclass(frozen=True, kw_only=True)
class GraphDelivery:
    """``graph_evidence`` and ``graph_coverage`` as plain data, ready for the response mapper.

    ``facts`` are the facts behind ``evidence``, in the same order.
    """

    facts: tuple[GraphFact, ...]
    evidence: tuple[dict[str, Any], ...]
    coverage: dict[str, Any]


def build_graph_delivery(
    *,
    initialization_reasons: Sequence[ReasonCode],
    calls: Sequence[GraphCall],
    facts: Sequence[GraphFact],
    delivery_reasons: Sequence[ReasonCode],
    max_chars: int,
) -> GraphDelivery:
    """Deduplicate and cut the facts by whole items, and aggregate the coverage.

    Top-level reasons are the union of the initialization, call and delivery reasons in first-occurrence
    order, so a later complete call never clears an earlier incomplete one. ``delivery_reasons`` carries what
    final revalidation or the loop's own trimming removed; cutting the list here adds ``output_limit``.
    """
    unique: dict[tuple[str, str], GraphFact] = {}
    for fact in facts:
        unique.setdefault((fact.graph_id, fact.fact_id), fact)
    kept, trimmed = fit_whole_items(
        items=[graph_fact_to_public_dict(fact=fact) for fact in unique.values()], max_chars=max_chars
    )
    reasons = merge_reasons(
        initialization_reasons,
        *(call.reasons for call in calls),
        delivery_reasons,
        ("output_limit",) if trimmed else (),
    )
    coverage = {
        "incomplete": bool(reasons),
        "reasons": list(reasons),
        "calls": [
            {"graph_id": call.graph_id, "tool": call.tool, "incomplete": call.incomplete, "reasons": list(call.reasons)}
            for call in calls
        ],
    }
    return GraphDelivery(facts=tuple(unique.values())[: len(kept)], evidence=tuple(kept), coverage=coverage)
