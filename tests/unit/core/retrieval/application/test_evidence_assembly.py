# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for bounded citation-ready evidence assembly (tasks 3.4 and 3.6)."""

from __future__ import annotations

import json

import pytest

from docpipe.core.operators.graph.domain.projection import ACL_PROTECTED, ACL_UNKNOWN, ACL_UNPROTECTED
from docpipe.core.operators.graph.domain.read_contract import (
    MAX_TOOL_RESULT_CHARS,
    CallDeadline,
    ChunkRef,
    EvidenceEntry,
    FactRole,
    GraphFact,
    GraphId,
    PathItem,
    PathStep,
    ReadScope,
    SourceGrant,
)
from docpipe.core.retrieval.application.evidence_assembly import (
    EvidenceAssemblyService,
    ProjectionSupport,
    evidence_entry_to_public_dict,
    graph_fact_to_public_dict,
    path_item_to_public_dict,
)
from docpipe.core.retrieval.application.source_recovery import SourceRecoveryService
from tests.unit.core.operators.graph.domain.boundary_fixtures import COLLISION_ATTRIBUTES_JSON
from tests.unit.core.retrieval.application.fakes import (
    CALLER,
    LOCAL_PRINCIPAL,
    FakeDocument,
    FakeSourceStore,
    expire_now,
    make_grant,
    make_scope,
)

GRAPH_ID = GraphId("graph-target")
EMPTY_ATTRIBUTES = (
    '{"literals":{},"time":null,"diagnostics":{"rejected_roles":[],"value_checks":[],"conflicting_proposals":[]}}'
)
PUBLIC_FACT_KEYS = frozenset(
    {
        "graph_id",
        "fact_id",
        "document_id",
        "statement",
        "predicate",
        "roles",
        "attributes_json",
        "anchor_kind",
        "anchor_id",
        "sources",
        "evidence",
    }
)
PUBLIC_EVIDENCE_KEYS = frozenset(
    {
        "document_id",
        "chunk_sequence_number",
        "quote",
        "quote_start",
        "quote_end",
        "source_refs",
        "pages",
        "source_text",
        "document_name",
        "document_location",
    }
)


def _service(*, store: FakeSourceStore, caller: str = CALLER) -> EvidenceAssemblyService:
    recovery = SourceRecoveryService(caller=caller, reader=store, reserved_principals=frozenset({LOCAL_PRINCIPAL}))
    return EvidenceAssemblyService(recovery=recovery)


def _entry(
    *,
    document_id: str = "doc-a",
    chunk_sequence_number: int = 0,
    quote: str = "Acme supplies Northwind.",
    source_text: str | None = None,
    quote_start: int | None = 0,
    quote_end: int | None = None,
    source_refs: tuple[str, ...] = (),
    pages: tuple[int, ...] | None = None,
    document_name: str | None = None,
    document_location: str | None = None,
) -> EvidenceEntry:
    text = quote if source_text is None else source_text
    end = len(quote) if quote_end is None and quote_start is not None else quote_end
    return EvidenceEntry(
        document_id=document_id,
        chunk_sequence_number=chunk_sequence_number,
        quote=quote,
        quote_start=quote_start,
        quote_end=end,
        source_refs=source_refs,
        pages=pages,
        source_text=text,
        document_name=document_name,
        document_location=document_location,
    )


def _fact(
    *,
    fact_id: str = "fact-1",
    graph_id: GraphId = GRAPH_ID,
    document_id: str = "doc-a",
    source_revision: str = "content:h1",
    statement: str = "Acme supplies Northwind.",
    predicate: str = "supplies",
    roles: tuple[FactRole, ...] = (
        FactRole(role="supplier", entity_id="entity-supplier"),
        FactRole(role="buyer", entity_id="entity-buyer"),
    ),
    attributes_json: str = EMPTY_ATTRIBUTES,
    anchor_kind: str = "entity",
    anchor_id: str = "entity-supplier",
    sources: tuple[str, ...] = ("open_llm",),
    evidence: tuple[EvidenceEntry, ...] | None = None,
) -> GraphFact:
    entries = (_entry(document_id=document_id),) if evidence is None else evidence
    return GraphFact(
        graph_id=graph_id,
        fact_id=fact_id,
        document_id=document_id,
        source_revision=source_revision,
        statement=statement,
        predicate=predicate,
        roles=roles,
        attributes_json=attributes_json,
        anchor_kind="document" if anchor_kind == "document" else "entity",
        anchor_id=anchor_id,
        sources=sources,  # type: ignore[arg-type]
        evidence=entries,
    )


def _attributes_with_checks(*, indices: list[object], literals: dict[str, object] | None = None) -> str:
    return json.dumps(
        {
            "literals": {} if literals is None else literals,
            "time": "2025-01-01",
            "diagnostics": {
                "rejected_roles": ["stale_role"],
                "value_checks": [{"kind": "number", "evidence_index": idx} for idx in indices],
                "conflicting_proposals": [],
            },
        }
    )


def _open_store_and_scope(
    *,
    docs: dict[str, FakeDocument],
    set_id: str = "set-open",
) -> tuple[FakeSourceStore, ReadScope]:
    store = FakeSourceStore()
    revisions: dict[str, str | None] = {}
    for doc_id, doc in docs.items():
        store.add(set_id=set_id, document_id=doc_id, document=doc)
        revisions[doc_id] = None if doc.doc_hash is None else f"content:{doc.doc_hash}"
    scope = make_scope(make_grant(set_id=set_id, acl_state=ACL_UNPROTECTED, documents=revisions))
    return store, scope


class TestPublicDictSerialization:
    def test_fact_and_evidence_dicts_match_exact_spec_keys(self) -> None:
        entry = _entry(
            source_refs=("cell:A1",),
            pages=(2, 5),
            document_name="master.pdf",
            document_location="folder/master.pdf",
        )
        fact = _fact(evidence=(entry,))

        fact_dict = graph_fact_to_public_dict(fact=fact)
        assert frozenset(fact_dict.keys()) == PUBLIC_FACT_KEYS
        assert fact_dict["roles"] == [
            {"role": "supplier", "entity_id": "entity-supplier"},
            {"role": "buyer", "entity_id": "entity-buyer"},
        ]
        assert fact_dict["sources"] == ["open_llm"]

        evidence_dict = fact_dict["evidence"][0]
        assert evidence_dict == evidence_entry_to_public_dict(entry=entry)
        assert frozenset(evidence_dict.keys()) == PUBLIC_EVIDENCE_KEYS
        assert evidence_dict["source_refs"] == ["cell:A1"]
        assert evidence_dict["pages"] == [2, 5]
        assert evidence_dict["document_name"] == "master.pdf"
        assert evidence_dict["document_location"] == "folder/master.pdf"

    def test_nullable_fields_serialize_as_none(self) -> None:
        entry = _entry(quote_start=None, quote_end=None, pages=None, document_name=None, document_location=None)
        rendered = evidence_entry_to_public_dict(entry=entry)
        assert rendered["quote_start"] is None
        assert rendered["quote_end"] is None
        assert rendered["pages"] is None
        assert rendered["document_name"] is None
        assert rendered["document_location"] is None

    def test_path_dict_uses_nested_public_fact_shape(self) -> None:
        fact = _fact()
        path = PathItem(
            entity_ids=("entity-supplier", "entity-buyer"),
            steps=(
                PathStep(
                    from_entity_id="entity-supplier",
                    from_role="supplier",
                    fact=fact,
                    to_role="buyer",
                    to_entity_id="entity-buyer",
                ),
            ),
        )
        rendered = path_item_to_public_dict(path=path)
        assert set(rendered.keys()) == {"entity_ids", "steps"}
        assert rendered["entity_ids"] == ["entity-supplier", "entity-buyer"]
        assert set(rendered["steps"][0].keys()) == {"from_entity_id", "from_role", "fact", "to_role", "to_entity_id"}
        assert rendered["steps"][0]["fact"] == graph_fact_to_public_dict(fact=fact)


class TestFactAssemblyAndProvenance:
    def test_deduplicates_by_graph_and_fact_id_preserving_order(self) -> None:
        store, scope = _open_store_and_scope(
            docs={"doc-a": FakeDocument(doc_hash="h1", chunks=("Acme supplies Northwind.",))}
        )
        service = _service(store=store)
        first = _fact(fact_id="f1", graph_id=GraphId("g1"), statement="first")
        duplicate = _fact(fact_id="f1", graph_id=GraphId("g1"), statement="duplicate")
        other_graph = _fact(fact_id="f1", graph_id=GraphId("g2"), statement="other-graph")
        second = _fact(fact_id="f2", graph_id=GraphId("g1"), statement="second")

        result = service.assemble_facts(
            facts=[first, duplicate, other_graph, second],
            scope=scope,
            deadline=CallDeadline.start(),
        )

        assert not result.incomplete
        assert result.reasons == ()
        assert [(item.fact.graph_id, item.fact.fact_id) for item in result.facts] == [
            ("g1", "f1"),
            ("g2", "f1"),
            ("g1", "f2"),
        ]
        assert result.facts[0].fact.statement == "first"

    def test_preserves_nary_roles_original_evidence_order_and_hydrates_provenance(self) -> None:
        doc = FakeDocument(
            doc_hash="h1",
            chunks=("chunk 0", "chunk 1", "Guarantor backs Acme.", "chunk 3", "chunk 4", "Acme supplies Northwind."),
            pages=(None, None, (7, 8), None, None, None),
            document_name="agreement.pdf",
            document_location="vault/agreement.pdf",
        )
        store, scope = _open_store_and_scope(docs={"doc-a": doc})
        service = _service(store=store)
        roles = (
            FactRole(role="guarantor", entity_id="entity-g"),
            FactRole(role="supplier", entity_id="entity-s"),
            FactRole(role="buyer", entity_id="entity-b"),
        )
        # Deliberately unsorted chunk order (5 before 2) and stale incoming provenance.
        fact = _fact(
            roles=roles,
            evidence=(
                _entry(
                    chunk_sequence_number=5,
                    quote="Acme supplies Northwind.",
                    pages=(99,),
                    document_name="stale-name",
                    document_location="stale-loc",
                ),
                _entry(chunk_sequence_number=2, quote="Guarantor backs Acme.", pages=None),
            ),
        )

        result = service.assemble_facts(facts=[fact], scope=scope, deadline=CallDeadline.start())

        assert not result.incomplete
        assembled = result.facts[0]
        assert assembled.fact.roles == roles
        assert [item.chunk_sequence_number for item in assembled.fact.evidence] == [5, 2]
        assert [ev.original_index for ev in assembled.evidence] == [0, 1]
        assert assembled.fact.evidence[0].pages is None
        assert assembled.fact.evidence[0].document_name == "agreement.pdf"
        assert assembled.fact.evidence[0].document_location == "vault/agreement.pdf"
        assert assembled.fact.evidence[1].pages == (7, 8)

    def test_tries_active_grants_skips_unknown_and_never_reads_denied_text(self) -> None:
        store = FakeSourceStore()
        chunk = "Acme supplies Northwind."
        store.add(
            set_id="set-denied",
            document_id="doc-a",
            document=FakeDocument(doc_hash="h1", users=("other-user",), chunks=(chunk,)),
        )
        store.add(
            set_id="set-unknown",
            document_id="doc-a",
            document=FakeDocument(doc_hash="h1", chunks=(chunk,)),
        )
        store.add(
            set_id="set-open",
            document_id="doc-a",
            document=FakeDocument(doc_hash="h1", chunks=(chunk,), document_name="open.pdf"),
        )
        store.add(
            set_id="set-prot-ok",
            document_id="doc-a",
            document=FakeDocument(doc_hash="h1", users=(CALLER,), chunks=(chunk,)),
        )
        scope = make_scope(
            make_grant(set_id="set-denied", acl_state=ACL_PROTECTED, documents={"doc-a": "content:h1"}),
            make_grant(set_id="set-unknown", acl_state=ACL_UNKNOWN, documents={"doc-a": "content:h1"}),
            make_grant(set_id="set-open", acl_state=ACL_UNPROTECTED, documents={"doc-a": "content:h1"}),
            make_grant(set_id="set-prot-ok", acl_state=ACL_PROTECTED, documents={"doc-a": "content:h1"}),
        )
        service = _service(store=store)

        result = service.assemble_facts(facts=[_fact()], scope=scope, deadline=CallDeadline.start())

        assert not result.incomplete
        assert "set-denied" not in store.chunk_read_sets()
        assert "set-unknown" not in store.chunk_read_sets()
        assert result.facts[0].evidence[0].grants == (
            SourceGrant(set_id="set-open", document_id="doc-a", source_revision="content:h1"),
            SourceGrant(set_id="set-prot-ok", document_id="doc-a", source_revision="content:h1"),
        )
        assert result.facts[0].fact.evidence[0].document_name == "open.pdf"

    def test_pages_and_name_never_come_from_another_revision_with_the_same_text(self) -> None:
        store = FakeSourceStore()
        chunk = "Acme supplies Northwind."
        for set_id, doc_hash, page in (("set-old", "h1", 1), ("set-new", "h2", 7)):
            document = FakeDocument(
                doc_hash=doc_hash, chunks=(chunk,), pages=((page,),), document_name=f"{doc_hash}.pdf"
            )
            store.add(set_id=set_id, document_id="doc-a", document=document)
        scope = make_scope(
            make_grant(set_id="set-old", acl_state=ACL_UNPROTECTED, documents={"doc-a": "content:h1"}),
            make_grant(set_id="set-new", acl_state=ACL_UNPROTECTED, documents={"doc-a": "content:h2"}),
        )

        result = _service(store=store).assemble_facts(
            facts=[_fact(source_revision="content:h2")], scope=scope, deadline=CallDeadline.start()
        )

        (entry,) = result.facts[0].fact.evidence
        assert (entry.pages, entry.document_name) == ((7,), "h2.pdf")
        assert store.chunk_read_sets() == {"set-new"}

    def test_unproved_or_invalid_revision_omits_fact_with_source_unavailable(self) -> None:
        store = FakeSourceStore()
        store.add(
            set_id="set-open",
            document_id="doc-a",
            document=FakeDocument(doc_hash="h2", chunks=("Acme supplies Northwind.",)),
        )
        scope = make_scope(make_grant(set_id="set-open", acl_state=ACL_UNPROTECTED, documents={"doc-a": "content: "}))
        service = _service(store=store)

        result = service.assemble_facts(
            facts=[_fact(source_revision="content: ")], scope=scope, deadline=CallDeadline.start()
        )

        assert result.facts == ()
        assert result.omitted_fact_keys == ((GRAPH_ID, "fact-1"),)
        assert result.incomplete is True
        assert result.reasons == ("source_unavailable",)
        assert store.chunk_reads == []


class TestAttributeEnvelopePreservation:
    def test_collision_attributes_envelope_passes_through_verbatim(self) -> None:
        store, scope = _open_store_and_scope(
            docs={"doc-a": FakeDocument(doc_hash="h1", chunks=("Acme supplies Northwind.",))}
        )
        service = _service(store=store)
        fact = _fact(attributes_json=COLLISION_ATTRIBUTES_JSON)

        result = service.assemble_facts(facts=[fact], scope=scope, deadline=CallDeadline.start())

        assert not result.incomplete
        assert result.facts[0].fact.attributes_json == COLLISION_ATTRIBUTES_JSON
        parsed = json.loads(graph_fact_to_public_dict(fact=result.facts[0].fact)["attributes_json"])
        assert parsed["literals"] == {
            "time": ["2024"],
            "rejected_roles": ["x"],
            "value_checks": ["v"],
            "conflicting_proposals": ["c"],
            "diagnostics": ["d"],
        }
        assert parsed["time"] == "2024-01-01"
        assert parsed["diagnostics"] == {"rejected_roles": [], "value_checks": [], "conflicting_proposals": []}

    def test_literal_value_checks_and_conflict_checks_are_not_scanned(self) -> None:
        store, scope = _open_store_and_scope(
            docs={"doc-a": FakeDocument(doc_hash="h1", chunks=("Acme supplies Northwind.",))}
        )
        service = _service(store=store)
        envelope = json.dumps(
            {
                "literals": {"value_checks": [{"evidence_index": 999}], "notes": ["b", "a"]},
                "time": None,
                "diagnostics": {
                    "rejected_roles": [],
                    "value_checks": [],
                    "conflicting_proposals": [{"value_checks": [{"evidence_index": 99}]}],
                },
            }
        )
        result = service.assemble_facts(
            facts=[_fact(attributes_json=envelope)],
            scope=scope,
            deadline=CallDeadline.start(),
        )
        assert not result.incomplete
        assert result.facts[0].fact.attributes_json == envelope

    @pytest.mark.parametrize(
        "bad_attributes",
        [
            "not-json",
            '{"literals":{},"time":null}',
            '{"literals":{},"time":null,"diagnostics":{},"extra":1}',
            '{"literals":[],"time":null,"diagnostics":{"rejected_roles":[],"value_checks":[],"conflicting_proposals":[]}}',
            '{"literals":{},"time":123,"diagnostics":{"rejected_roles":[],"value_checks":[],"conflicting_proposals":[]}}',
            '{"literals":{},"time":null,"diagnostics":{"rejected_roles":"bad","value_checks":[],"conflicting_proposals":[]}}',
            '{"literals":{},"time":null,"diagnostics":{"rejected_roles":[],"value_checks":["bad"],"conflicting_proposals":[]}}',
            _attributes_with_checks(indices=[True]),
            _attributes_with_checks(indices=[None]),
            _attributes_with_checks(indices=["0"]),
            _attributes_with_checks(indices=[-1]),
            _attributes_with_checks(indices=[1]),
        ],
    )
    def test_invalid_envelope_or_evidence_index_omits_fact(self, bad_attributes: str) -> None:
        store, scope = _open_store_and_scope(
            docs={"doc-a": FakeDocument(doc_hash="h1", chunks=("Acme supplies Northwind.",))}
        )
        service = _service(store=store)

        result = service.assemble_facts(
            facts=[_fact(attributes_json=bad_attributes)],
            scope=scope,
            deadline=CallDeadline.start(),
        )

        assert result.facts == ()
        assert result.omitted_fact_keys == ((GRAPH_ID, "fact-1"),)
        assert result.incomplete is True
        assert result.reasons == ("source_unavailable",)


class TestEvidenceIndexStability:
    def test_dropping_entry_0_with_check_on_entry_1_omits_fact_and_keeps_other_fact(self) -> None:
        doc = FakeDocument(doc_hash="h1", chunks=("stale chunk", "Second quote stands."))
        store, scope = _open_store_and_scope(docs={"doc-a": doc})
        service = _service(store=store)
        affected = _fact(
            fact_id="fact-affected",
            attributes_json=_attributes_with_checks(indices=[1]),
            evidence=(
                _entry(chunk_sequence_number=0, quote="missing quote", source_text="stale chunk"),
                _entry(chunk_sequence_number=1, quote="Second quote stands."),
            ),
        )
        unaffected = _fact(
            fact_id="fact-ok",
            attributes_json=_attributes_with_checks(indices=[0]),
            evidence=(_entry(chunk_sequence_number=1, quote="Second quote stands."),),
        )

        result = service.assemble_facts(
            facts=[affected, unaffected],
            scope=scope,
            deadline=CallDeadline.start(),
        )

        assert [item.fact.fact_id for item in result.facts] == ["fact-ok"]
        assert result.facts[0].evidence[0].original_index == 0
        assert result.omitted_fact_keys == ((GRAPH_ID, "fact-affected"),)
        assert result.incomplete is True
        assert result.reasons == ("source_unavailable",)

    def test_dropping_entry_0_without_value_checks_still_omits_fact_to_prevent_shift(self) -> None:
        doc = FakeDocument(doc_hash="h1", chunks=("stale chunk", "Second quote stands."))
        store, scope = _open_store_and_scope(docs={"doc-a": doc})
        service = _service(store=store)
        fact = _fact(
            evidence=(
                _entry(chunk_sequence_number=0, quote="missing quote", source_text="stale chunk"),
                _entry(chunk_sequence_number=1, quote="Second quote stands."),
            )
        )

        result = service.assemble_facts(facts=[fact], scope=scope, deadline=CallDeadline.start())

        assert result.facts == ()
        assert result.omitted_fact_keys == ((GRAPH_ID, "fact-1"),)
        assert result.reasons == ("source_unavailable",)

    def test_dropping_referenced_trailing_entry_omits_fact(self) -> None:
        doc = FakeDocument(doc_hash="h1", chunks=("First quote stands.", "stale chunk"))
        store, scope = _open_store_and_scope(docs={"doc-a": doc})
        service = _service(store=store)
        fact = _fact(
            attributes_json=_attributes_with_checks(indices=[1]),
            evidence=(
                _entry(chunk_sequence_number=0, quote="First quote stands."),
                _entry(chunk_sequence_number=1, quote="missing quote", source_text="stale chunk"),
            ),
        )

        result = service.assemble_facts(facts=[fact], scope=scope, deadline=CallDeadline.start())

        assert result.facts == ()
        assert result.omitted_fact_keys == ((GRAPH_ID, "fact-1"),)
        assert result.reasons == ("source_unavailable",)

    def test_dropping_unreferenced_trailing_entry_keeps_earlier_index_with_partial_coverage(self) -> None:
        doc = FakeDocument(doc_hash="h1", chunks=("First quote stands.", "stale chunk"))
        store, scope = _open_store_and_scope(docs={"doc-a": doc})
        service = _service(store=store)
        fact = _fact(
            attributes_json=_attributes_with_checks(indices=[0]),
            evidence=(
                _entry(chunk_sequence_number=0, quote="First quote stands."),
                _entry(chunk_sequence_number=1, quote="missing quote", source_text="stale chunk"),
            ),
        )

        result = service.assemble_facts(facts=[fact], scope=scope, deadline=CallDeadline.start())

        assert [item.fact.fact_id for item in result.facts] == ["fact-1"]
        assert len(result.facts[0].fact.evidence) == 1
        assert result.facts[0].evidence[0].original_index == 0
        assert result.facts[0].fact.evidence[0].quote == "First quote stands."
        assert result.omitted_fact_keys == ()
        assert result.incomplete is True
        assert result.reasons == ("source_unavailable",)


class TestWholeItemTrimming:
    def test_trims_whole_facts_from_tail_without_reordering(self) -> None:
        store, scope = _open_store_and_scope(
            docs={"doc-a": FakeDocument(doc_hash="h1", chunks=("Acme supplies Northwind.",))}
        )
        service = _service(store=store)
        facts = [_fact(fact_id=f"fact-{index}") for index in range(3)]
        two_facts_json = json.dumps(
            [graph_fact_to_public_dict(fact=fact) for fact in facts[:2]],
            separators=(",", ":"),
            ensure_ascii=False,
        )

        exact_fit = service.assemble_facts(
            facts=facts,
            scope=scope,
            deadline=CallDeadline.start(),
            max_chars=len(two_facts_json),
        )
        assert [item.fact.fact_id for item in exact_fit.facts] == ["fact-0", "fact-1"]
        assert exact_fit.omitted_fact_keys == ((GRAPH_ID, "fact-2"),)
        assert exact_fit.incomplete is True
        assert exact_fit.reasons == ("output_limit",)

        one_char_short = service.assemble_facts(
            facts=facts,
            scope=scope,
            deadline=CallDeadline.start(),
            max_chars=len(two_facts_json) - 1,
        )
        assert [item.fact.fact_id for item in one_char_short.facts] == ["fact-0"]
        assert one_char_short.omitted_fact_keys == ((GRAPH_ID, "fact-1"), (GRAPH_ID, "fact-2"))
        assert one_char_short.reasons == ("output_limit",)

    def test_default_cap_uses_max_tool_result_chars(self) -> None:
        chunk = "Acme supplies Northwind."
        store, scope = _open_store_and_scope(docs={"doc-a": FakeDocument(doc_hash="h1", chunks=(chunk,))})
        service = _service(store=store)
        facts = [_fact(fact_id=f"fact-{index:02d}") for index in range(30)]
        full_len = len(
            json.dumps(
                [graph_fact_to_public_dict(fact=fact) for fact in facts],
                separators=(",", ":"),
                ensure_ascii=False,
            )
        )
        assert full_len > MAX_TOOL_RESULT_CHARS

        result = service.assemble_facts(facts=facts, scope=scope, deadline=CallDeadline.start())

        rendered_len = len(
            json.dumps(
                [graph_fact_to_public_dict(fact=item.fact) for item in result.facts],
                separators=(",", ":"),
                ensure_ascii=False,
            )
        )
        assert rendered_len <= MAX_TOOL_RESULT_CHARS
        assert len(result.facts) < len(facts)
        assert result.reasons == ("output_limit",)

    def test_cap_smaller_than_first_fact_returns_empty_incomplete(self) -> None:
        store, scope = _open_store_and_scope(
            docs={"doc-a": FakeDocument(doc_hash="h1", chunks=("Acme supplies Northwind.",))}
        )
        service = _service(store=store)

        result = service.assemble_facts(
            facts=[_fact()],
            scope=scope,
            deadline=CallDeadline.start(),
            max_chars=10,
        )

        assert result.facts == ()
        assert result.omitted_fact_keys == ((GRAPH_ID, "fact-1"),)
        assert result.incomplete is True
        assert result.reasons == ("output_limit",)

    @pytest.mark.parametrize("bad_limit", [-1, True, False])
    def test_invalid_max_chars_rejected(self, bad_limit: object) -> None:
        store, scope = _open_store_and_scope(docs={})
        service = _service(store=store)
        with pytest.raises(ValueError, match="max_chars"):
            service.assemble_facts(
                facts=[],
                scope=scope,
                deadline=CallDeadline.start(),
                max_chars=bad_limit,  # type: ignore[arg-type]
            )


class TestPathsAndSupportDependencies:
    def test_omits_path_losing_fact_and_deduplicates_shared_recovery(self) -> None:
        doc = FakeDocument(
            doc_hash="h1",
            chunks=("Good quote one.", "Good quote two.", "Bad chunk."),
            pages=((1,), (2,), None),
        )
        store, scope = _open_store_and_scope(docs={"doc-a": doc})
        service = _service(store=store)

        shared = _fact(
            fact_id="f-shared",
            roles=(FactRole(role="a", entity_id="e1"), FactRole(role="b", entity_id="e2")),
            anchor_id="e1",
            evidence=(_entry(chunk_sequence_number=0, quote="Good quote one."),),
        )
        good_second = _fact(
            fact_id="f-good",
            roles=(FactRole(role="b", entity_id="e2"), FactRole(role="c", entity_id="e3")),
            anchor_id="e2",
            evidence=(_entry(chunk_sequence_number=1, quote="Good quote two."),),
        )
        bad_second = _fact(
            fact_id="f-bad",
            roles=(FactRole(role="b", entity_id="e2"), FactRole(role="d", entity_id="e4")),
            anchor_id="e2",
            attributes_json=_attributes_with_checks(indices=[1]),
            evidence=(
                _entry(chunk_sequence_number=1, quote="Good quote two."),
                _entry(chunk_sequence_number=2, quote="missing", source_text="Bad chunk."),
            ),
        )
        good_path = PathItem(
            entity_ids=("e1", "e2", "e3"),
            steps=(
                PathStep(from_entity_id="e1", from_role="a", fact=shared, to_role="b", to_entity_id="e2"),
                PathStep(from_entity_id="e2", from_role="b", fact=good_second, to_role="c", to_entity_id="e3"),
            ),
        )
        bad_path = PathItem(
            entity_ids=("e1", "e2", "e4"),
            steps=(
                PathStep(from_entity_id="e1", from_role="a", fact=shared, to_role="b", to_entity_id="e2"),
                PathStep(from_entity_id="e2", from_role="b", fact=bad_second, to_role="d", to_entity_id="e4"),
            ),
        )

        result = service.assemble_paths(
            paths=[good_path, bad_path],
            scope=scope,
            deadline=CallDeadline.start(),
        )

        assert len(result.paths) == 1
        assert result.paths[0].entity_ids == ("e1", "e2", "e3")
        assert result.paths[0].steps[0].fact.evidence[0].pages == (1,)
        assert result.paths[0].steps[1].fact.evidence[0].pages == (2,)
        assert [item.fact.fact_id for item in result.facts] == ["f-shared", "f-good"]
        assert result.omitted_fact_keys == ((GRAPH_ID, "f-bad"),)
        assert result.incomplete is True
        assert result.reasons == ("source_unavailable",)
        # Shared fact chunk 0 was recovered only once across both paths.
        assert store.chunk_reads.count(("set-open", "doc-a", 0)) == 1

    def test_trims_whole_paths_and_drops_orphan_facts(self) -> None:
        doc = FakeDocument(doc_hash="h1", chunks=("Quote one.", "Quote two."))
        store, scope = _open_store_and_scope(docs={"doc-a": doc})
        service = _service(store=store)

        f1 = _fact(
            fact_id="f1",
            roles=(FactRole(role="a", entity_id="e1"), FactRole(role="b", entity_id="e2")),
            anchor_id="e1",
            evidence=(_entry(chunk_sequence_number=0, quote="Quote one."),),
        )
        f2 = _fact(
            fact_id="f2",
            roles=(FactRole(role="c", entity_id="e3"), FactRole(role="d", entity_id="e4")),
            anchor_id="e3",
            evidence=(_entry(chunk_sequence_number=1, quote="Quote two."),),
        )
        p1 = PathItem(
            entity_ids=("e1", "e2"),
            steps=(PathStep(from_entity_id="e1", from_role="a", fact=f1, to_role="b", to_entity_id="e2"),),
        )
        p2 = PathItem(
            entity_ids=("e3", "e4"),
            steps=(PathStep(from_entity_id="e3", from_role="c", fact=f2, to_role="d", to_entity_id="e4"),),
        )
        one_path_len = len(json.dumps([path_item_to_public_dict(path=p1)], separators=(",", ":"), ensure_ascii=False))

        result = service.assemble_paths(
            paths=[p1, p2],
            scope=scope,
            deadline=CallDeadline.start(),
            max_chars=one_path_len,
        )

        assert len(result.paths) == 1
        assert [item.fact.fact_id for item in result.facts] == ["f1"]
        assert result.omitted_fact_keys == ((GRAPH_ID, "f2"),)
        assert result.reasons == ("output_limit",)

    def test_transitive_projection_support_loss_omits_dependent_facts_and_paths(self) -> None:
        doc = FakeDocument(doc_hash="h1", chunks=("Quote one.", "Quote two.", "Quote three."))
        store, scope = _open_store_and_scope(docs={"doc-a": doc})
        service = _service(store=store)

        lost_chunk = ChunkRef(document_id="doc-a", chunk_sequence_number=9)
        f1 = _fact(
            fact_id="f1",
            roles=(FactRole(role="a", entity_id="e1"), FactRole(role="b", entity_id="e2")),
            anchor_id="e1",
            evidence=(_entry(chunk_sequence_number=0, quote="Quote one."),),
        )
        f2 = _fact(
            fact_id="f2",
            roles=(FactRole(role="b", entity_id="e2"), FactRole(role="c", entity_id="e3")),
            anchor_id="e2",
            evidence=(_entry(chunk_sequence_number=1, quote="Quote two."),),
        )
        # Document-anchored fact whose anchor_id happens to equal a lost entity ID stays intact.
        doc_anchored = _fact(
            fact_id="f-doc",
            roles=(),
            anchor_kind="document",
            anchor_id="e1",
            evidence=(_entry(chunk_sequence_number=2, quote="Quote three."),),
        )
        entity_support = {
            "e1": ProjectionSupport(support_chunks=(lost_chunk,)),
            # Cycle between e2 and f2 plus transitive dependency on f1.
            "e2": ProjectionSupport(support_fact_ids=("f1", "f2")),
        }

        facts_result = service.assemble_facts(
            facts=[f1, f2, doc_anchored],
            scope=scope,
            deadline=CallDeadline.start(),
            entity_support=entity_support,
            unavailable_support_chunks=frozenset({lost_chunk}),
        )

        assert [item.fact.fact_id for item in facts_result.facts] == ["f-doc"]
        assert facts_result.omitted_fact_keys == ((GRAPH_ID, "f1"), (GRAPH_ID, "f2"))
        assert facts_result.lost_entity_ids == ("e1", "e2")
        assert facts_result.incomplete is True
        assert facts_result.reasons == ("source_unavailable",)

        # Surviving facts expose their support dependencies for downstream revalidation.
        standalone = _fact(
            fact_id="f-ok",
            roles=(FactRole(role="x", entity_id="e-ok"),),
            anchor_id="e-ok",
            evidence=(_entry(chunk_sequence_number=2, quote="Quote three."),),
        )
        keep_chunk = ChunkRef(document_id="doc-a", chunk_sequence_number=2)
        kept_result = service.assemble_facts(
            facts=[standalone],
            scope=scope,
            deadline=CallDeadline.start(),
            entity_support={"e-ok": ProjectionSupport(support_chunks=(keep_chunk,), support_fact_ids=("f-sup",))},
        )
        assert not kept_result.incomplete
        assert kept_result.facts[0].support_chunks == (keep_chunk,)
        assert kept_result.facts[0].support_fact_ids == ("f-sup",)

        path = PathItem(
            entity_ids=("e1", "e2"),
            steps=(PathStep(from_entity_id="e1", from_role="a", fact=f1, to_role="b", to_entity_id="e2"),),
        )
        path_result = service.assemble_paths(
            paths=[path],
            scope=scope,
            deadline=CallDeadline.start(),
            entity_support=entity_support,
            unavailable_support_chunks=frozenset({lost_chunk}),
        )
        assert path_result.paths == ()
        assert path_result.facts == ()
        assert path_result.lost_entity_ids == ("e1", "e2")
        assert path_result.reasons == ("source_unavailable",)


class TestDeadlineHandling:
    def test_expired_deadline_stops_without_reading_storage(self) -> None:
        store, scope = _open_store_and_scope(
            docs={"doc-a": FakeDocument(doc_hash="h1", chunks=("Acme supplies Northwind.",))}
        )
        service = _service(store=store)
        deadline = CallDeadline.start(remaining_seconds=0.0)

        result = service.assemble_facts(facts=[_fact()], scope=scope, deadline=deadline)

        assert result.facts == ()
        assert result.incomplete is True
        assert result.reasons == ("deadline",)
        assert store.reads == []

    def test_deadline_expiring_between_grants_keeps_proved_entry_and_reports_deadline(self) -> None:
        store = FakeSourceStore()
        chunk = "Acme supplies Northwind."
        store.add(set_id="set-1", document_id="doc-a", document=FakeDocument(doc_hash="h1", chunks=(chunk,)))
        store.add(set_id="set-2", document_id="doc-a", document=FakeDocument(doc_hash="h1", chunks=(chunk,)))
        scope = make_scope(
            make_grant(set_id="set-1", acl_state=ACL_UNPROTECTED, documents={"doc-a": "content:h1"}),
            make_grant(set_id="set-2", acl_state=ACL_UNPROTECTED, documents={"doc-a": "content:h1"}),
        )
        deadline = CallDeadline.start()
        recovery = SourceRecoveryService(caller=CALLER, reader=store, reserved_principals=frozenset({LOCAL_PRINCIPAL}))
        original_recover = recovery.recover_chunks

        def recover_then_expire(**kwargs: object) -> object:
            outcome = original_recover(**kwargs)  # type: ignore[arg-type]
            expire_now(deadline=deadline)
            return outcome

        recovery.recover_chunks = recover_then_expire  # type: ignore[method-assign]
        service = EvidenceAssemblyService(recovery=recovery)

        result = service.assemble_facts(facts=[_fact()], scope=scope, deadline=deadline)

        assert [item.fact.fact_id for item in result.facts] == ["fact-1"]
        assert result.facts[0].evidence[0].grants == (
            SourceGrant(set_id="set-1", document_id="doc-a", source_revision="content:h1"),
        )
        assert result.incomplete is True
        assert result.reasons == ("deadline",)
        assert len(store.reads) == 1

    def test_deadline_expiring_inside_recovery_omits_entry_with_deadline_reason(self) -> None:
        store, scope = _open_store_and_scope(
            docs={"doc-a": FakeDocument(doc_hash="h1", chunks=("Acme supplies Northwind.",))}
        )
        deadline = CallDeadline.start()
        store.on_read = lambda: expire_now(deadline=deadline)
        service = _service(store=store)

        result = service.assemble_facts(facts=[_fact()], scope=scope, deadline=deadline)

        assert result.facts == ()
        assert result.incomplete is True
        assert result.reasons == ("deadline",)
        assert len(store.reads) == 1

    def test_assemble_paths_with_expired_deadline_reports_deadline_reason_only(self) -> None:
        store, scope = _open_store_and_scope(
            docs={"doc-a": FakeDocument(doc_hash="h1", chunks=("Acme supplies Northwind.",))}
        )
        service = _service(store=store)
        deadline = CallDeadline.start(remaining_seconds=0.0)
        path = PathItem(
            entity_ids=("entity-supplier", "entity-buyer"),
            steps=(
                PathStep(
                    from_entity_id="entity-supplier",
                    from_role="supplier",
                    fact=_fact(),
                    to_role="buyer",
                    to_entity_id="entity-buyer",
                ),
            ),
        )

        result = service.assemble_paths(paths=[path], scope=scope, deadline=deadline)

        assert result.paths == ()
        assert result.facts == ()
        assert result.omitted_fact_keys == (("graph-target", "fact-1"),)
        assert result.incomplete is True
        assert result.reasons == ("deadline",)
        assert store.reads == []


class TestBatchedSourceReads:
    def test_the_chunks_of_all_facts_of_a_set_are_read_together(self) -> None:
        store, scope = _open_store_and_scope(
            docs={f"doc-{i}": FakeDocument(doc_hash="h1", chunks=("Acme supplies Northwind.",)) for i in range(3)}
        )
        batches: list[int] = []

        class _CountingStore(FakeSourceStore):
            def read_authorized_chunks(self, **kwargs):
                batches.append(len(kwargs["chunks"]))
                return super().read_authorized_chunks(**kwargs)

        counting = _CountingStore()
        counting.sets = store.sets
        facts = [
            _fact(fact_id=f"fact-{i}", document_id=f"doc-{i}", evidence=(_entry(document_id=f"doc-{i}"),))
            for i in range(3)
        ]

        result = _service(store=counting).assemble_facts(facts=facts, scope=scope, deadline=CallDeadline.start())

        assert len(result.facts) == 3
        assert batches == [3]

    @pytest.mark.parametrize("order", [("other", "same"), ("same", "other")])
    def test_only_the_fact_with_the_attachment_text_is_kept(self, order: tuple[str, str]) -> None:
        store, scope = _open_store_and_scope(
            docs={"doc-a": FakeDocument(doc_hash="h1", chunks=("Acme supplies Northwind.",))}
        )
        other_text = _entry(source_text="Acme supplies Northwind. And Contoso.")
        facts = {"other": _fact(fact_id="other", evidence=(other_text,)), "same": _fact(fact_id="same")}

        result = _service(store=store).assemble_facts(
            facts=[facts[name] for name in order], scope=scope, deadline=CallDeadline.start()
        )

        assert [item.fact.fact_id for item in result.facts] == ["same"]
        assert result.reasons == ("source_unavailable",)
