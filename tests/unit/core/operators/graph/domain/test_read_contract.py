# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the shared graph read contract, port signatures, and decision-9 fixtures."""

from __future__ import annotations

import ast
import inspect
import json
import time
from dataclasses import fields, is_dataclass
from itertools import permutations
from pathlib import Path

import pytest

from docpipe.core.operators.graph.domain import read_contract as rc
from docpipe.core.operators.graph.domain.identity import canonical_entity_id
from docpipe.core.operators.graph.domain.ports import graph_read
from docpipe.core.operators.graph.domain.projection import ACL_PROTECTED, ACL_UNKNOWN, ACL_UNPROTECTED, SetGrant
from tests.unit.core.operators.graph.domain import boundary_fixtures
from tests.unit.core.operators.graph.domain.boundary_fixtures import (
    COLLISION_ATTRIBUTES_JSON,
    DEFAULT_NAME_KEY,
    DEFAULT_NAMESPACE,
    MEMBER_A,
    MEMBER_B,
    MEMBER_C,
    abc_clique_pairs,
    abc_non_clique_pairs,
    first_chunk_51_facts_fixture,
    make_evidence,
    make_fact,
)

FORBIDDEN_IMPORT_PREFIXES = (
    "pydantic",
    "neo4j",
    "duckdb",
    "fastapi",
    "starlette",
    "docpipe.core.operators.graph.adapters",
)


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


class _FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


class TestHexagonalPurity:
    @pytest.mark.parametrize("module_file", [Path(rc.__file__), Path(graph_read.__file__)])
    def test_domain_modules_have_no_framework_or_adapter_imports(self, module_file: Path) -> None:
        imports = _imported_modules(module_file)
        bad = [name for name in imports if name.startswith(FORBIDDEN_IMPORT_PREFIXES)]
        assert bad == []


class TestConstantsAndEnums:
    def test_reason_codes_match_spec(self) -> None:
        assert rc.REASON_CODES == (
            "result_limit",
            "fanout_limit",
            "candidate_limit",
            "output_limit",
            "deadline",
            "unavailable",
            "source_unavailable",
        )

    def test_tool_names_and_caps_match_spec(self) -> None:
        assert rc.GRAPH_TOOL_NAMES == (
            "find_entities",
            "expand_entity",
            "find_path",
            "get_facts",
            "get_chunk_context",
        )
        assert rc.MAX_FIND_ENTITIES_LIMIT == 50
        assert rc.DEFAULT_FIND_ENTITIES_LIMIT == 20
        assert rc.MAX_EXPAND_ENTITY_LIMIT == 50
        assert rc.DEFAULT_EXPAND_ENTITY_LIMIT == 20
        assert rc.MAX_GET_FACTS_LIMIT == 50
        assert rc.MAX_FIND_PATH_LIMIT == 20
        assert rc.DEFAULT_FIND_PATH_LIMIT == 5
        assert rc.MAX_PATH_FACTS == 2
        assert rc.MAX_FACT_IDS_INPUT == 50
        assert rc.MAX_CHUNK_REFS_INPUT == 10
        assert rc.MAX_CHUNK_NEIGHBORS == 2
        assert rc.MAX_CHUNK_ITEMS == 50
        assert rc.MAX_CHUNK_CONTEXT_FACTS == 50
        assert rc.MAX_CHUNK_CONTEXT_ENTITIES == 50
        assert rc.MAX_EXPANSION_FANOUT == 100
        assert rc.RECORD_BUDGET_LIMIT == 50_000
        assert rc.MAX_CALL_DEADLINE_SECONDS == 5.0
        assert "FactId" not in rc.__all__
        assert not hasattr(rc, "FactId")


class TestGrantAndScope:
    def test_set_grant_is_reused_unchanged(self) -> None:
        assert rc.SetGrant is SetGrant
        assert [item.name for item in fields(SetGrant)] == ["set_id", "acl_state", "documents"]

    def test_read_scope_returns_membership_candidates_and_excludes_unknown(self) -> None:
        open_grant = SetGrant(set_id="set-open", acl_state=ACL_UNPROTECTED, documents={"doc-shared": "content:h1"})
        protected_grant = SetGrant(set_id="set-prot", acl_state=ACL_PROTECTED, documents={"doc-shared": "content:h2"})
        unknown_grant = SetGrant(set_id="set-unk", acl_state=ACL_UNKNOWN, documents={"doc-shared": "content:h3"})
        bare_grant = SetGrant(set_id="set-bare", acl_state=ACL_UNPROTECTED, documents={"doc-shared": "content:"})
        raw_grant = SetGrant(set_id="set-raw", acl_state=ACL_UNPROTECTED, documents={"doc-shared": "raw-hash"})
        scope = rc.ReadScope(
            library_id="lib-1",
            caller="alice",
            namespace=DEFAULT_NAMESPACE,
            grants=(open_grant, protected_grant, unknown_grant, bare_grant, raw_grant),
        )

        assert scope.active_grants == (open_grant, protected_grant, bare_grant, raw_grant)
        assert scope.grants_by_document() == {"doc-shared": (open_grant, protected_grant, bare_grant, raw_grant)}
        candidates = scope.membership_candidates(document_id="doc-shared")
        assert candidates == (
            rc.MembershipCandidate(
                set_id="set-open",
                acl_state=ACL_UNPROTECTED,
                document_id="doc-shared",
                source_revision="content:h1",
            ),
            rc.MembershipCandidate(
                set_id="set-prot",
                acl_state=ACL_PROTECTED,
                document_id="doc-shared",
                source_revision="content:h2",
            ),
        )
        assert not any(isinstance(candidate, rc.SourceGrant) for candidate in candidates)

    def test_read_scope_accepts_namespace_longer_than_id_cap_and_rejects_colon_or_blank(self) -> None:
        long_ns = "n" * 300
        scope = rc.ReadScope(library_id="lib-1", caller="alice", namespace=long_ns, grants=())
        assert scope.namespace == long_ns

        for bad_ns in ("", "   ", "ns:sub"):
            with pytest.raises(ValueError, match="namespace"):
                rc.ReadScope(library_id="lib-1", caller="alice", namespace=bad_ns, grants=())

    def test_trusted_long_identifiers_pass_through_and_model_selectors_stay_capped(self) -> None:
        long_principal = "p" * 300
        long_doc_id = "d" * 300
        long_set_id = "s" * 300
        long_library_id = "l" * 300
        revision = "content:rev-1"
        grant = SetGrant(set_id=long_set_id, acl_state=ACL_PROTECTED, documents={long_doc_id: revision})
        scope = rc.ReadScope(
            library_id=long_library_id,
            caller=long_principal,
            namespace=DEFAULT_NAMESPACE,
            grants=(grant,),
        )

        assert scope.library_id == long_library_id
        assert scope.caller == long_principal
        candidates = scope.membership_candidates(document_id=long_doc_id)
        assert candidates == (
            rc.MembershipCandidate(
                set_id=long_set_id,
                acl_state=ACL_PROTECTED,
                document_id=long_doc_id,
                source_revision=revision,
            ),
        )
        proved = rc.SourceGrant(
            set_id=long_set_id,
            document_id=long_doc_id,
            source_revision=revision,
        )
        assert proved.set_id == long_set_id
        assert proved.document_id == long_doc_id

        chunk = rc.ChunkItem(
            document_id=long_doc_id,
            chunk_sequence_number=0,
            seed=True,
            facts=(make_fact(fact_id="fact-1", document_id=long_doc_id),),
            entity_ids=(),
        )
        assert chunk.document_id == long_doc_id

        for empty_value in ("", "   "):
            with pytest.raises(ValueError):
                rc.ReadScope(library_id=empty_value, caller="alice", namespace=DEFAULT_NAMESPACE, grants=())
            with pytest.raises(ValueError):
                rc.ReadScope(library_id="lib-1", caller=empty_value, namespace=DEFAULT_NAMESPACE, grants=())
            with pytest.raises(ValueError):
                rc.MembershipCandidate(
                    set_id="set-a", acl_state=ACL_PROTECTED, document_id=empty_value, source_revision=revision
                )
            with pytest.raises(ValueError):
                rc.SourceGrant(set_id="set-a", document_id=empty_value, source_revision=revision)
            with pytest.raises(ValueError):
                rc.ChunkItem(
                    document_id=empty_value,
                    chunk_sequence_number=0,
                    seed=True,
                    facts=(make_fact(fact_id="fact-1"),),
                    entity_ids=(),
                )

        with pytest.raises(ValueError, match="256"):
            rc.DocumentId(document_id=long_doc_id)
        with pytest.raises(ValueError, match="256"):
            rc.ChunkRef(document_id=long_doc_id, chunk_sequence_number=0)
        with pytest.raises(ValueError, match="256"):
            rc.FactIds(fact_ids=("f" * 300,))

    @pytest.mark.parametrize("bad_revision", ["raw-hash", "content:", "content:   "])
    def test_bare_content_revision_and_non_prefix_are_rejected(self, bad_revision: str) -> None:
        with pytest.raises(ValueError, match="content:"):
            rc.SourceGrant(set_id="set-a", document_id="doc-a", source_revision=bad_revision)
        with pytest.raises(ValueError, match="content:"):
            rc.MembershipCandidate(
                set_id="set-a",
                acl_state=ACL_UNPROTECTED,
                document_id="doc-a",
                source_revision=bad_revision,
            )

    def test_membership_candidate_rejects_unknown_acl_state(self) -> None:
        with pytest.raises(ValueError, match="acl_state"):
            rc.MembershipCandidate(
                set_id="set-a",
                acl_state=ACL_UNKNOWN,
                document_id="doc-a",
                source_revision="content:h1",
            )


class TestDeadlineAndBudget:
    def test_deadline_caps_at_min_of_five_seconds_and_remaining_time(self) -> None:
        clock = _FakeClock(start=50.0)
        wide = rc.CallDeadline.start(remaining_seconds=30.0, clock=clock)
        inf_remaining = rc.CallDeadline.start(remaining_seconds=float("inf"), clock=clock)
        tight = rc.CallDeadline.start(remaining_seconds=2.5, clock=clock)
        expired = rc.CallDeadline.start(remaining_seconds=-1.0, clock=clock)

        assert wide.remaining(clock=clock) == 5.0
        assert inf_remaining.remaining(clock=clock) == 5.0
        assert tight.remaining(clock=clock) == 2.5
        assert expired.expired(clock=clock) is True

        clock.now = 53.0
        assert wide.expired(clock=clock) is False
        assert tight.expired(clock=clock) is True

    @pytest.mark.parametrize("bad_max", [5.01, 10.0, -0.1, float("nan"), float("inf"), True])
    def test_deadline_rejects_max_seconds_above_ceiling_or_invalid(self, bad_max: float) -> None:
        with pytest.raises(ValueError, match="max_seconds"):
            rc.CallDeadline.start(max_seconds=bad_max, remaining_seconds=1.0)

    @pytest.mark.parametrize("bad_remaining", [float("nan"), True])
    def test_deadline_rejects_invalid_remaining_seconds(self, bad_remaining: float) -> None:
        with pytest.raises(ValueError, match="remaining_seconds"):
            rc.CallDeadline.start(remaining_seconds=bad_remaining)

    def test_deadline_direct_constructor_is_rejected(self) -> None:
        with pytest.raises(TypeError, match=r"CallDeadline\.start"):
            rc.CallDeadline(expires_at=time.monotonic() + 10.0)

    def test_record_budget_fields_are_read_only(self) -> None:
        budget = rc.RecordBudget(limit=1000)
        with pytest.raises(AttributeError):
            budget.limit = 1001  # type: ignore[misc]
        assert budget.limit == 1000

        assert budget.charge(rows=1000) is True
        with pytest.raises(AttributeError):
            budget.used = 0  # type: ignore[misc]
        with pytest.raises(AttributeError):
            budget.remaining = 1000  # type: ignore[misc]
        assert budget.used == 1000
        assert budget.remaining == 0
        assert budget.charge(rows=1) is False

    def test_record_budget_allows_exact_limit_and_rejects_overflow(self) -> None:
        budget = rc.RecordBudget(limit=1000)

        assert budget.charge(rows=1000) is True
        assert budget.used == 1000
        assert budget.remaining == 0
        assert budget.charge(rows=1) is False
        assert budget.used == 1000

        fresh = rc.RecordBudget(limit=1000)
        assert fresh.charge(rows=1001) is False
        assert fresh.used == 0

    def test_record_budget_rejects_values_above_ceiling_or_inconsistent_used(self) -> None:
        with pytest.raises(ValueError, match="limit"):
            rc.RecordBudget(limit=rc.RECORD_BUDGET_LIMIT + 1)
        with pytest.raises(ValueError, match="used"):
            rc.RecordBudget(used=rc.RECORD_BUDGET_LIMIT + 1)
        with pytest.raises(ValueError, match="used"):
            rc.RecordBudget(limit=5, used=6)

    def test_zero_budget_rejects_any_row_and_bool_is_rejected(self) -> None:
        zero = rc.RecordBudget(limit=0)
        assert zero.charge(rows=0) is True
        assert zero.charge(rows=1) is False

        with pytest.raises(ValueError, match="not a boolean"):
            zero.charge(rows=True)


class TestSelectorsAndItems:
    def test_fact_ids_selector_bounds_and_uniqueness(self) -> None:
        selector = rc.FactIds(fact_ids=("fact-1", "fact-2"))
        assert selector.fact_ids == ("fact-1", "fact-2")
        from_list = rc.FactIds(fact_ids=["fact-1", "fact-2"])  # type: ignore[arg-type]
        assert from_list.fact_ids == ("fact-1", "fact-2")

        with pytest.raises(ValueError):
            rc.FactIds(fact_ids=())
        with pytest.raises(ValueError):
            rc.FactIds(fact_ids=[])  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            rc.FactIds(fact_ids=tuple(f"f-{i}" for i in range(51)))
        with pytest.raises(ValueError, match="unique"):
            rc.FactIds(fact_ids=("fact-1", "fact-1"))
        with pytest.raises(ValueError):
            rc.FactIds(fact_ids=("",))
        with pytest.raises(ValueError):
            rc.FactIds(fact_ids=("   ",))
        with pytest.raises(ValueError):
            rc.FactIds(fact_ids=("x" * 257,))
        with pytest.raises(ValueError):
            rc.FactIds(fact_ids=(123,))  # type: ignore[arg-type]
        for bad_container in ("abc", {"fact-1"}, {"fact-1": 1}, 123, b"abc"):
            with pytest.raises(ValueError, match="list or tuple"):
                rc.FactIds(fact_ids=bad_container)  # type: ignore[arg-type]

    def test_document_id_selector_and_chunk_ref_validation(self) -> None:
        assert rc.DocumentId(document_id="doc-a").document_id == "doc-a"
        assert rc.ChunkRef(document_id="doc-a", chunk_sequence_number=0).chunk_sequence_number == 0

        with pytest.raises(ValueError):
            rc.DocumentId(document_id="   ")
        with pytest.raises(ValueError, match="not a boolean"):
            rc.ChunkRef(document_id="doc-a", chunk_sequence_number=True)
        with pytest.raises(ValueError):
            rc.ChunkRef(document_id="doc-a", chunk_sequence_number=-1)

    def test_fact_roles_evidence_and_attribute_collision_envelope(self) -> None:
        ev1 = make_evidence(document_id="doc-a", chunk_sequence_number=0, pages=None)
        ev2 = make_evidence(document_id="doc-a", chunk_sequence_number=1, quote="Northwind pays Acme.", pages=(3, 1, 2))
        fact = make_fact(
            fact_id="fact-1",
            roles=(
                rc.FactRole(role="supplier", entity_id="entity-a"),
                rc.FactRole(role="buyer", entity_id="entity-b"),
            ),
            evidence=(ev1, ev2),
        )

        assert len(fact.roles) == 2
        assert [entry.pages for entry in fact.evidence] == [None, (3, 1, 2)]
        assert fact.attributes_json == COLLISION_ATTRIBUTES_JSON
        parsed = json.loads(fact.attributes_json)
        assert parsed["time"] == "2024-01-01"
        assert parsed["literals"]["time"] == ["2024"]
        assert parsed["literals"]["diagnostics"] == ["d"]

        with pytest.raises(ValueError, match="nonempty"):
            make_evidence(pages=())
        with pytest.raises(ValueError, match="duplicates"):
            make_evidence(pages=(3, 2, 3))
        with pytest.raises(ValueError, match="not booleans"):
            make_evidence(pages=(True,))  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="nonempty"):
            make_fact(fact_id="fact-empty", evidence=())

    def test_entity_item_keeps_only_stored_or_spec_fields(self) -> None:
        assert [item.name for item in fields(rc.EntityItem)] == [
            "entity_id",
            "name",
            "entity_type",
            "matched_aliases",
            "sources",
        ]
        assert [item.name for item in fields(rc.EntityAlias)] == [
            "short_name",
            "full_name",
            "document_id",
            "chunk_sequence_number",
            "quote",
            "quote_start",
            "quote_end",
            "source_refs",
        ]
        assert [item.name for item in fields(rc.EntitySourceRef)] == [
            "document_id",
            "chunk_sequence_number",
            "quote",
            "quote_start",
            "quote_end",
            "source_refs",
        ]

    def test_path_item_enforces_step_chain_distinct_facts_and_ordering(self) -> None:
        f1 = make_fact(fact_id="fact-b")
        f2 = make_fact(fact_id="fact-a")
        short = rc.PathItem(
            entity_ids=("e1", "e2"),
            steps=(rc.PathStep(from_entity_id="e1", from_role="r1", fact=f1, to_role="r2", to_entity_id="e2"),),
        )
        two_step = rc.PathItem(
            entity_ids=("e1", "e2", "e3"),
            steps=(
                rc.PathStep(from_entity_id="e1", from_role="r1", fact=f1, to_role="r2", to_entity_id="e2"),
                rc.PathStep(from_entity_id="e2", from_role="r3", fact=f2, to_role="r4", to_entity_id="e3"),
            ),
        )
        assert sorted([two_step, short], key=lambda item: rc.path_sort_key(path=item)) == [short, two_step]

        with pytest.raises(ValueError, match="distinct"):
            rc.PathItem(
                entity_ids=("e1", "e2", "e3"),
                steps=(
                    rc.PathStep(from_entity_id="e1", from_role="r1", fact=f1, to_role="r2", to_entity_id="e2"),
                    rc.PathStep(from_entity_id="e2", from_role="r3", fact=f1, to_role="r4", to_entity_id="e3"),
                ),
            )
        with pytest.raises(ValueError, match="matching entity_ids"):
            rc.PathItem(
                entity_ids=("e1", "e2", "e3"),
                steps=(
                    rc.PathStep(from_entity_id="e1", from_role="r1", fact=f1, to_role="r2", to_entity_id="e9"),
                    rc.PathStep(from_entity_id="e2", from_role="r3", fact=f2, to_role="r4", to_entity_id="e3"),
                ),
            )
        with pytest.raises(ValueError, match="distinct"):
            rc.PathItem(
                entity_ids=("e1", "e1"),
                steps=(rc.PathStep(from_entity_id="e1", from_role="r1", fact=f1, to_role="r2", to_entity_id="e1"),),
            )

    def test_envelope_and_reason_aggregation(self) -> None:
        empty_ok: rc.ReadEnvelope[rc.GraphFact] = rc.ReadEnvelope(items=(), incomplete=False)
        assert empty_ok.reasons == ()
        cap_empty: rc.ReadEnvelope[rc.GraphFact] = rc.ReadEnvelope(
            items=(), incomplete=True, reasons=("candidate_limit",)
        )
        assert cap_empty.incomplete is True
        assert rc.merge_reasons(("fanout_limit", "deadline"), ("deadline", "unavailable")) == (
            "fanout_limit",
            "deadline",
            "unavailable",
        )

        with pytest.raises(ValueError):
            rc.ReadEnvelope(items=(), incomplete=True, reasons=())
        with pytest.raises(ValueError):
            rc.ReadEnvelope(items=(), incomplete=False, reasons=("unavailable",))

    def test_multi_field_dataclasses_are_keyword_only(self) -> None:
        for name in rc.__all__:
            obj = getattr(rc, name)
            if not (isinstance(obj, type) and is_dataclass(obj) and obj is not SetGrant):
                continue
            if len(fields(obj)) < 2:
                continue
            params = inspect.signature(obj).parameters
            assert all(param.kind is inspect.Parameter.KEYWORD_ONLY for param in params.values()), name

        with pytest.raises(TypeError):
            rc.ReadScope("lib-1", "alice", DEFAULT_NAMESPACE, ())  # type: ignore[misc]
        with pytest.raises(TypeError):
            rc.ChunkRef("doc-a", 0)  # type: ignore[misc]
        with pytest.raises(TypeError):
            rc.ReadEnvelope((), False)  # type: ignore[misc]
        with pytest.raises(TypeError):
            rc.RecordBudget(10)  # type: ignore[misc]


class TestGraphReadPortSignatures:
    def test_all_port_methods_are_keyword_only(self) -> None:
        expected_methods = {
            "has_authorized_completed_document",
            "find_entities",
            "expand_entity",
            "find_path",
            "get_facts",
            "get_chunk_context",
            "close",
        }
        assert expected_methods.issubset(graph_read.GraphReadPort.__abstractmethods__)

        for name in expected_methods - {"close"}:
            params = inspect.signature(getattr(graph_read.GraphReadPort, name)).parameters
            non_self = [param for key, param in params.items() if key != "self"]
            assert all(param.kind is inspect.Parameter.KEYWORD_ONLY for param in non_self)

        verifier_sig = inspect.signature(graph_read.ChunkBindingVerifier.prove_chunk)
        assert all(
            param.kind is inspect.Parameter.KEYWORD_ONLY
            for key, param in verifier_sig.parameters.items()
            if key != "self"
        )
        assert "deadline" in verifier_sig.parameters
        assert verifier_sig.return_annotation == "tuple[SourceGrant, str] | None"


class TestDecision9BoundaryFixtures:
    def test_first_chunk_with_51_eligible_facts_rejects_overflow(self) -> None:
        ref, eligible = first_chunk_51_facts_fixture()
        assert len(eligible) == 51

        accepted = rc.ChunkItem(
            document_id=ref.document_id,
            chunk_sequence_number=ref.chunk_sequence_number,
            seed=True,
            facts=eligible[: rc.MAX_CHUNK_CONTEXT_FACTS],
            entity_ids=(),
        )
        assert len(accepted.facts) == 50
        assert accepted.facts[-1].fact_id == "fact-49"

        with pytest.raises(ValueError, match="at most 50"):
            rc.ChunkItem(
                document_id=ref.document_id,
                chunk_sequence_number=ref.chunk_sequence_number,
                seed=True,
                facts=eligible,
                entity_ids=(),
            )

    def test_boundary_fixtures_return_plain_data_without_verifier(self) -> None:
        assert not hasattr(boundary_fixtures, "FakeChunkBindingVerifier")
        support_case = boundary_fixtures.support_pair_with_failing_chunk_fixture()
        assert support_case.attachment_texts[("doc-b", 0)] == "chunk b0 attachment"
        assert support_case.pairs[0].right_text == "chunk b0 graph drift"
        assert support_case.pairs[1].right_text == support_case.attachment_texts[("doc-b", 1)]

        charged_case = boundary_fixtures.charged_row_failing_proof_fixture()
        key = (charged_case.document_id, charged_case.chunk_sequence_number)
        assert charged_case.attachment_texts[key] == "attachment text"
        assert charged_case.graph_text != charged_case.attachment_texts[key]

    def test_projected_entity_id_uses_single_pass_iterator_and_rejects_empty(self) -> None:
        expected = canonical_entity_id(namespace=DEFAULT_NAMESPACE, name_key=DEFAULT_NAME_KEY, first_member=MEMBER_A)
        actual = rc.projected_entity_id(
            namespace=DEFAULT_NAMESPACE,
            name_key=DEFAULT_NAME_KEY,
            members=(member for member in (MEMBER_C, MEMBER_A, MEMBER_B)),
        )
        assert actual == expected

        with pytest.raises(ValueError, match="nonempty"):
            rc.projected_entity_id(namespace=DEFAULT_NAMESPACE, name_key=DEFAULT_NAME_KEY, members=iter(()))

    @pytest.mark.parametrize("order", list(permutations((MEMBER_A, MEMBER_B, MEMBER_C))))
    def test_all_visible_abc_non_clique_and_hidden_bridge_preserve_ids(self, order) -> None:
        expected_a = canonical_entity_id(namespace=DEFAULT_NAMESPACE, name_key=DEFAULT_NAME_KEY, first_member=MEMBER_A)
        expected_b = canonical_entity_id(namespace=DEFAULT_NAMESPACE, name_key=DEFAULT_NAME_KEY, first_member=MEMBER_B)
        expected_c = canonical_entity_id(namespace=DEFAULT_NAMESPACE, name_key=DEFAULT_NAME_KEY, first_member=MEMBER_C)

        first = rc.group_visible_cliques(
            namespace=DEFAULT_NAMESPACE,
            name_key=DEFAULT_NAME_KEY,
            members=order,
            direct_pairs=abc_non_clique_pairs(),
        )
        replay = rc.group_visible_cliques(
            namespace=DEFAULT_NAMESPACE,
            name_key=DEFAULT_NAME_KEY,
            members=order,
            direct_pairs=abc_non_clique_pairs(),
        )
        assert (
            first
            == replay
            == [
                (expected_a, (MEMBER_A,)),
                (expected_b, (MEMBER_B,)),
                (expected_c, (MEMBER_C,)),
            ]
        )

        without_b = rc.group_visible_cliques(
            namespace=DEFAULT_NAMESPACE,
            name_key=DEFAULT_NAME_KEY,
            members=[member for member in order if member != MEMBER_B],
            direct_pairs=abc_non_clique_pairs(),
        )
        assert without_b == [
            (expected_a, (MEMBER_A,)),
            (expected_c, (MEMBER_C,)),
        ]

    @pytest.mark.parametrize("order", list(permutations((MEMBER_A, MEMBER_B, MEMBER_C))))
    def test_all_visible_abc_clique_forms_one_group_with_id_from_a(self, order) -> None:
        expected_a = canonical_entity_id(namespace=DEFAULT_NAMESPACE, name_key=DEFAULT_NAME_KEY, first_member=MEMBER_A)
        groups = rc.group_visible_cliques(
            namespace=DEFAULT_NAMESPACE,
            name_key=DEFAULT_NAME_KEY,
            members=order,
            direct_pairs=abc_clique_pairs(),
        )
        assert groups == [(expected_a, (MEMBER_A, MEMBER_B, MEMBER_C))]
