# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Word search over facts: both graph readers must find the same facts in the same order.

The Neo4j half runs only when the KG_TEST_NEO4J_* variables are set. The file half always runs.
"""

from pathlib import Path

import pytest

from docpipe.core.operators.graph.domain.models import DISPOSITION_FLAGGED
from docpipe.core.operators.graph.domain.projection import ACL_PROTECTED, ACL_UNPROTECTED
from tests.unit.core.operators.graph.adapters.parity.test_backend_parity import _run_parity
from tests.unit.core.operators.graph.adapters.read_fixtures import (
    EntitySpec,
    FactSpec,
    SetSpec,
    World,
    make_document,
    single_set_world,
)

_DIAGNOSTICS = (
    '{"literals":{},"time":null,"diagnostics":{"rejected_roles":[{"value":"Hiddenfield"}],'
    '"value_checks":[],"conflicting_proposals":[]}}'
)
_STATEMENTS = {
    "tax": "The tax ID is 998-99-5253.",
    "short": "Invoice INV-12 is paid.",
    "long": "Invoice INV-123 is paid.",
    "party": "Either party may end the contract.",
    "japanese": "本契約は東京で終了する。",
    "special": "The rate is 5% (net) of A*B\\C.",
    "umlaut": "Die ÜBUNG endet im Mai.",
    "old_letter": "The \u017fupply ends.",
}


def _document(
    *, document_id: str = "doc-a", statements: dict[str, str], quotes: dict[str, str] | None = None, **kwargs
):
    """One document with a chunk per fact, so each quote is its own text."""
    texts = {i: (quotes or {}).get(key, f"Line {i}.") for i, key in enumerate(statements)}
    facts = tuple(
        FactSpec(fact_id=f"{document_id}-{key}", chunks=(i,), predicate="states", statement=statement)
        for i, (key, statement) in enumerate(statements.items())
    )
    return make_document(document_id=document_id, texts=texts, facts=facts, **kwargs)


def _search(*, world: World, tmp_path: Path, query: str, **kwargs):
    """Search every available store, check that they agree, and return the one result."""
    results = [
        result for _, result in _run_parity(world=world, tmp_path=tmp_path, tool="search_facts", query=query, **kwargs)
    ]
    first = results[0]
    for result in results[1:]:
        assert [fact.fact_id for fact in result.items] == [fact.fact_id for fact in first.items]
        assert result.reasons == first.reasons
    return first


def _ids(result) -> list[str]:
    return [fact.fact_id.removeprefix("doc-a-") for fact in result.items]


@pytest.mark.parametrize(
    ("query", "found"),
    [
        ("998-99-5253", ["tax"]),
        ("INV-12", ["short"]),
        ("art", []),
        ("東京の契約", ["japanese"]),
        ("5% (net)", ["special"]),
        ("übung", ["umlaut"]),
        ("supply", []),
        ("nothing here matches", []),
        ("(*%\\", []),
        ("99-5253", ["tax"]),
    ],
)
def test_facts_are_found_by_whole_words(tmp_path, query, found):
    result = _search(world=single_set_world(_document(statements=_STATEMENTS)), tmp_path=tmp_path, query=query)

    assert _ids(result) == found
    assert not result.incomplete


def test_a_found_fact_carries_its_quote_and_source(tmp_path):
    document = _document(statements={"tax": _STATEMENTS["tax"]}, quotes={"tax": "Tax Id: 998-99-5253"})

    (fact,) = _search(world=single_set_world(document), tmp_path=tmp_path, query="tax ID").items

    assert (fact.document_id, fact.roles) == ("doc-a", ())
    assert [(entry.chunk_sequence_number, entry.quote) for entry in fact.evidence] == [(0, "Tax Id: 998-99-5253")]


def test_rare_words_come_first_and_a_quote_counts_half(tmp_path):
    statements = {f"n{i}": f"Invoice line {i} is paid." for i in range(8)} | {
        "quoted": "One amount is open.",
        "stated": "The Zeppelin amount is open.",
    }
    document = _document(statements=statements, quotes={"quoted": "Zeppelin"})

    result = _search(world=single_set_world(document), tmp_path=tmp_path, query="invoice Zeppelin")

    assert _ids(result)[:3] == ["stated", "quoted", "n0"]
    assert len(result.items) == 6
    assert not result.incomplete


def test_a_rare_identifier_beats_two_common_words(tmp_path):
    statements = {f"n{i}": f"Invoice line {i} is paid." for i in range(8)} | {"rare": "Reference INV-12 applies."}

    result = _search(
        world=single_set_world(_document(statements=statements)), tmp_path=tmp_path, query="paid invoice INV-12"
    )

    assert _ids(result)[:2] == ["rare", "n0"]


def test_a_longer_word_without_spaces_ranks_first(tmp_path):
    statements = {"short": "契約は有効。", "long": "この契約書は東京で有効である。"}

    result = _search(world=single_set_world(_document(statements=statements)), tmp_path=tmp_path, query="契約書")

    assert _ids(result) == ["long", "short"]


def test_flagged_facts_and_diagnostics_are_not_searched(tmp_path):
    document = make_document(
        document_id="doc-a",
        texts={0: "A line.", 1: "Another line."},
        facts=(
            FactSpec(fact_id="flagged", chunks=(0,), statement="Hiddenfield is true.", disposition=DISPOSITION_FLAGGED),
            FactSpec(fact_id="diagnosed", chunks=(1,), statement="A field is true.", attributes_json=_DIAGNOSTICS),
        ),
    )

    assert _search(world=single_set_world(document), tmp_path=tmp_path, query="Hiddenfield").items == ()


def test_a_search_stays_in_the_given_document(tmp_path):
    world = single_set_world(
        _document(statements=_STATEMENTS), _document(document_id="doc-a-annex", statements=_STATEMENTS)
    )

    both = _search(world=world, tmp_path=tmp_path, query="tax ID")
    one = _search(world=world, tmp_path=tmp_path, query="tax ID", document_id="doc-a")
    missing = _search(world=world, tmp_path=tmp_path, query="tax ID", document_id="doc")

    assert {fact.document_id for fact in both.items} == {"doc-a", "doc-a-annex"}
    assert {fact.document_id for fact in one.items} == {"doc-a"}
    assert (missing.items, missing.reasons) == ((), ())


def test_hidden_documents_change_nothing(tmp_path):
    """Hidden facts would turn the order around if they were counted: they hold `amber` often and `violet` never."""
    visible = _document(
        statements={
            "amber": "The amber lamp is on.",
            "violet": "The violet lamp is on.",
            "other": "The violet door is open.",
        }
    )
    hidden = _document(
        document_id="doc-hidden",
        statements={f"h{i}": f"The amber lamp {i} is on." for i in range(20)},
        allowed_users=("other",),
    )
    alone = World(sets=(SetSpec(set_id="set-open", acl_state=ACL_UNPROTECTED, documents=(visible,)),))
    with_hidden = World(sets=(*alone.sets, SetSpec(set_id="set-prot", acl_state=ACL_PROTECTED, documents=(hidden,))))

    expected = _search(world=alone, tmp_path=tmp_path / "alone", query="amber violet lamp")
    result = _search(world=with_hidden, tmp_path=tmp_path / "hidden", query="amber violet lamp")
    refused = _search(world=with_hidden, tmp_path=tmp_path / "refused", query="amber", document_id="doc-hidden")

    assert _ids(expected)[0] == "amber"
    assert _ids(result) == _ids(expected)
    assert result.reasons == expected.reasons
    assert (refused.items, refused.reasons) == ((), ())


def test_a_replaced_revision_is_not_found(tmp_path):
    document = _document(statements={"tax": _STATEMENTS["tax"]})
    world = World(
        sets=(
            SetSpec(
                set_id="set-open",
                acl_state=ACL_UNPROTECTED,
                documents=(document,),
                revision_overrides={"doc-a": "content:newer"},
            ),
        )
    )

    assert _search(world=world, tmp_path=tmp_path, query="tax ID").items == ()


def test_a_match_without_a_proved_source_makes_room_for_the_next(tmp_path):
    statements = {f"n{i:02}": f"The amber lamp {i:02} is on." for i in range(26)}
    world = single_set_world(_document(statements=statements))
    verifier = world.verifier(attachment_overrides={("set-open", "doc-a", i): "Changed text." for i in range(20)})

    result = _search(world=world, tmp_path=tmp_path, query="amber", verifier=verifier)

    assert _ids(result) == ["n20", "n21", "n22", "n23", "n24", "n25"]
    assert result.reasons == ("source_unavailable",)


def test_named_facts_show_their_entities(tmp_path):
    document = make_document(
        document_id="doc-a",
        texts={0: "Acme supplies Northwind."},
        entities=(EntitySpec(local_id="acme", name="Acme", chunks=(0,)),),
        facts=(
            FactSpec(fact_id="supply", chunks=(0,), roles=(("supplier", "acme"),), statement="Acme supplies steel."),
        ),
    )

    (fact,) = _search(world=single_set_world(document), tmp_path=tmp_path, query="steel").items

    assert [role.role for role in fact.roles] == ["supplier"]
