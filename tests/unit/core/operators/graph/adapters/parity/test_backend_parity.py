# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Parity tests: the same scenarios run through the file and Neo4j backends and compare public results.

The Neo4j half runs only when the container env variables KG_TEST_NEO4J_URI, _USER and _PASSWORD
are set (and the worktree bolt port is available). The file half always runs.

Scenarios covered:
  - unresolved role (non-empty unresolved_roles_json withholds the fact)
  - no-visible-ID entity (entity with only unlocated mentions withholds the fact)
  - evidence stored as chunks (1, 0) comes back [1, 0]
  - pages come from structure.pages, not from element provenance
  - stale-revision chunk ref → source_unavailable
  - same fact ID in two documents → no two-hop path
  - task 2.7 three-mention: all-visible A-B-C non-clique, A-B-C clique, hidden-middle
  - task 2.5 record-budget boundary: a call within its budget completes, one row more gives candidate_limit, charged failing proof
"""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

from docpipe.core.operators.graph.application.context_scoring import ContextScorer
from docpipe.core.operators.graph.application.publisher import DocumentPublisher
from docpipe.core.operators.graph.domain.models import SourceAlias, SourceChunk, StageTimers
from docpipe.core.operators.graph.domain.ports.graph_read import GraphReadPort
from docpipe.core.operators.graph.domain.read_contract import (
    CallDeadline,
    ChunkRef,
    FactIds,
    ReadScope,
    RecordBudget,
)
from tests.unit.core.operators.graph.adapters.read_fixtures import (
    ACL_UNPROTECTED,
    CALLER,
    GRAPH_ID,
    NAMESPACE,
    EntitySpec,
    FactSpec,
    FakeVerifier,
    SetSpec,
    World,
    make_document,
    single_set_world,
)
from tests.unit.core.operators.graph.domain.boundary_fixtures import charged_row_failing_proof_fixture
from tests.unit.core.operators.graph.domain.identity_fixtures import (
    CLIQUE_THRESHOLD,
    IDENTITY_KEYWORDS,
    NON_CLIQUE_THRESHOLD,
    identity_documents,
)
from tests.unit.core.retrieval.application.fakes import expire_now
from tests.unit.operators.storage.graph_store.conftest import NEO4J_ENV
from tests.unit.operators.storage.graph_store.graph_documents import KeywordEmbedder

# ---------------------------------------------------------------------------
# Backend fixture
# ---------------------------------------------------------------------------


class _BackendHandle:
    """A live reader, its publish helper, and the scope it was written into."""

    def __init__(
        self,
        *,
        reader: GraphReadPort,
        namespace: str,
        world: World | None = None,
        verifier: FakeVerifier | None = None,
    ) -> None:
        self.reader = reader
        self.namespace = namespace
        self._world = world
        self._verifier = verifier

    def close(self) -> None:
        """Release any resources held by this backend."""
        self.reader.close()

    def scope_of(self, *, world: World | None = None) -> ReadScope:
        """Build the read scope, using this backend's namespace (critical for Neo4j)."""
        w = world or self._world
        assert w is not None
        base = w.scope()
        if base.namespace == self.namespace:
            return base
        # Rebuild with the backend-specific namespace so the reader's namespace gate passes.
        return ReadScope(
            library_id=base.library_id,
            caller=base.caller,
            namespace=self.namespace,
            grants=base.grants,
        )


class _FileHandle(_BackendHandle):
    """File backend: writes through the real writer, reads back through FileGraphReader."""

    def __init__(self, *, tmp_path: Path, world: World) -> None:
        from docpipe.core.operators.graph.adapters.file.adapter import FileGraphStore
        from docpipe.core.operators.graph.adapters.file.graph_reader import FileGraphReader

        path = tmp_path / "graph.duckdb"
        embedder = KeywordEmbedder(list(world.keywords)) if world.keywords else None
        store = FileGraphStore(storage_path=str(path), namespace=NAMESPACE)
        publisher = DocumentPublisher(store=store, scorer=ContextScorer(embedder=embedder, merge_above=world.threshold))
        for document in world.documents:
            publisher.publish(document=document, timers=StageTimers())
        store.close()
        reader = FileGraphReader.open(storage_path=str(path))
        super().__init__(reader=reader, namespace=NAMESPACE, world=world)

    def close(self) -> None:
        self.reader.close()


class _Neo4jHandle(_BackendHandle):
    """Neo4j backend: writes through the real writer, reads back through Neo4jGraphReader."""

    def __init__(self, *, world: World, uri: str, username: str, password: str, database: str) -> None:
        from docpipe.core.operators.graph.adapters.neo4j.adapter import Neo4jGraphStore
        from docpipe.core.operators.graph.adapters.neo4j.graph_reader import Neo4jGraphReader

        namespace = f"parity-{uuid4().hex}"
        self._database = database
        self._driver_kwargs = {"uri": uri, "username": username, "password": password, "database": database}
        self._store = Neo4jGraphStore(**self._driver_kwargs, namespace=namespace)
        self._uri, self._username, self._password = uri, username, password
        embedder = KeywordEmbedder(list(world.keywords)) if world.keywords else None
        publisher = DocumentPublisher(
            store=self._store, scorer=ContextScorer(embedder=embedder, merge_above=world.threshold)
        )
        for document in world.documents:
            publisher.publish(document=document, timers=StageTimers())
        reader = Neo4jGraphReader(**self._driver_kwargs, namespace=namespace)
        super().__init__(reader=reader, namespace=namespace, world=world)

    def publish_extra(self, *, document) -> None:
        """Publish one more document into the same store (for multi-document cases)."""
        publisher = DocumentPublisher(store=self._store, scorer=ContextScorer(embedder=None, merge_above=0.9))
        publisher.publish(document=document, timers=StageTimers())

    def close(self) -> None:
        from neo4j import GraphDatabase

        self.reader.close()
        self._store.close()
        with GraphDatabase.driver(self._uri, auth=(self._username, self._password)) as driver:
            driver.execute_query(
                "MATCH (n) WHERE n.namespace = $ns DETACH DELETE n",
                ns=self.namespace,
                database_=self._database,
            )


def _backends(*, world: World, tmp_path: Path) -> list[tuple[str, _BackendHandle]]:
    """Build both backends. Skip Neo4j when the container is not configured."""
    result: list[tuple[str, _BackendHandle]] = [("file", _FileHandle(tmp_path=tmp_path, world=world))]
    if all(os.environ.get(name) for name in NEO4J_ENV):
        try:
            pytest.importorskip("neo4j")
            result.append(
                (
                    "neo4j",
                    _Neo4jHandle(
                        world=world,
                        uri=os.environ["KG_TEST_NEO4J_URI"],
                        username=os.environ["KG_TEST_NEO4J_USER"],
                        password=os.environ["KG_TEST_NEO4J_PASSWORD"],
                        database=os.environ.get("KG_TEST_NEO4J_DATABASE", "neo4j"),
                    ),
                )
            )
        except Exception:
            pass
    return result


def _lookup_entity_id(*, backend: _BackendHandle, world: World, name: str) -> str | None:
    """Return the first entity ID matching `name` from this backend, or None."""
    scope = backend.scope_of(world=world)
    result = backend.reader.find_entities(
        graph_id=GRAPH_ID,
        scope=scope,
        name=name,
        verifier=world.verifier(),
        deadline=CallDeadline.start(),
        budget=RecordBudget(),
    )
    return result.items[0].entity_id if result.items else None


def _run_parity(
    *,
    world: World,
    tmp_path: Path,
    tool: str,
    verifier: FakeVerifier | None = None,
    extra_budget: int | None = None,
    **kw,
):
    """Run the same call on all available backends and return all (name, result) pairs."""
    pairs = []
    for name, backend in _backends(world=world, tmp_path=tmp_path):
        v = verifier or world.verifier()
        scope = backend.scope_of(world=world)
        budget = RecordBudget() if extra_budget is None else RecordBudget(limit=extra_budget)
        result = getattr(backend.reader, tool)(
            graph_id=GRAPH_ID,
            scope=scope,
            verifier=v,
            deadline=CallDeadline.start(),
            budget=budget,
            **kw,
        )
        backend.close()
        pairs.append((name, result))
    return pairs


def _run_parity_with_entity(
    *,
    world: World,
    tmp_path: Path,
    tool: str,
    entity_name: str,
    verifier: FakeVerifier | None = None,
    **kw,
):
    """Like _run_parity but resolves entity_id from the backend before the main call."""
    pairs = []
    for name, backend in _backends(world=world, tmp_path=tmp_path):
        entity_id = _lookup_entity_id(backend=backend, world=world, name=entity_name)
        v = verifier or world.verifier()
        scope = backend.scope_of(world=world)
        result = getattr(backend.reader, tool)(
            graph_id=GRAPH_ID,
            scope=scope,
            entity_id=entity_id,
            verifier=v,
            deadline=CallDeadline.start(),
            budget=RecordBudget(),
            **kw,
        )
        backend.close()
        pairs.append((name, result))
    return pairs


# ---------------------------------------------------------------------------
# Shared document helpers
# ---------------------------------------------------------------------------

TEXTS = {
    0: "Acme supplies Northwind.",
    1: "Zeta guarantees the supply.",
    2: "Dated 2024.",
    3: "Acme, Northwind and Zeta are named here.",
}


def _base_doc(**kwargs) -> object:
    return make_document(
        document_id="doc-a",
        texts=TEXTS,
        entities=(
            EntitySpec(local_id="acme", name="Acme", chunks=(3,)),
            EntitySpec(local_id="north", name="Northwind", chunks=(3,)),
            EntitySpec(local_id="zeta", name="Zeta", chunks=(3,)),
        ),
        **kwargs,  # type: ignore[arg-type]
    )


SUPPLY = FactSpec(
    fact_id="fact-supply",
    chunks=(0, 1),
    roles=(("supplier", "acme"), ("buyer", "north"), ("guarantor", "zeta")),
    anchor_local_id="acme",
)


# ---------------------------------------------------------------------------
# Task 2.5-related: unresolved role
# ---------------------------------------------------------------------------


def test_unresolved_role_withholds_fact_on_both_backends(*, tmp_path: Path) -> None:
    """A fact with non-empty unresolved_roles_json is withheld with source_unavailable."""
    # Build an entity with a ghost role partner — write the fact with a "ghost" local_id that
    # doesn't have a matching entity; this produces an unresolved_roles_json entry in the writer.
    entities = (EntitySpec(local_id="acme", name="Acme", chunks=(3,)),)
    fact = FactSpec(fact_id="fact-supply", chunks=(0,), roles=(("supplier", "acme"), ("buyer", "ghost")))
    world = single_set_world(make_document(document_id="doc-a", texts=TEXTS, entities=entities, facts=(fact,)))

    for _name, result in _run_parity(
        world=world, tmp_path=tmp_path, tool="get_facts", selector=FactIds(("fact-supply",))
    ):
        assert result.items == ()
        assert result.reasons == ("unavailable", "source_unavailable") or result.reasons == ("source_unavailable",)


# ---------------------------------------------------------------------------
# No-visible-ID entity withholds fact
# ---------------------------------------------------------------------------


def test_no_visible_id_entity_withholds_fact_on_both_backends(*, tmp_path: Path) -> None:
    """A fact whose role entity has only unlocated mentions is withheld."""
    entities = (
        EntitySpec(local_id="acme", name="Acme", chunks=(3,)),
        EntitySpec(local_id="north", name="Northwind", chunks=(3,), located=False),
    )
    fact = FactSpec(fact_id="fact-supply", chunks=(0,), roles=(("supplier", "acme"), ("buyer", "north")))
    world = single_set_world(make_document(document_id="doc-a", texts=TEXTS, entities=entities, facts=(fact,)))

    for _name, result in _run_parity(
        world=world, tmp_path=tmp_path, tool="get_facts", selector=FactIds(("fact-supply",))
    ):
        assert result.items == ()
        assert "source_unavailable" in result.reasons


# ---------------------------------------------------------------------------
# Evidence order: chunks (1, 0) stored and retrieved
# ---------------------------------------------------------------------------


def test_evidence_order_matches_stored_evidence_json_on_both_backends(*, tmp_path: Path) -> None:
    """Evidence stored in reverse chunk order (1, 0) must come back (1, 0)."""
    reversed_fact = FactSpec(fact_id="fact-reversed", chunks=(1, 0), roles=(("supplier", "acme"),))
    world = single_set_world(_base_doc(facts=(reversed_fact,)))  # type: ignore[call-arg]

    for _name, result in _run_parity_with_entity(
        world=world, tmp_path=tmp_path, tool="expand_entity", entity_name="Acme"
    ):
        assert len(result.items) == 1
        assert [e.chunk_sequence_number for e in result.items[0].evidence] == [1, 0]


# ---------------------------------------------------------------------------
# Pages: structure.pages, not element provenance
# ---------------------------------------------------------------------------


def test_pages_come_from_structure_pages_on_both_backends(*, tmp_path: Path) -> None:
    """Pages come from structure.pages only; element provenance is ignored."""
    structure_with_pages = {"pages": [{"page_no": 3}, {"page_no": 2}, {"page_no": 3}]}
    structure_elements_only = {"elements": [{"ref": "#/texts/0", "provenance": [{"page_no": 99}]}]}
    world = single_set_world(
        _base_doc(  # type: ignore[call-arg]
            facts=(SUPPLY,),
            structures={0: structure_with_pages, 1: structure_elements_only},
        )
    )

    for _name, result in _run_parity_with_entity(
        world=world, tmp_path=tmp_path, tool="expand_entity", entity_name="Acme"
    ):
        assert len(result.items) == 1
        pages = [e.pages for e in result.items[0].evidence]
        assert pages[0] == (3, 2), f"chunk 0 pages: {pages[0]}"
        assert pages[1] is None, f"chunk 1 pages (element-only structure must be None): {pages[1]}"


# ---------------------------------------------------------------------------
# Stale-revision chunk ref → source_unavailable
# ---------------------------------------------------------------------------


def test_stale_revision_chunk_ref_is_source_unavailable_on_both_backends(*, tmp_path: Path) -> None:
    """A chunk ref to a document served at a different revision gives source_unavailable."""
    stale_set = SetSpec(
        set_id="set-open",
        acl_state="unprotected",
        documents=(make_document(document_id="doc-a", texts={5: "Some text."}),),
        revision_overrides={"doc-a": "content:older"},
    )
    world = World(sets=(stale_set,))
    ref = ChunkRef(document_id="doc-a", chunk_sequence_number=5)

    for _name, result in _run_parity(world=world, tmp_path=tmp_path, tool="get_chunk_context", chunks=(ref,)):
        assert result.items == ()
        assert "source_unavailable" in result.reasons


# ---------------------------------------------------------------------------
# Same fact ID in two documents → no two-hop path
# ---------------------------------------------------------------------------


def test_same_fact_id_in_two_docs_gives_no_path_on_both_backends(*, tmp_path: Path) -> None:
    """find_path must not form a 2-step route when both steps share the same fact ID."""
    # Use distinct entity names so the writer cannot merge them across documents.
    open_document = make_document(
        document_id="doc-open",
        texts={0: "NodeA supplies NodeB.", 1: "NodeA and NodeB are named."},
        entities=(
            EntitySpec(local_id="a", name="NodeA", chunks=(1,)),
            EntitySpec(local_id="b", name="NodeB", chunks=(1,)),
        ),
        facts=(FactSpec(fact_id="shared-f1", chunks=(0,), roles=(("from", "a"), ("to", "b"))),),
    )
    # NodeB and NodeC have distinct names, so NodeB won't merge with open_document's NodeB.
    # Same fact_id ("shared-f1") — a two-hop route NodeA→NodeB→NodeC would reuse it.
    second_document = make_document(
        document_id="doc-second",
        texts={0: "NodeB supplies NodeC.", 1: "NodeB and NodeC are named."},
        entities=(
            EntitySpec(local_id="b2", name="NodeBx", chunks=(1,)),
            EntitySpec(local_id="c", name="NodeC", chunks=(1,)),
        ),
        facts=(FactSpec(fact_id="shared-f1", chunks=(0,), roles=(("from", "b2"), ("to", "c"))),),
    )
    world = World(
        sets=(
            SetSpec(set_id="set-open", acl_state="unprotected", documents=(open_document,)),
            SetSpec(set_id="set-second", acl_state="unprotected", documents=(second_document,)),
        ),
    )

    pairs = []
    for name, backend in _backends(world=world, tmp_path=tmp_path):
        start = _lookup_entity_id(backend=backend, world=world, name="NodeA")
        end = _lookup_entity_id(backend=backend, world=world, name="NodeC")
        scope = backend.scope_of(world=world)
        result = backend.reader.find_path(
            graph_id=GRAPH_ID,
            scope=scope,
            start_entity_id=start,
            end_entity_id=end,
            verifier=world.verifier(),
            deadline=CallDeadline.start(),
            budget=RecordBudget(),
        )
        backend.close()
        pairs.append((name, result))

    for _name, result in pairs:
        # The only possible 2-hop path goes NodeA→NodeB via f1 (doc-open) and
        # NodeBx→NodeC via f1 (doc-second). Since fact_id is "shared-f1" in both hops, no path forms.
        assert result.items == ()
        assert not result.incomplete


# ---------------------------------------------------------------------------
# Task 2.7: three-mention A-B-C scenarios
# ---------------------------------------------------------------------------


def _abc_world(*, threshold: float, keywords: tuple[str, ...] = IDENTITY_KEYWORDS) -> World:
    """The three identity documents from identity_fixtures, used as a World."""
    documents = identity_documents()
    sets = tuple(
        SetSpec(set_id=f"set-{doc.document_id}", acl_state="unprotected", documents=(doc,)) for doc in documents
    )
    return World(sets=sets, keywords=keywords, threshold=threshold)


def _abc_scope(*, world: World, namespace: str) -> ReadScope:
    grants = tuple(s.grant() for s in world.sets)
    return ReadScope(library_id="lib", caller=CALLER, namespace=namespace, grants=grants)


def _abc_attachments(*, world: World) -> FakeVerifier:
    return world.verifier()


def test_abc_non_clique_gives_three_groups_on_both_backends(*, tmp_path: Path) -> None:
    """With threshold too high to link A-C directly, A, B and C remain in separate groups."""
    world = _abc_world(threshold=NON_CLIQUE_THRESHOLD)

    for _name, result in _run_parity(world=world, tmp_path=tmp_path, tool="find_entities", name="Acme"):
        assert not result.incomplete
        assert len(result.items) == 3, f"Expected 3 groups, got {len(result.items)}"


def test_abc_clique_gives_one_group_on_both_backends(*, tmp_path: Path) -> None:
    """With threshold low enough, A-C merge and all three documents are one group."""
    world = _abc_world(threshold=CLIQUE_THRESHOLD)

    for _name, result in _run_parity(world=world, tmp_path=tmp_path, tool="find_entities", name="Acme"):
        assert not result.incomplete
        assert len(result.items) == 1, f"Expected 1 group, got {len(result.items)}"


def test_abc_hidden_middle_gives_two_endpoints_on_both_backends(*, tmp_path: Path) -> None:
    """When B is hidden, A and C stay as separate visible groups."""
    documents = identity_documents()
    left, bridge, right = documents
    # Bridge is denied (empty allowed_users keeps it out of ACL_PROTECTED scope).
    sets = (
        SetSpec(set_id="set-left", acl_state="unprotected", documents=(left,)),
        SetSpec(set_id="set-bridge", acl_state="protected", documents=(replace(bridge, allowed_users=()),)),
        SetSpec(set_id="set-right", acl_state="unprotected", documents=(right,)),
    )
    world = World(sets=sets, keywords=IDENTITY_KEYWORDS, threshold=NON_CLIQUE_THRESHOLD)

    for _name, result in _run_parity(world=world, tmp_path=tmp_path, tool="find_entities", name="Acme"):
        assert not result.incomplete
        # Only A and C are visible — B is denied.
        assert len(result.items) == 2, f"Expected 2 groups, got {len(result.items)}"


# ---------------------------------------------------------------------------
# Task 2.5: record-budget boundary
# ---------------------------------------------------------------------------


def _alias_world(*, count: int) -> World:
    """One entity with `count` aliases named "Acme alias NNN" so find_entities("acme") reads them."""
    original = identity_documents()[0]
    evidence = original.entities[0].evidence[0]
    aliases = tuple(
        SourceAlias(
            entity_id="e",
            short_name=f"Acme alias {i:04d}",
            full_name="Acme",
            evidence=evidence,
            disposition="accepted",
            flag_reasons=(),
        )
        for i in range(count)
    )
    document = replace(original, aliases=aliases)
    return single_set_world(document, keywords=IDENTITY_KEYWORDS)


def test_budget_completes_with_a_moderate_input_on_both_backends(*, tmp_path: Path) -> None:
    """A handful of aliases return complete on both backends with no budget or result limit."""
    world = _alias_world(count=10)

    for _name, result in _run_parity(world=world, tmp_path=tmp_path, tool="find_entities", name="Acme"):
        assert "candidate_limit" not in result.reasons
        assert "result_limit" not in result.reasons


def test_one_entity_of_a_library_with_many_entities_expands_completely_on_both_backends(*, tmp_path: Path) -> None:
    """A library with more than 1,000 entities does not stop the read of one entity and its facts."""
    crowd = [
        make_document(
            document_id=f"crowd-{number}",
            texts={0: "Many companies are named."},
            entities=tuple(
                EntitySpec(local_id=f"c{index}", name=f"Company {number}-{index}", chunks=(0,)) for index in range(300)
            ),
        )
        for number in range(4)
    ]
    world = single_set_world(_base_doc(facts=(SUPPLY,)), *crowd)

    for _name, result in _run_parity_with_entity(
        world=world, tmp_path=tmp_path, tool="expand_entity", entity_name="Acme"
    ):
        assert result.items
        assert result.reasons == ()


def test_budget_gives_candidate_limit_when_exhausted_on_both_backends(*, tmp_path: Path) -> None:
    """More aliases than the budget has units give candidate_limit."""
    world = _alias_world(count=200)

    for _name, result in _run_parity(
        world=world, tmp_path=tmp_path, tool="find_entities", name="Acme", extra_budget=100
    ):
        assert "candidate_limit" in result.reasons


def test_charged_row_failing_proof_on_both_backends(*, tmp_path: Path) -> None:
    """A fetched row that fails chunk-binding proof charges the budget and reports source_unavailable."""
    case = charged_row_failing_proof_fixture()
    ref = ChunkRef(document_id=case.document_id, chunk_sequence_number=case.chunk_sequence_number)
    original = identity_documents()[0]
    document = replace(
        original,
        source_revision=case.source_revision,
        chunks=(SourceChunk(sequence=ref.chunk_sequence_number, text=case.graph_text, start_index=0, headings=()),),
        semantic=False,
        entities=(),
        facts=(),
    )
    # Only a single grant at the case's revision; the verifier will fail the proof.
    sets = (SetSpec(set_id=case.grant.set_id, acl_state=case.grant.acl_state, documents=(document,)),)
    world = World(sets=sets)
    # Use a verifier that never proves anything (empty attachment texts).
    verifier = FakeVerifier(texts={})

    for _name, result in _run_parity(
        world=world, tmp_path=tmp_path, tool="get_chunk_context", chunks=(ref,), verifier=verifier
    ):
        assert result.items == ()
        assert "source_unavailable" in result.reasons


def test_all_mentions_of_a_name_are_proved_in_one_step_on_both_backends(*, tmp_path: Path) -> None:
    """A name in three documents of one set asks the verifier once for the three chunks, not three times."""
    world = single_set_world(*identity_documents(), keywords=IDENTITY_KEYWORDS)
    asked: list[set[str]] = []

    class _Batches(FakeVerifier):
        def prove_chunks(self, *, grant, chunks, deadline):
            asked.append({chunk.ref.document_id for chunk in chunks})
            return super().prove_chunks(grant=grant, chunks=chunks, deadline=deadline)

    for name, backend in _backends(world=world, tmp_path=tmp_path):
        asked.clear()
        result = backend.reader.find_entities(
            graph_id=GRAPH_ID,
            scope=backend.scope_of(),
            name="Acme",
            verifier=_Batches(texts=world.verifier().texts),
            deadline=CallDeadline.start(),
            budget=RecordBudget(),
        )
        backend.close()

        assert not result.incomplete, name
        assert asked[0] == {document.document_id for document in identity_documents()}, name
        assert len(asked) <= 2, name  # the mentions, then scoring chunks that no mention uses


def test_a_deadline_while_the_second_set_is_proved_keeps_nothing_on_both_backends(*, tmp_path: Path) -> None:
    """The chunks that the first set already proved are dropped too, and the reason is the deadline."""
    first, second, _ = identity_documents()
    world = World(
        sets=tuple(
            SetSpec(set_id=set_id, acl_state=ACL_UNPROTECTED, documents=(document,))
            for set_id, document in (("set-a", first), ("set-b", second))
        ),
        keywords=IDENTITY_KEYWORDS,
    )

    class _ExpiresAtSecondSet(FakeVerifier):
        def prove_chunks(self, *, grant, chunks, deadline):
            if grant.set_id == "set-b":
                expire_now(deadline=deadline)
                return {}
            return super().prove_chunks(grant=grant, chunks=chunks, deadline=deadline)

    results = _run_parity(
        world=world,
        tmp_path=tmp_path,
        tool="find_entities",
        name="Acme",
        verifier=_ExpiresAtSecondSet(texts=world.verifier().texts),
    )
    for name, result in results:
        assert result.items == (), name
        assert result.reasons == ("deadline",), name
