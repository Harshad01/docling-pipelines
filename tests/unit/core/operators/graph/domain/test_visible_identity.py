# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

import pytest

from docpipe.core.operators.graph.domain.identity import LocalKey
from docpipe.core.operators.graph.domain.read_contract import (
    RECORD_BUDGET_LIMIT,
    CallDeadline,
    ReasonCode,
    RecordBudget,
    projected_entity_id,
)
from docpipe.core.operators.graph.domain.visible_identity import (
    IdentityMention,
    IdentityProjection,
    IdentitySupport,
    SupportEndpoint,
    project_visible_identity,
    support_read_stop,
)
from tests.unit.core.operators.graph.domain.boundary_fixtures import (
    DEFAULT_NAME_KEY,
    DEFAULT_NAMESPACE,
    MEMBER_A,
    MEMBER_B,
    MEMBER_C,
    support_pair_with_failing_chunk_fixture,
)

UNRELATED: LocalKey = ("doc-unrelated", "e")
MEMBERS = (MEMBER_A, MEMBER_B, MEMBER_C, UNRELATED)
REVISIONS: dict[str, str | None] = {member[0]: f"content:{member[0]}" for member in MEMBERS}


def _endpoint(member: LocalKey) -> SupportEndpoint:
    return SupportEndpoint(member=member, revision=REVISIONS[member[0]], chunk_sequence_number=11)


def _pair(*, left: LocalKey, right: LocalKey) -> IdentitySupport:
    return IdentitySupport(left=_endpoint(left), right=_endpoint(right))


def _project(
    *,
    members: tuple[LocalKey, ...] = MEMBERS,
    revisions: dict[str, str | None] | None = None,
    supports: tuple[IdentitySupport, ...] = (),
    incomplete_members: dict[LocalKey, ReasonCode] | None = None,
) -> IdentityProjection:
    return project_visible_identity(
        namespace=DEFAULT_NAMESPACE,
        name_key=DEFAULT_NAME_KEY,
        mentions=[IdentityMention(member=member, quote_start=0, quote_end=4) for member in members],
        scoped_revisions=REVISIONS if revisions is None else revisions,
        supports=supports,
        chunk_is_proved=lambda _: True,
        incomplete_members=incomplete_members or {},
    )


def test_located_mention_requires_both_offsets_and_a_proved_revision() -> None:
    result = project_visible_identity(
        namespace=DEFAULT_NAMESPACE,
        name_key=DEFAULT_NAME_KEY,
        mentions=(
            IdentityMention(member=MEMBER_A, quote_start=None, quote_end=4),
            IdentityMention(member=MEMBER_B, quote_start=0, quote_end=None),
            IdentityMention(member=MEMBER_C, quote_start=0, quote_end=4),
            IdentityMention(member=UNRELATED, quote_start=0, quote_end=4),
        ),
        scoped_revisions=REVISIONS | {UNRELATED[0]: None},
        supports=(),
        chunk_is_proved=lambda _: True,
        incomplete_members={},
    )

    assert set(result.entity_ids) == {MEMBER_C}


def test_stale_support_row_between_proved_members_is_discarded() -> None:
    result = _project(
        members=(MEMBER_A, MEMBER_B),
        revisions=REVISIONS | {MEMBER_B[0]: "content:new"},
        supports=(_pair(left=MEMBER_A, right=MEMBER_B),),
    )

    assert len(set(result.entity_ids.values())) == 2
    assert not result.incomplete
    assert not result.omitted


def test_out_of_scope_support_does_not_require_a_chunk_proof() -> None:
    result = project_visible_identity(
        namespace=DEFAULT_NAMESPACE,
        name_key=DEFAULT_NAME_KEY,
        mentions=[IdentityMention(member=member, quote_start=0, quote_end=4) for member in MEMBERS],
        scoped_revisions={key: revision for key, revision in REVISIONS.items() if key != MEMBER_B[0]},
        supports=(_pair(left=MEMBER_A, right=MEMBER_B), _pair(left=MEMBER_B, right=MEMBER_C)),
        chunk_is_proved=lambda _: pytest.fail("Out-of-scope scoring chunks must not reach proof"),
        incomplete_members={},
    )

    assert set(result.entity_ids) == {MEMBER_A, MEMBER_C, UNRELATED}
    assert not result.incomplete


def test_unproved_eligible_partner_omits_the_affected_component() -> None:
    result = _project(
        revisions=REVISIONS | {MEMBER_C[0]: None},
        supports=(_pair(left=MEMBER_A, right=MEMBER_B), _pair(left=MEMBER_B, right=MEMBER_C)),
    )

    assert set(result.entity_ids) == {UNRELATED}
    assert result.omitted == {MEMBER_A, MEMBER_B}
    assert result.incomplete
    assert result.reasons == ("source_unavailable",)


@pytest.mark.parametrize("reason", ["candidate_limit", "deadline"])
def test_incomplete_support_omits_the_component_including_non_cliques(reason: ReasonCode) -> None:
    result = _project(
        supports=(_pair(left=MEMBER_A, right=MEMBER_B), _pair(left=MEMBER_B, right=MEMBER_C)),
        incomplete_members={MEMBER_C: reason},
    )

    assert set(result.entity_ids) == {UNRELATED}
    assert result.omitted == {MEMBER_A, MEMBER_B, MEMBER_C}
    assert result.incomplete
    assert result.reasons == (reason,)


def test_synthetic_second_scoring_row_can_still_connect_same_pair() -> None:
    fixture = support_pair_with_failing_chunk_fixture()
    graph_texts: dict[SupportEndpoint, str] = {}
    supports: list[IdentitySupport] = []
    for pair in fixture.pairs:
        left = SupportEndpoint(member=pair.left, revision=pair.left_revision, chunk_sequence_number=pair.left_chunk)
        right = SupportEndpoint(member=pair.right, revision=pair.right_revision, chunk_sequence_number=pair.right_chunk)
        graph_texts.update({left: pair.left_text, right: pair.right_text})
        supports.append(IdentitySupport(left=left, right=right))

    for pairs in (supports, list(reversed(supports))):
        result = project_visible_identity(
            namespace=fixture.scope.namespace,
            name_key=DEFAULT_NAME_KEY,
            mentions=[IdentityMention(member=member, quote_start=0, quote_end=4) for member in (MEMBER_A, MEMBER_B)],
            scoped_revisions={key: rev for grant in fixture.scope.grants for key, rev in grant.documents.items()},
            supports=pairs,
            chunk_is_proved=lambda chunk: (
                fixture.attachment_texts.get((chunk.member[0], chunk.chunk_sequence_number)) == graph_texts[chunk]
            ),
            incomplete_members={},
        )

        expected_id = projected_entity_id(
            namespace=fixture.scope.namespace, name_key=DEFAULT_NAME_KEY, members=(MEMBER_A, MEMBER_B)
        )
        assert result.entity_ids == {MEMBER_A: expected_id, MEMBER_B: expected_id}
        assert result.reasons == ("source_unavailable",)


def test_support_budget_counts_a_failed_proof_and_checks_only_needed_reads() -> None:
    budget = RecordBudget(used=RECORD_BUDGET_LIMIT - 1)
    deadline = CallDeadline.start()
    assert support_read_stop(budget=budget, deadline=deadline) is None
    assert budget.charge()
    result = project_visible_identity(
        namespace=DEFAULT_NAMESPACE,
        name_key=DEFAULT_NAME_KEY,
        mentions=[IdentityMention(member=member, quote_start=0, quote_end=4) for member in (MEMBER_A, MEMBER_B)],
        scoped_revisions=REVISIONS,
        supports=(_pair(left=MEMBER_A, right=MEMBER_B),),
        chunk_is_proved=lambda chunk: chunk.member == MEMBER_A,
        incomplete_members={},
    )

    assert len(set(result.entity_ids.values())) == 2
    assert result.reasons == ("source_unavailable",)
    assert budget.used == RECORD_BUDGET_LIMIT
    assert support_read_stop(budget=budget, deadline=deadline) == "candidate_limit"
    assert support_read_stop(budget=RecordBudget(), deadline=CallDeadline.start(remaining_seconds=0)) == "deadline"
