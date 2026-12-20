# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

from collections.abc import Callable, Sequence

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
    combine_projections,
    project_visible_identity,
    resolve_required_entity_ids,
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


def _located(members: Sequence[LocalKey]) -> list[IdentityMention]:
    return [IdentityMention(member=member, quote_start=0, quote_end=4) for member in members]


def _all_proved(_: SupportEndpoint) -> bool:
    return True


def _project(
    *,
    members: Sequence[LocalKey] = MEMBERS,
    mentions: Sequence[IdentityMention] | None = None,
    revisions: dict[str, str | None] | None = None,
    supports: Sequence[IdentitySupport] = (),
    chunk_is_proved: Callable[[SupportEndpoint], bool] = _all_proved,
    incomplete_members: dict[LocalKey, ReasonCode] | None = None,
) -> IdentityProjection:
    return project_visible_identity(
        namespace=DEFAULT_NAMESPACE,
        name_key=DEFAULT_NAME_KEY,
        mentions=_located(members) if mentions is None else mentions,
        scoped_revisions=REVISIONS if revisions is None else revisions,
        supports=supports,
        chunk_is_proved=chunk_is_proved,
        incomplete_members=incomplete_members or {},
    )


def test_located_mention_requires_both_offsets_and_a_proved_revision() -> None:
    result = _project(
        mentions=(
            IdentityMention(member=MEMBER_A, quote_start=None, quote_end=4),
            IdentityMention(member=MEMBER_B, quote_start=0, quote_end=None),
            IdentityMention(member=MEMBER_C, quote_start=0, quote_end=4),
            IdentityMention(member=UNRELATED, quote_start=0, quote_end=4),
        ),
        revisions=REVISIONS | {UNRELATED[0]: None},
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


def test_stale_support_row_is_discarded_before_an_unprovable_partner_is_noticed() -> None:
    result = _project(
        members=(MEMBER_A, MEMBER_B),
        revisions=REVISIONS | {MEMBER_A[0]: "content:new", MEMBER_B[0]: None},
        supports=(_pair(left=MEMBER_A, right=MEMBER_B),),
    )

    assert set(result.entity_ids) == {MEMBER_A}
    assert not result.omitted
    assert not result.incomplete


def test_out_of_scope_support_does_not_require_a_chunk_proof() -> None:
    result = _project(
        revisions={key: revision for key, revision in REVISIONS.items() if key != MEMBER_B[0]},
        supports=(_pair(left=MEMBER_A, right=MEMBER_B), _pair(left=MEMBER_B, right=MEMBER_C)),
        chunk_is_proved=lambda _: pytest.fail("Out-of-scope scoring chunks must not reach proof"),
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

    expected_id = projected_entity_id(
        namespace=fixture.scope.namespace, name_key=DEFAULT_NAME_KEY, members=(MEMBER_A, MEMBER_B)
    )
    for pairs in (supports, list(reversed(supports))):
        result = _project(
            members=(MEMBER_A, MEMBER_B),
            revisions={key: rev for grant in fixture.scope.grants for key, rev in grant.documents.items()},
            supports=pairs,
            chunk_is_proved=lambda chunk: (
                fixture.attachment_texts.get((chunk.member[0], chunk.chunk_sequence_number)) == graph_texts[chunk]
            ),
        )

        assert result.entity_ids == {MEMBER_A: expected_id, MEMBER_B: expected_id}
        assert result.reasons == ("source_unavailable",)


def test_failed_scoring_chunk_keeps_the_members_apart_and_reports_source_unavailable() -> None:
    result = _project(
        members=(MEMBER_A, MEMBER_B),
        supports=(_pair(left=MEMBER_A, right=MEMBER_B),),
        chunk_is_proved=lambda chunk: chunk.member == MEMBER_A,
    )

    assert len(set(result.entity_ids.values())) == 2
    assert result.reasons == ("source_unavailable",)
    assert not result.omitted


@pytest.mark.parametrize(
    ("used", "limit", "remaining_seconds", "expected"),
    [
        pytest.param(RECORD_BUDGET_LIMIT - 1, RECORD_BUDGET_LIMIT, None, None, id="one-row-left"),
        pytest.param(RECORD_BUDGET_LIMIT, RECORD_BUDGET_LIMIT, None, "candidate_limit", id="limit-reached"),
        pytest.param(0, 0, None, "candidate_limit", id="zero-limit"),
        pytest.param(0, RECORD_BUDGET_LIMIT, 0, "deadline", id="deadline-expired"),
        pytest.param(RECORD_BUDGET_LIMIT, RECORD_BUDGET_LIMIT, 0, "deadline", id="both-hit-deadline-wins"),
    ],
)
def test_support_read_stop_checks_the_budget_and_the_deadline(
    *, used: int, limit: int, remaining_seconds: float | None, expected: ReasonCode | None
) -> None:
    stop = support_read_stop(
        budget=RecordBudget(limit=limit, used=used), deadline=CallDeadline.start(remaining_seconds=remaining_seconds)
    )

    assert stop == expected


def test_combine_projections_unions_ids_omissions_and_reasons() -> None:
    a_and_b = _project(members=(MEMBER_A, MEMBER_B), incomplete_members={MEMBER_B: "deadline"})
    c_and_unrelated = _project(members=(MEMBER_C, UNRELATED), incomplete_members={MEMBER_C: "candidate_limit"})

    combined = combine_projections([a_and_b, c_and_unrelated])

    assert set(combined.entity_ids) == {MEMBER_A, UNRELATED}
    assert combined.omitted == {MEMBER_B, MEMBER_C}
    assert combined.reasons == ("deadline", "candidate_limit")


def test_combining_no_projections_gives_an_empty_projection() -> None:
    combined = combine_projections([])

    assert not combined.entity_ids
    assert not combined.omitted
    assert not combined.incomplete


def test_required_entities_resolve_in_order_across_combined_projections() -> None:
    carrier = _project(members=(MEMBER_A,))
    vendor = _project(members=(MEMBER_C,))
    combined = combine_projections([carrier, vendor])

    resolved = resolve_required_entity_ids(projection=combined, entities=(MEMBER_C, MEMBER_A))

    assert resolved == (vendor.entity_ids[MEMBER_C], carrier.entity_ids[MEMBER_A])


def test_required_entities_are_withheld_when_any_role_is_missing() -> None:
    combined = combine_projections([_project(members=(MEMBER_A,)), _project(members=(MEMBER_C,))])

    assert resolve_required_entity_ids(projection=combined, entities=(MEMBER_A, MEMBER_B, MEMBER_C)) is None
    assert resolve_required_entity_ids(projection=combined, entities=()) == ()
