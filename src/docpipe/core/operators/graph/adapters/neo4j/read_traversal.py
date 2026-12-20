# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Bounded role paths and NEXT walks over scoped, proved graph evidence."""

from collections.abc import Iterator
from heapq import nsmallest

from docpipe.core.operators.graph.adapters.neo4j import read_queries as cypher
from docpipe.core.operators.graph.adapters.neo4j.read_facts import ReadFacts
from docpipe.core.operators.graph.adapters.neo4j.read_identity import ReadIdentity
from docpipe.core.operators.graph.adapters.neo4j.read_session import ProvedChunk, ReadSession
from docpipe.core.operators.graph.domain.read_contract import (
    MAX_CHUNK_CONTEXT_ENTITIES,
    MAX_CHUNK_CONTEXT_FACTS,
    ChunkItem,
    ChunkRef,
    EntityId,
    GraphFact,
    GraphId,
    PathItem,
    PathStep,
    path_sort_key,
)


def _steps(*, facts: ReadFacts, start: EntityId) -> Iterator[PathStep]:
    """Produce one step per proved fact and neighbouring entity."""
    for fact in facts.expand(entity_id=start):
        roles: dict[str, str] = {}
        for role in fact.roles:
            roles.setdefault(role.entity_id, role.role)
        if start not in roles:
            continue
        for neighbor in sorted(roles.keys() - {start}):
            yield PathStep(
                from_entity_id=start, from_role=roles[start], fact=fact, to_role=roles[neighbor], to_entity_id=neighbor
            )


def _paths(*, call: ReadSession, facts: ReadFacts, start: EntityId, end: EntityId) -> Iterator[PathItem]:
    """Visit direct steps and then one more distinct fact through each viable bridge."""
    first_steps = list(_steps(facts=facts, start=start))
    for step in first_steps:
        if step.to_entity_id == end:
            yield PathItem(entity_ids=(start, end), steps=(step,))
    next_steps: dict[str, list[PathStep]] = {}
    for step in first_steps:
        bridge = EntityId(step.to_entity_id)
        if bridge == end:
            continue
        if call.deadline.expired():
            return
        if bridge not in next_steps:
            next_steps[bridge] = [hop for hop in _steps(facts=facts, start=bridge) if hop.to_entity_id == end]
        for hop in next_steps[bridge]:
            if hop.fact.fact_id != step.fact.fact_id:
                yield PathItem(entity_ids=(start, bridge, end), steps=(step, hop))


def paths(*, call: ReadSession, graph_id: GraphId, start: EntityId, end: EntityId, limit: int) -> list[PathItem]:
    """Keep the shortest visible paths under stable fact and entity ordering."""
    identity = ReadIdentity(call)
    identity.locate({start, end})
    if not (identity.members(start) and identity.members(end)):
        if not call.reasons:
            call.reasons.append("unavailable")
        return []
    facts = ReadFacts(session=call, identity=identity, graph_id=graph_id)
    candidates = _paths(call=call, facts=facts, start=start, end=end)
    result = nsmallest(limit + 1, candidates, key=lambda item: (*path_sort_key(path=item), item.entity_ids))
    if len(result) > limit:
        call.reasons.append("result_limit")
    return result[:limit]


def _walk(*, call: ReadSession, seed: ProvedChunk, count: int, forwards: bool) -> Iterator[ProvedChunk]:
    """Stop the NEXT walk at the first missing proof or changed source revision."""
    document, revision, sequence = seed.row["document_id"], seed.row["revision"], seed.row["sequence"]
    query = cypher.neighbor(forwards=forwards)
    for _ in range(count):
        rows, complete = call.rows(query=query, document=document, sequence=sequence)
        if not complete:
            return
        if not rows:
            current, checked = call.rows(query=cypher.DOCUMENT_REVISION, document=document, revision=revision)
            if checked and not current:
                call.reasons.append("source_unavailable")
            return
        row = rows[0]
        if row["revision"] != revision:
            call.reasons.append("source_unavailable")
            return
        chunk = call.prove(row=row)
        if chunk is None:
            return
        sequence = row["sequence"]
        yield chunk


def _windows(*, call: ReadSession, chunks: tuple[ChunkRef, ...], neighbors: int) -> Iterator[ProvedChunk]:
    """Visit chunks once in seed order and ascending sequence within each window."""
    visited: set[tuple[str, int]] = set()
    for ref in dict.fromkeys(chunks):
        before = len(call.reasons)
        seed = call.chunk(document=ref.document_id, sequence=ref.chunk_sequence_number)
        if seed is None:
            if before == len(call.reasons):
                call.reasons.append("unavailable")
            continue
        previous = list(_walk(call=call, seed=seed, count=neighbors, forwards=False))
        following = _walk(call=call, seed=seed, count=neighbors, forwards=True)
        for chunk in (*reversed(previous), seed, *following):
            key = (chunk.row["document_id"], chunk.row["sequence"])
            if key not in visited:
                visited.add(key)
                yield chunk


def _new_facts(*, call: ReadSession, facts: Iterator[GraphFact], seen: set[str]) -> tuple[GraphFact, ...]:
    """Keep only whole facts first encountered here under the call-wide cap."""
    items = []
    for fact in facts:
        if fact.fact_id in seen:
            continue
        if len(seen) == MAX_CHUNK_CONTEXT_FACTS:
            call.reasons.append("result_limit")
            break
        seen.add(fact.fact_id)
        items.append(fact)
    return tuple(items)


def _new_entities(
    *, call: ReadSession, identity: ReadIdentity, seen: set[str], document: str, sequence: int, revision: str
) -> tuple[str, ...]:
    """Keep projected entity IDs first encountered here under the call-wide cap."""
    rows, _ = call.rows(query=cypher.CHUNK_ENTITIES, document=document, sequence=sequence, revision=revision)
    candidates = {identity.resolve(name_key=row["name_key"], member=(document, row["local_id"])) for row in rows}
    new = sorted(candidates - {None} - seen)
    remaining = MAX_CHUNK_CONTEXT_ENTITIES - len(seen)
    if len(new) > remaining:
        call.reasons.append("result_limit")
    selected = tuple(new[:remaining])
    seen.update(selected)
    return selected


def chunk_context(
    *, call: ReadSession, graph_id: GraphId, chunks: tuple[ChunkRef, ...], neighbors: int
) -> list[ChunkItem]:
    """Return chunks that added at least one fact or projected entity."""
    identity = ReadIdentity(call)
    fact_reader = ReadFacts(session=call, identity=identity, graph_id=graph_id)
    seeds = {(ref.document_id, ref.chunk_sequence_number) for ref in chunks}
    seen_facts: set[str] = set()
    seen_entities: set[str] = set()
    items = []
    for chunk in _windows(call=call, chunks=chunks, neighbors=neighbors):
        document, sequence, revision = chunk.row["document_id"], chunk.row["sequence"], chunk.row["revision"]
        grounded = (
            fact
            for fact in fact_reader.selected(document=document, sequence=sequence, revision=revision)
            if any(entry.chunk_sequence_number == sequence for entry in fact.evidence)
        )
        facts = _new_facts(
            call=call,
            facts=grounded,
            seen=seen_facts,
        )
        entities = _new_entities(
            call=call, identity=identity, seen=seen_entities, document=document, sequence=sequence, revision=revision
        )
        if facts or entities:
            items.append(
                ChunkItem(
                    document_id=document,
                    chunk_sequence_number=sequence,
                    seed=(document, sequence) in seeds,
                    facts=facts,
                    entity_ids=entities,
                )
            )
    return items
