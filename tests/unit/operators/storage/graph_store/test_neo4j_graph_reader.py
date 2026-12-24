# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

from dataclasses import replace
from time import monotonic
from uuid import uuid4

import pytest

from docpipe.core.operators.graph.application.context_scoring import ContextScorer
from docpipe.core.operators.graph.application.publisher import DocumentPublisher
from docpipe.core.operators.graph.domain.models import SourceAlias, SourceChunk, StageTimers
from docpipe.core.operators.graph.domain.ports.graph_read import ChunkBindingVerifier
from docpipe.core.operators.graph.domain.read_contract import (
    ACL_PROTECTED,
    ACL_UNKNOWN,
    ACL_UNPROTECTED,
    CallDeadline,
    ChunkRef,
    DocumentId,
    EntityId,
    FactIds,
    ReadScope,
    RecordBudget,
    SetGrant,
    SourceGrant,
    projected_entity_id,
)
from tests.unit.core.operators.graph.domain.boundary_fixtures import (
    COLLISION_ATTRIBUTES_JSON,
    DEFAULT_GRAPH_ID,
    charged_row_failing_proof_fixture,
    first_chunk_51_facts_fixture,
    support_pair_with_failing_chunk_fixture,
)
from tests.unit.core.operators.graph.domain.identity_fixtures import (
    CALLER,
    CLIQUE_THRESHOLD,
    DOCUMENT_IDS,
    IDENTITY_KEYWORDS,
    IDENTITY_ORDERS,
    NON_CLIQUE_THRESHOLD,
    identity_documents,
    identity_grants,
)
from tests.unit.operators.storage.graph_store.conftest import NEO4J_ENV
from tests.unit.operators.storage.graph_store.graph_documents import KeywordEmbedder


class Attachments(ChunkBindingVerifier):
    def __init__(self, documents):
        self.allowed_users = {document.document_id: document.allowed_users for document in documents}
        self.texts = {
            (document.document_id, document.source_revision, chunk.sequence): chunk.text
            for document in documents
            for chunk in document.chunks
        }

    def prove_chunk(self, *, grant, document_id, source_revision, chunk_sequence_number, graph_text, deadline):
        if grant.acl_state == ACL_PROTECTED and CALLER not in (self.allowed_users.get(document_id) or ()):
            return None
        text = self.texts.get((document_id, source_revision, chunk_sequence_number))
        if not text or graph_text != text or grant.documents[document_id] != source_revision:
            return None
        return SourceGrant(set_id=grant.set_id, document_id=document_id, source_revision=source_revision), text


@pytest.fixture
def neo4j_backend():
    from os import environ

    if not all(environ.get(name) for name in NEO4J_ENV):
        pytest.skip("No Neo4j test server configured")
    pytest.importorskip("neo4j")
    from neo4j import GraphDatabase

    from docpipe.core.operators.graph.adapters.neo4j.adapter import Neo4jGraphStore
    from docpipe.core.operators.graph.adapters.neo4j.graph_reader import Neo4jGraphReader

    uri, username, password = (environ[name] for name in NEO4J_ENV)
    database = environ.get("KG_TEST_NEO4J_DATABASE", "neo4j")
    namespace = f"read-{uuid4().hex}"
    settings = {"uri": uri, "username": username, "password": password, "database": database}
    with GraphDatabase.driver(uri, auth=(username, password)) as driver:
        reader = Neo4jGraphReader(**settings, namespace=namespace)
        store = Neo4jGraphStore(**settings, namespace=namespace)
        yield reader, store, driver, database, namespace
        reader.close()
        store.close()
        driver.execute_query("MATCH (n) WHERE n.namespace = $ns DETACH DELETE n", ns=namespace, database_=database)


def publish(*, store, documents, threshold=CLIQUE_THRESHOLD, keywords=IDENTITY_KEYWORDS):
    publisher = DocumentPublisher(
        store=store, scorer=ContextScorer(embedder=KeywordEmbedder(list(keywords)), merge_above=threshold)
    )
    for document in documents:
        publisher.publish(document=document, timers=StageTimers())


def scope_for(*, namespace, grants):
    return ReadScope(library_id="library", caller=CALLER, namespace=namespace, grants=grants)


def read(*, reader, tool, scope, attachments, budget=None, deadline=None, **selectors):
    return getattr(reader, tool)(
        graph_id=DEFAULT_GRAPH_ID,
        scope=scope,
        verifier=attachments,
        deadline=deadline if deadline is not None else CallDeadline.start(),
        budget=budget if budget is not None else RecordBudget(),
        **selectors,
    )


def lookup(*, reader, scope, attachments, name):
    return read(reader=reader, tool="find_entities", scope=scope, attachments=attachments, name=name)


@pytest.mark.parametrize("order", IDENTITY_ORDERS)
@pytest.mark.parametrize("threshold,groups", [(NON_CLIQUE_THRESHOLD, 3), (CLIQUE_THRESHOLD, 1)])
def test_writer_identity_replays(*, neo4j_backend, order, threshold, groups):
    reader, store, _, _, namespace = neo4j_backend
    by_id = {
        document.document_id: replace(
            document,
            facts=tuple(replace(fact, fact_id=f"{fact.fact_id}-{document.document_id}") for fact in document.facts),
        )
        for document in identity_documents()
    }
    documents = tuple(by_id[document_id] for document_id in order)
    scope = scope_for(namespace=namespace, grants=identity_grants(documents=documents))
    attachments = Attachments(documents)
    expected = {
        projected_entity_id(namespace=namespace, name_key="acme", members=((document_id, "e"),))
        for document_id in DOCUMENT_IDS[:groups]
    }
    for _ in range(2):
        publish(store=store, documents=documents, threshold=threshold)
        result = lookup(reader=reader, scope=scope, attachments=attachments, name="Acme")
        assert not result.incomplete
        assert {item.entity_id for item in result.items} == expected
        _check_identity_connections(reader=reader, scope=scope, attachments=attachments, connected=groups == 1)


def _check_identity_connections(*, reader, scope, attachments, connected):
    args = {"reader": reader, "scope": scope, "attachments": attachments}
    left = lookup(**args, name="Vendor A").items[0]
    right = lookup(**args, name="Vendor C").items[0]
    path = read(
        **args, tool="find_path", start_entity_id=EntityId(left.entity_id), end_entity_id=EntityId(right.entity_id)
    )
    assert bool(path.items) == connected
    assert not path.incomplete
    expanded = read(**args, tool="expand_entity", entity_id=EntityId(left.entity_id))
    assert len(expanded.items) == 1
    fact = expanded.items[0]
    selected = read(**args, tool="get_facts", selector=FactIds(fact_ids=(fact.fact_id,)))
    evidence = fact.evidence[0]
    ref = ChunkRef(document_id=fact.document_id, chunk_sequence_number=evidence.chunk_sequence_number)
    context = read(**args, tool="get_chunk_context", chunks=(ref,))
    assert selected.items == context.items[0].facts == (fact,)
    assert set(context.items[0].entity_ids) == {role.entity_id for role in fact.roles}


@pytest.mark.parametrize(
    "left_acl,right_acl,right_users,visible_ids",
    [
        (ACL_UNPROTECTED, ACL_PROTECTED, (CALLER,), {"doc-a", "doc-c"}),
        (ACL_UNPROTECTED, ACL_UNKNOWN, (CALLER,), {"doc-a"}),
        (ACL_PROTECTED, ACL_UNKNOWN, (CALLER,), {"doc-a"}),
        (ACL_UNPROTECTED, ACL_PROTECTED, (), {"doc-a"}),
    ],
)
def test_mixed_sets_through_all_reads(*, neo4j_backend, left_acl, right_acl, right_users, visible_ids):
    reader, store, _, _, namespace = neo4j_backend
    left, bridge, right = identity_documents()
    left = replace(left, allowed_users=(CALLER,) if left_acl == ACL_PROTECTED else None)
    right = replace(
        right,
        allowed_users=right_users,
        facts=tuple(replace(fact, fact_id=f"{fact.fact_id}-right") for fact in right.facts),
    )
    bridge = replace(bridge, allowed_users=("somebody-else",))
    documents = (left, bridge, right)
    publish(store=store, documents=documents)
    scope = scope_for(
        namespace=namespace,
        grants=(
            SetGrant("left", left_acl, {left.document_id: left.source_revision}),
            SetGrant("right", right_acl, {right.document_id: right.source_revision} if "doc-c" in visible_ids else {}),
            SetGrant("denied", ACL_PROTECTED, {}),
        ),
    )
    attachments = Attachments(documents)
    args = {"reader": reader, "scope": scope, "attachments": attachments}
    acme = lookup(**args, name="Acme")
    assert {ref.document_id for item in acme.items for ref in item.sources} == visible_ids
    entity_id = EntityId(acme.items[0].entity_id)
    expanded = read(**args, tool="expand_entity", entity_id=entity_id)
    assert {fact.document_id for fact in expanded.items} == visible_ids
    by_id = read(**args, tool="get_facts", selector=FactIds(fact_ids=tuple(fact.fact_id for fact in expanded.items)))
    assert by_id == expanded
    mixed = read(**args, tool="get_facts", selector=FactIds(fact_ids=(expanded.items[0].fact_id, "missing-fact")))
    assert mixed.items == expanded.items[:1]
    assert mixed.reasons == ("unavailable",)
    for document in (left, right):
        document_id = document.document_id
        by_document = read(**args, tool="get_facts", selector=DocumentId(document_id=document_id))
        assert {fact.document_id for fact in by_document.items} == visible_ids & {document_id}
    refs = tuple(
        ChunkRef(document_id=doc.document_id, chunk_sequence_number=doc.chunks[-1].sequence) for doc in documents
    )
    context = read(**args, tool="get_chunk_context", chunks=refs, neighbors=2)
    assert {item.document_id for item in context.items} == visible_ids
    start = lookup(**args, name="Vendor A").items[0].entity_id
    end = projected_entity_id(namespace=namespace, name_key="vendor c", members=((right.document_id, "vendor"),))
    path = read(**args, tool="find_path", start_entity_id=EntityId(start), end_entity_id=end)
    assert bool(path.items) == (len(visible_ids) == 2)
    if path.items:
        assert [step.fact.evidence[0].document_id for step in path.items[0].steps] == ["doc-a", "doc-c"]


def test_first_chunk_keeps_fifty_whole_facts(neo4j_backend):
    reader, store, _, _, namespace = neo4j_backend
    ref, expected = first_chunk_51_facts_fixture()
    base = identity_documents()[0]
    original = base.facts[0]
    evidence = replace(original.evidence[0], chunk_sequence_number=ref.chunk_sequence_number)
    facts = tuple(
        replace(
            original,
            fact_id=fact.fact_id,
            roles=(),
            anchor_kind="document",
            anchor_id=base.document_id,
            evidence=(evidence,),
            attributes_json=COLLISION_ATTRIBUTES_JSON,
        )
        for fact in expected
    )
    document = replace(
        base,
        chunks=(SourceChunk(sequence=0, text=evidence.quote, start_index=0, headings=()),),
        entities=(),
        facts=facts,
    )
    publish(store=store, documents=(document,))
    scope = scope_for(namespace=namespace, grants=identity_grants(documents=(document,)))
    result = read(
        reader=reader, tool="get_chunk_context", scope=scope, attachments=Attachments((document,)), chunks=(ref,)
    )
    assert result.reasons == ("result_limit",)
    assert len(result.items) == 1
    assert [fact.fact_id for fact in result.items[0].facts] == [fact.fact_id for fact in expected[:50]]
    assert all(fact.evidence for fact in result.items[0].facts)
    assert all(fact.attributes_json == COLLISION_ATTRIBUTES_JSON for fact in result.items[0].facts)


@pytest.mark.parametrize("already_spent", [999, 1000])
def test_failed_proof_uses_last_record(*, neo4j_backend, already_spent):
    reader, store, _, _, namespace = neo4j_backend
    case = charged_row_failing_proof_fixture()
    ref = ChunkRef(document_id=case.document_id, chunk_sequence_number=case.chunk_sequence_number)
    document = replace(
        identity_documents()[0],
        source_revision=case.source_revision,
        chunks=(SourceChunk(sequence=ref.chunk_sequence_number, text=case.graph_text, start_index=0, headings=()),),
        semantic=False,
        entities=(),
        facts=(),
    )
    publish(store=store, documents=(document,))
    attachments = Attachments(())
    scope = scope_for(namespace=namespace, grants=(case.grant,))
    budget = RecordBudget(used=already_spent)
    result = read(
        reader=reader, tool="get_chunk_context", scope=scope, attachments=attachments, chunks=(ref,), budget=budget
    )
    assert budget.used == 1000
    assert result.items == ()
    assert result.reasons == (
        (case.expected_reason_at_limit if already_spent == 999 else case.expected_reason_over_limit),
    )


@pytest.mark.parametrize("count,reason", [(1000, ()), (1001, ("candidate_limit",))])
def test_scoped_alias_rows_hit_exact_record_boundary(*, neo4j_backend, count, reason):
    reader, store, _, _, namespace = neo4j_backend
    original = identity_documents()[0]
    evidence = original.entities[0].evidence[0]
    aliases = tuple(
        SourceAlias(
            entity_id="e",
            short_name=f"Alias {index}",
            full_name="Acme",
            evidence=evidence,
            disposition="accepted",
            flag_reasons=(),
        )
        for index in range(count)
    )
    document = replace(original, aliases=aliases)
    publish(store=store, documents=(document,))
    scope = scope_for(namespace=namespace, grants=identity_grants(documents=(document,)))
    budget = RecordBudget()
    result = read(
        reader=reader,
        tool="find_entities",
        scope=scope,
        attachments=Attachments((document,)),
        name="unrelated",
        budget=budget,
    )
    assert result.items == ()
    assert result.reasons == reason
    assert budget.used == 1000


def _shortcut_documents():
    left, bridge, right = identity_documents()
    evidence = replace(bridge.entities[0].evidence[0], quote="Acme steel glass freight with Vendor A and Vendor C.")
    evidence = replace(evidence, quote_end=len(evidence.quote))
    entities = tuple(
        replace(document.entities[1], entity_id=local_id, evidence=(evidence,))
        for document, local_id in ((left, "left-vendor"), (right, "right-vendor"))
    )
    shortcut = replace(
        left.facts[0],
        fact_id="private-shortcut",
        roles=(("sender", "left-vendor"), ("receiver", "right-vendor")),
        anchor_id="left-vendor",
        evidence=(evidence,),
    )
    bridge = replace(
        bridge,
        chunks=(replace(bridge.chunks[1], text=evidence.quote),),
        entities=entities,
        facts=(shortcut,),
    )
    right = replace(right, facts=(replace(right.facts[0], fact_id="right-vendor-shipment"),))
    return left, bridge, right


@pytest.mark.parametrize("access,hops", [(ACL_UNPROTECTED, 1), (ACL_UNKNOWN, 2)])
def test_hidden_shortcut_leaves_visible_two_fact_path(*, neo4j_backend, access, hops):
    reader, store, _, _, namespace = neo4j_backend
    documents = _shortcut_documents()
    publish(store=store, documents=documents)
    scope = scope_for(namespace=namespace, grants=identity_grants(documents=documents, bridge_acl=access))
    args = {"reader": reader, "scope": scope, "attachments": Attachments(documents)}
    start = lookup(**args, name="Vendor A").items[0].entity_id
    end = lookup(**args, name="Vendor C").items[0].entity_id
    result = read(**args, tool="find_path", start_entity_id=EntityId(start), end_entity_id=EntityId(end))
    assert not result.incomplete
    assert len(result.items[0].steps) == hops
    if hops == 2:
        assert len(result.items) == 1
        assert [step.fact.evidence[0].document_id for step in result.items[0].steps] == ["doc-a", "doc-c"]


@pytest.mark.parametrize("mode", ["gaps", "overlap", "lexical", "missing", "revision"])
def test_chunk_walk_uses_current_same_document_next(*, neo4j_backend, mode):
    reader, store, _, _, namespace = neo4j_backend
    left, bridge, _ = identity_documents()
    if mode == "lexical":
        bridge = replace(bridge, semantic=False, entities=())
    publish(store=store, documents=(left, bridge))
    scope = scope_for(namespace=namespace, grants=identity_grants(documents=(left, bridge)))
    attachments = Attachments((left, bridge))
    doc, sequence = bridge.document_id, {"gaps": 3, "overlap": 3, "lexical": 3, "missing": 4, "revision": 23}[mode]
    neighbors = 2 if mode in {"gaps", "overlap", "revision"} else 0
    if mode == "revision":
        _replace_on_proof(attachments=attachments, document=bridge, store=store)
    ref = ChunkRef(document_id=doc, chunk_sequence_number=sequence)
    refs = (ref, replace(ref, chunk_sequence_number=23), ref) if mode == "overlap" else (ref,)
    result = read(
        reader=reader,
        tool="get_chunk_context",
        scope=scope,
        attachments=attachments,
        chunks=refs,
        neighbors=neighbors,
    )
    expected = {"gaps": [(23, False)], "overlap": [(23, True)]}
    assert [(item.chunk_sequence_number, item.seed) for item in result.items] == expected.get(mode, [])
    assert result.reasons == {"missing": ("unavailable",), "revision": ("source_unavailable",)}.get(mode, ())


def _replace_on_proof(*, attachments, document, store):
    original = attachments.prove_chunk

    def prove(**kwargs):
        attachments.prove_chunk = original
        publish(store=store, documents=(replace(document, source_revision="content:replacement"),))
        return original(**kwargs)

    attachments.prove_chunk = prove


def test_completed_document_probe_never_creates_schema(neo4j_backend):
    reader, store, driver, database, namespace = neo4j_backend
    document = identity_documents()[0]
    scope = scope_for(namespace=namespace, grants=identity_grants(documents=(document,)))

    def probe():
        return reader.has_authorized_completed_document(
            scope=scope, budget=RecordBudget(), deadline=CallDeadline.start()
        )

    before = driver.execute_query("SHOW INDEXES YIELD name RETURN name ORDER BY name", database_=database).records
    assert probe().reasons == ("unavailable",)
    after = driver.execute_query("SHOW INDEXES YIELD name RETURN name ORDER BY name", database_=database).records
    assert after == before
    publish(store=store, documents=(document,))
    assert probe().items == (True,)
    assert not probe().incomplete


def test_real_transaction_timeout(*, neo4j_backend, monkeypatch):
    from docpipe.core.operators.graph.adapters.neo4j import read_queries

    reader, _, _, _, namespace = neo4j_backend
    scope = scope_for(namespace=namespace, grants=())
    monkeypatch.setattr(
        read_queries,
        "PROBE",
        "UNWIND range(1, 1000000) AS x UNWIND range(1, 1000000) AS y RETURN sum(sin(x + y)) AS row",
    )
    start = monotonic()
    result = reader.has_authorized_completed_document(
        scope=scope, budget=RecordBudget(), deadline=CallDeadline.start(remaining_seconds=0.2)
    )
    assert result.reasons == ("deadline",)
    assert monotonic() - start < 3


def test_backend_failure_is_bounded_and_generic(*, neo4j_backend, monkeypatch):
    reader, store, _, _, namespace = neo4j_backend
    document = identity_documents()[0]
    publish(store=store, documents=(document,))
    scope = scope_for(namespace=namespace, grants=identity_grants(documents=(document,)))
    assert reader.has_authorized_completed_document(
        scope=scope, budget=RecordBudget(), deadline=CallDeadline.start()
    ).items == (True,)
    monkeypatch.setattr(reader, "_database", "missing-database")
    result = lookup(reader=reader, scope=scope, attachments=Attachments((document,)), name="Acme")
    assert result.items == ()
    assert result.reasons == ("unavailable",)


def test_current_attachment_acl_controls_scope_and_proof(neo4j_backend):
    reader, store, _, _, namespace = neo4j_backend
    original = identity_documents()[0]
    document = replace(original, allowed_users=())
    publish(store=store, documents=(document,))
    membership = {document.document_id: document.source_revision}
    scope = scope_for(namespace=namespace, grants=(SetGrant("protected", ACL_PROTECTED, membership),))
    args = {"reader": reader, "scope": scope, "attachments": Attachments((original,))}
    assert lookup(**args, name="Acme").items
    assert reader.has_authorized_completed_document(
        scope=scope, budget=RecordBudget(), deadline=CallDeadline.start()
    ).items == (True,)

    ref = ChunkRef(document_id=document.document_id, chunk_sequence_number=document.chunks[-1].sequence)
    args["attachments"] = Attachments((document,))
    result = read(**args, tool="get_chunk_context", chunks=(ref,))
    assert result.items == ()
    assert result.reasons == ("source_unavailable",)

    args["scope"] = replace(scope, grants=(SetGrant("protected", ACL_PROTECTED, {}),))
    hidden = read(**args, tool="get_chunk_context", chunks=(ref,))
    missing = read(**args, tool="get_chunk_context", chunks=(replace(ref, document_id="nonexistent"),))
    assert hidden == missing
    assert hidden.reasons == ("unavailable",)


def _scoring_document(*, original, pairs, side):
    rows = [(getattr(pair, f"{side}_chunk"), getattr(pair, f"{side}_text")) for pair in pairs]
    revision = getattr(pairs[0], f"{side}_revision")
    evidence = tuple(
        replace(original.entities[0].evidence[0], chunk_sequence_number=sequence, quote=text, quote_end=len(text))
        for sequence, text in rows
    )
    chunks = tuple(SourceChunk(sequence=sequence, text=text, start_index=0, headings=()) for sequence, text in rows)
    return replace(
        original,
        source_revision=revision,
        chunks=chunks,
        entities=(replace(original.entities[0], evidence=evidence),),
        facts=(),
    )


def test_one_unproved_scoring_chunk_preserves_other_proved_pair(neo4j_backend):
    reader, store, driver, database, namespace = neo4j_backend
    case = support_pair_with_failing_chunk_fixture()
    documents = tuple(
        _scoring_document(original=original, pairs=case.pairs, side=side)
        for original, side in zip(identity_documents()[:2], ("left", "right"), strict=True)
    )
    publish(store=store, documents=documents, keywords=("a0", "a1", "b0", "b1"))
    for pair in case.pairs:
        driver.execute_query(
            "MATCH (a:KGLocalEntity {namespace:$ns, document_id:$a}), "
            "(b:KGLocalEntity {namespace:$ns, document_id:$b}) "
            "CREATE (a)-[:SAME_NAME_SUPPORT {name_key:'acme', revision_a:$rev_a, revision_b:$rev_b, "
            "chunk_a:$chunk_a, chunk_b:$chunk_b}]->(b)",
            ns=namespace,
            a=pair.left[0],
            b=pair.right[0],
            rev_a=pair.left_revision,
            rev_b=pair.right_revision,
            chunk_a=pair.left_chunk,
            chunk_b=pair.right_chunk,
            database_=database,
        )
    attachments = Attachments(documents)
    for (document, sequence), text in case.attachment_texts.items():
        revision = next(source.source_revision for source in documents if source.document_id == document)
        attachments.texts[(document, revision, sequence)] = text
    scope = replace(case.scope, namespace=namespace, caller=CALLER)
    result = lookup(reader=reader, scope=scope, attachments=attachments, name="Acme")
    assert result.reasons == ("source_unavailable",)
    assert len(result.items) == 1
    assert {source.document_id for source in result.items[0].sources} == set(DOCUMENT_IDS[:2])


def test_incomplete_role_support_withholds_fact(neo4j_backend):
    reader, store, _, _, namespace = neo4j_backend
    documents = identity_documents()
    publish(store=store, documents=documents)
    scope = scope_for(namespace=namespace, grants=identity_grants(documents=documents))
    args = {"reader": reader, "scope": scope, "attachments": Attachments(documents), "tool": "get_facts"}
    selector = DocumentId(document_id=documents[0].document_id)
    assert read(**args, selector=selector).items
    result = read(**args, selector=selector, budget=RecordBudget(limit=14))
    assert result.reasons == ("candidate_limit",)
    assert result.items == ()


@pytest.mark.parametrize("state", ["denied", "unknown", "revoked", "deleted"])
def test_missing_identity_bridge_preserves_visible_endpoints(*, neo4j_backend, state):
    reader, store, driver, database, namespace = neo4j_backend
    left, bridge, right = identity_documents()
    right = replace(right, facts=(replace(right.facts[0], fact_id="right-vendor-shipment"),))
    documents = (left, bridge, right)
    publish(store=store, documents=documents, threshold=NON_CLIQUE_THRESHOLD)
    baseline = scope_for(namespace=namespace, grants=identity_grants(documents=(left, right)))
    state_grants = {"denied": ACL_PROTECTED, "unknown": ACL_UNKNOWN, "revoked": ACL_PROTECTED}
    attachments = Attachments(documents)
    if state == "deleted":
        driver.execute_query(
            "MATCH (n {namespace:$ns, document_id:$document}) DETACH DELETE n",
            ns=namespace,
            document=bridge.document_id,
            database_=database,
        )
        grant = SetGrant("bridge", ACL_PROTECTED, {bridge.document_id: bridge.source_revision})
    else:
        if state == "revoked":
            admitted = scope_for(namespace=namespace, grants=identity_grants(documents=documents))
            assert len(lookup(reader=reader, scope=admitted, attachments=attachments, name="Acme").items) == 3
        attachments.allowed_users[bridge.document_id] = ()
        grant = SetGrant("bridge", state_grants[state], {})
    scope = replace(baseline, grants=(*baseline.grants, grant))
    expected = lookup(reader=reader, scope=baseline, attachments=attachments, name="Acme")
    assert lookup(reader=reader, scope=scope, attachments=attachments, name="Acme") == expected
    _check_identity_connections(reader=reader, scope=scope, attachments=attachments, connected=False)


def test_lookup_projects_only_visible_names_and_aliases(neo4j_backend):
    reader, store, driver, database, namespace = neo4j_backend
    open_doc, denied, _ = identity_documents()
    evidence = open_doc.entities[0].evidence[0]
    public_quote = f"{evidence.quote} Public Alias"
    alias = SourceAlias(
        "e", "Public Alias", "Acme", replace(evidence, quote=public_quote, quote_end=len(public_quote)), "accepted", ()
    )
    open_doc = replace(
        open_doc, aliases=(alias,), chunks=(open_doc.chunks[0], replace(open_doc.chunks[1], text=public_quote))
    )
    private_alias = replace(alias, short_name="Private Alias", evidence=denied.entities[0].evidence[0])
    denied = replace(denied, aliases=(private_alias,))
    publish(store=store, documents=(denied, open_doc))
    driver.execute_query(
        "MATCH (n:KGEntity {namespace:$ns}) SET n.name='Private Name', n.entity_type='Private Type'",
        ns=namespace,
        database_=database,
    )
    scope = scope_for(
        namespace=namespace, grants=(*identity_grants(documents=(open_doc,)), SetGrant("denied", ACL_PROTECTED, {}))
    )
    args = {"reader": reader, "scope": scope, "attachments": Attachments((open_doc, denied))}
    result = read(**args, tool="find_entities", name="  PUBLIC\u00a0alias ", entity_type="org")
    assert not result.incomplete
    item = result.items[0]
    assert (item.name, item.entity_type) == ("Acme", "ORG")
    assert [alias.short_name for alias in item.matched_aliases] == ["Public Alias"]
    assert lookup(**args, name="Private").items == ()


def _ordered_evidence_document():
    original = identity_documents()[0]
    fact = original.facts[0]
    ref = "#/texts/0"
    first = replace(fact.evidence[0], source_refs=(ref,))
    second = replace(first, chunk_sequence_number=3, source_refs=())
    attributes = '{"literals":{},"time":null,"diagnostics":{"value_checks":[{"evidence_index":1}]}}'
    nary = replace(
        fact, roles=(*fact.roles, ("observer", "observer")), evidence=(first, second), attributes_json=attributes
    )
    flagged = replace(nary, fact_id="flagged", disposition="flagged")
    observer = replace(original.entities[1], entity_id="observer", name="Observer")
    # Pages come from structure.pages, not from elements[*].provenance (parity with the file reader).
    structure = {"pages": [{"page_no": 7}], "elements": [{"ref": ref, "provenance": [{"page_no": 99}]}]}
    return replace(
        original,
        entities=(*original.entities, observer),
        facts=(nary, flagged),
        chunks=(replace(original.chunks[0], text=second.quote), replace(original.chunks[1], structure=structure)),
    )


def test_nary_fact_keeps_native_provenance_and_evidence_indices(neo4j_backend):
    reader, store, _, _, namespace = neo4j_backend
    document = _ordered_evidence_document()
    publish(store=store, documents=(document,))
    scope = scope_for(namespace=namespace, grants=identity_grants(documents=(document,)))
    attachments = Attachments((document,))
    args = {"reader": reader, "scope": scope, "attachments": attachments, "tool": "get_facts"}
    selector = DocumentId(document_id=document.document_id)
    result = read(**args, selector=selector)
    assert len(result.items) == 1
    fact = result.items[0]
    assert [role.role for role in fact.roles] == ["carrier", "vendor", "observer"]
    # Pages come from structure.pages (page_no 7), not from element provenance (page_no 99).
    assert [(item.chunk_sequence_number, item.pages) for item in fact.evidence] == [(11, (7,)), (3, None)]
    attachments.texts[(document.document_id, document.source_revision, 3)] = "different text"
    stale = read(**args, selector=selector)
    assert stale.items == ()
    assert stale.reasons == ("source_unavailable",)


def test_path_expansion_caps_visible_fanout(neo4j_backend):
    reader, store, _, _, namespace = neo4j_backend
    original = identity_documents()[0]
    facts = tuple(replace(original.facts[0], fact_id=f"shipment-{index:03d}") for index in range(101))
    document = replace(original, facts=facts)
    publish(store=store, documents=(document,))
    scope = scope_for(namespace=namespace, grants=identity_grants(documents=(document,)))
    args = {"reader": reader, "scope": scope, "attachments": Attachments((document,))}
    start = lookup(**args, name="Acme").items[0].entity_id
    end = lookup(**args, name="Vendor A").items[0].entity_id
    result = read(**args, tool="find_path", start_entity_id=EntityId(start), end_entity_id=EntityId(end), limit=20)
    assert result.reasons == ("fanout_limit", "result_limit")
    assert [path.steps[0].fact.fact_id for path in result.items] == [fact.fact_id for fact in facts[:20]]


def _document_with_unlocated_vendor():
    """Vendor fact cannot be projected because the vendor entity has no located mention."""
    original = identity_documents()[0]
    acme, vendor = original.entities
    unlocated = replace(
        vendor, evidence=tuple(replace(item, quote_start=None, quote_end=None) for item in vendor.evidence)
    )
    projectable = replace(original.facts[0], fact_id="carrier-only", roles=(("carrier", "e"),))
    return replace(original, entities=(acme, unlocated), facts=(original.facts[0], projectable))


@pytest.fixture
def withheld_fact_read(neo4j_backend):
    reader, store, _, _, namespace = neo4j_backend
    document = _document_with_unlocated_vendor()
    publish(store=store, documents=(document,))
    scope = scope_for(namespace=namespace, grants=identity_grants(documents=(document,)))
    args = {"reader": reader, "scope": scope, "attachments": Attachments((document,))}
    return lambda **selectors: read(**args, **selectors), document


def test_withheld_fact_by_id_is_incomplete(withheld_fact_read):
    get, _ = withheld_fact_read
    withheld = get(tool="get_facts", selector=FactIds(fact_ids=("vendor-shipment",)))
    assert withheld.items == ()
    assert withheld.reasons == ("source_unavailable",)
    mixed = get(tool="get_facts", selector=FactIds(fact_ids=("vendor-shipment", "carrier-only")))
    assert [fact.fact_id for fact in mixed.items] == ["carrier-only"]
    assert mixed.reasons == ("source_unavailable",)


def test_withheld_fact_by_document_is_incomplete(withheld_fact_read):
    get, document = withheld_fact_read
    result = get(tool="get_facts", selector=DocumentId(document_id=document.document_id))
    assert [fact.fact_id for fact in result.items] == ["carrier-only"]
    assert result.reasons == ("source_unavailable",)


def test_withheld_fact_in_expansion_is_incomplete(withheld_fact_read):
    get, _ = withheld_fact_read
    acme = get(tool="find_entities", name="Acme").items[0].entity_id
    result = get(tool="expand_entity", entity_id=EntityId(acme))
    assert [fact.fact_id for fact in result.items] == ["carrier-only"]
    assert result.reasons == ("source_unavailable",)


def test_missing_fact_id_keeps_unavailable_reason(withheld_fact_read):
    get, _ = withheld_fact_read
    result = get(tool="get_facts", selector=FactIds(fact_ids=("missing-fact",)))
    assert result.items == ()
    assert result.reasons == ("unavailable",)
