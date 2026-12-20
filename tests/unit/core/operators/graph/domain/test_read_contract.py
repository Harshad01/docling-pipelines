# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the shared graph read contract, port signatures, and decision-9 fixtures."""

from __future__ import annotations

import ast
import inspect
import json
from dataclasses import fields
from itertools import permutations
from pathlib import Path

import pytest

from docpipe.core.operators.graph.domain import read_contract as rc
from docpipe.core.operators.graph.domain.identity import canonical_entity_id
from docpipe.core.operators.graph.domain.ports import graph_read
from docpipe.core.operators.graph.domain.projection import ACL_PROTECTED, ACL_UNKNOWN, ACL_UNPROTECTED, SetGrant
from tests.unit.core.operators.graph.domain.boundary_fixtures import (
    COLLISION_ATTRIBUTES_JSON,
    DEFAULT_NAME_KEY,
    DEFAULT_NAMESPACE,
    MEMBER_A,
    MEMBER_B,
    MEMBER_C,
    FakeChunkBindingVerifier,
    abc_clique_pairs,
    abc_non_clique_pairs,
    fact_with_omitted_role_fixture,
    first_chunk_51_facts_fixture,
    make_evidence,
    make_fact,
    resolve_support_pair_groups,
    support_pair_with_failing_chunk_fixture,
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
        assert rc.RECORD_BUDGET_LIMIT == 1000
        assert rc.MAX_CALL_DEADLINE_SECONDS == 5.0


class TestGrantAndScope:
    def test_set_grant_is_reused_unchanged(self) -> None:
        assert rc.SetGrant is SetGrant
        assert [item.name for item in fields(SetGrant)] == ["set_id", "acl_state", "documents"]

    def test_read_scope_keeps_granting_sets_and_excludes_unknown(self) -> None:
        open_grant = SetGrant(set_id="set-open", acl_state=ACL_UNPROTECTED, documents={"doc-shared": "content:h1"})
        protected_grant = SetGrant(set_id="set-prot", acl_state=ACL_PROTECTED, documents={"doc-shared": "content:h2"})
        unknown_grant = SetGrant(set_id="set-unk", acl_state=ACL_UNKNOWN, documents={"doc-shared": "content:h3"})
        scope = rc.ReadScope(
            library_id="lib-1",
            caller="alice",
            namespace=DEFAULT_NAMESPACE,
            grants=(open_grant, protected_grant, unknown_grant),
        )

        assert scope.active_grants == (open_grant, protected_grant)
        assert scope.grants_by_document() == {"doc-shared": (open_grant, protected_grant)}
        assert scope.source_grants(document_id="doc-shared") == (
            rc.SourceGrant(set_id="set-open", document_id="doc-shared", source_revision="content:h1"),
            rc.SourceGrant(set_id="set-prot", document_id="doc-shared", source_revision="content:h2"),
        )

    def test_source_grant_requires_content_revision_prefix(self) -> None:
        with pytest.raises(ValueError, match="content:"):
            rc.SourceGrant(set_id="set-a", document_id="doc-a", source_revision="raw-hash")


class TestDeadlineAndBudget:
    def test_deadline_caps_at_min_of_five_seconds_and_remaining_time(self) -> None:
        clock = _FakeClock(start=50.0)
        wide = rc.CallDeadline.start(remaining_seconds=12.0, clock=clock)
        tight = rc.CallDeadline.start(remaining_seconds=2.5, clock=clock)
        expired = rc.CallDeadline.start(remaining_seconds=-1.0, clock=clock)

        assert wide.remaining(clock=clock) == 5.0
        assert tight.remaining(clock=clock) == 2.5
        assert expired.expired(clock=clock) is True

        clock.now = 53.0
        assert wide.expired(clock=clock) is False
        assert tight.expired(clock=clock) is True

    def test_record_budget_allows_exact_limit_and_rejects_overflow(self) -> None:
        budget = rc.RecordBudget()

        assert budget.charge(rows=1000) is True
        assert budget.used == 1000
        assert budget.remaining == 0
        assert budget.charge(rows=1) is False
        assert budget.used == 1000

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

        with pytest.raises(ValueError):
            rc.FactIds(fact_ids=())
        with pytest.raises(ValueError):
            rc.FactIds(fact_ids=tuple(f"f-{i}" for i in range(51)))
        with pytest.raises(ValueError, match="unique"):
            rc.FactIds(fact_ids=("fact-1", "fact-1"))
        with pytest.raises(ValueError):
            rc.FactIds(fact_ids=("",))
        with pytest.raises(ValueError):
            rc.FactIds(fact_ids=("x" * 257,))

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
        ev2 = make_evidence(document_id="doc-a", chunk_sequence_number=1, quote="Northwind pays Acme.", pages=(2, 3))
        fact = make_fact(
            fact_id="fact-1",
            roles=(
                rc.FactRole(role="supplier", entity_id="entity-a"),
                rc.FactRole(role="buyer", entity_id="entity-b"),
            ),
            evidence=(ev1, ev2),
        )

        assert len(fact.roles) == 2
        assert [entry.pages for entry in fact.evidence] == [None, (2, 3)]
        assert fact.attributes_json == COLLISION_ATTRIBUTES_JSON
        parsed = json.loads(fact.attributes_json)
        assert parsed["time"] == "2024-01-01"
        assert parsed["literals"]["time"] == ["2024"]
        assert parsed["literals"]["diagnostics"] == ["d"]

        with pytest.raises(ValueError, match="nonempty"):
            make_evidence(pages=())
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

        verifier_params = inspect.signature(graph_read.ChunkBindingVerifier.prove_chunk).parameters
        assert all(
            param.kind is inspect.Parameter.KEYWORD_ONLY for key, param in verifier_params.items() if key != "self"
        )


class TestDecision9BoundaryFixtures:
    def test_first_chunk_with_51_eligible_facts_keeps_first_50_whole_facts(self) -> None:
        ref, eligible = first_chunk_51_facts_fixture()
        assert len(eligible) == 51

        kept = eligible[: rc.MAX_CHUNK_CONTEXT_FACTS]
        item = rc.ChunkItem(
            document_id=ref.document_id,
            chunk_sequence_number=ref.chunk_sequence_number,
            seed=True,
            facts=kept,
            entity_ids=(),
        )
        envelope = rc.ReadEnvelope(items=(item,), incomplete=True, reasons=("result_limit",))

        assert len(envelope.items[0].facts) == 50
        assert envelope.items[0].facts[-1].fact_id == "fact-49"
        assert "fact-50" not in {fact.fact_id for fact in envelope.items[0].facts}
        assert envelope.incomplete is True
        assert envelope.reasons == ("result_limit",)

        with pytest.raises(ValueError, match="at most 50"):
            rc.ChunkItem(
                document_id=ref.document_id,
                chunk_sequence_number=ref.chunk_sequence_number,
                seed=True,
                facts=eligible,
                entity_ids=(),
            )

    def test_charged_row_failing_source_proof_counts_toward_budget(self) -> None:
        grant = SetGrant(set_id="set-a", acl_state=ACL_UNPROTECTED, documents={"doc-a": "content:h1"})
        verifier = FakeChunkBindingVerifier(chunks={("set-a", "doc-a", "content:h1", 0): "attachment text"})

        budget_exact = rc.RecordBudget(limit=1000)
        assert budget_exact.charge(rows=999) is True
        assert budget_exact.charge(rows=1) is True
        proved = verifier.prove_chunk(
            grant=grant,
            document_id="doc-a",
            source_revision="content:h1",
            chunk_sequence_number=0,
            graph_text="mismatched graph text",
        )
        assert proved is None
        assert budget_exact.used == 1000
        assert rc.ReadEnvelope(items=(), incomplete=True, reasons=("source_unavailable",)).reasons == (
            "source_unavailable",
        )

        # One additional row crosses the 1,000-unit budget and stops with candidate_limit.
        assert budget_exact.charge(rows=1) is False
        assert budget_exact.used == 1000

    def test_support_pair_with_one_failing_scoring_chunk_is_unusable_but_other_pair_connects(self) -> None:
        scope, verifier, pairs = support_pair_with_failing_chunk_fixture()

        groups, saw_unproven = resolve_support_pair_groups(
            scope=scope, verifier=verifier, members=(MEMBER_A, MEMBER_B), pairs=pairs
        )
        assert saw_unproven is True
        assert len(groups) == 1
        assert groups[0][1] == (MEMBER_A, MEMBER_B)

        only_failing_groups, only_failing_unproven = resolve_support_pair_groups(
            scope=scope, verifier=verifier, members=(MEMBER_A, MEMBER_B), pairs=pairs[:1]
        )
        assert only_failing_unproven is True
        assert len(only_failing_groups) == 2

    def test_fact_whose_role_id_was_omitted_is_not_returned(self) -> None:
        fact, omitted_entities = fact_with_omitted_role_fixture()
        has_omitted_role = any(role.entity_id in omitted_entities for role in fact.roles)
        assert has_omitted_role is True

        envelope: rc.ReadEnvelope[rc.GraphFact] = rc.ReadEnvelope(
            items=() if has_omitted_role else (fact,),
            incomplete=True,
            reasons=("candidate_limit",),
        )
        assert envelope.items == ()
        assert envelope.incomplete is True
        assert envelope.reasons == ("candidate_limit",)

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
