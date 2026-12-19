# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Behaviour every graph backend must share: publish, replace, resolve, delete, project and fail atomically.

The `make_store` fixture runs each test on the file backend and, when a test server is configured, on Neo4j.
"""

import json
from dataclasses import replace
from itertools import permutations

import pytest

from docpipe.core.operators.graph.application.document_reader import InvalidDocumentError
from docpipe.core.operators.graph.domain.models import DECISION_AMBIGUOUS, DECISION_MERGED, DECISION_NEW
from docpipe.core.operators.graph.domain.projection import SetGrant
from tests.unit.operators.storage.graph_store.graph_documents import (
    alias,
    document_row,
    entity,
    evidence,
    fact,
)

NAME = "Acme Corp"


def token(*numbers: int) -> str:
    """Quoted context with exactly these keyword hits, so the test chooses every similarity."""
    return "".join(f"[{number}]" for number in numbers)


def acme_row(doc: str, *numbers: int, **options):
    return document_row(
        doc,
        entities=[entity(doc, "e1", NAME, f"{NAME} {token(*numbers)}")],
        **options,
    )


def decisions(graph, *docs: str) -> dict[str, str]:
    return {
        doc: rows.local_entities[0]["decision"]
        for doc, rows in graph.store.read_documents(document_ids=list(docs)).items()
    }


def canonical_ids(graph, *docs: str) -> dict[str, str]:
    stored = graph.store.read_documents(document_ids=list(docs))
    return {doc: rows.local_entities[0]["canonical_id"] for doc, rows in stored.items()}


def snapshot(graph) -> dict:
    """Everything stored, minus the completion stamp, which is new on every publish."""
    return {
        doc: replace(rows, document={k: v for k, v in rows.document.items() if k != "completed_at"})
        for doc, rows in graph.store.read_documents().items()
    }


KEYWORDS = [f"[{number}]" for number in range(1, 20)]


class TestLexicalPublish:
    def test_publishes_structure_and_reports_counts(self, make_graph):
        graph = make_graph()
        row = document_row(
            "d1",
            ("Intro text", "Terms text", "More terms"),
            headings=[["Agreement"], ["Agreement", "Terms"], ["Agreement", "Terms"]],
            semantic=False,
        )

        counts = graph.publish(row)[0]

        stored = graph.store.read_documents()["d1"]
        assert (counts.chunks, counts.sections, counts.replaced) == (3, 2, False)
        assert [chunk["sequence"] for chunk in stored.chunks] == [0, 1, 2]
        assert {json.loads(section["path_json"])[-1] for section in stored.sections} == {"Agreement", "Terms"}
        assert stored.local_entities == [] and stored.facts == []
        assert graph.embedder.calls == []

    def test_republishing_replaces_every_row_of_the_document(self, make_graph):
        graph = make_graph()
        graph.publish(document_row("d1", ("a", "b", "c"), semantic=False))

        counts = graph.publish(document_row("d1", ("only",), semantic=False))[0]

        assert counts.replaced is True
        assert [chunk["text"] for chunk in graph.store.read_documents()["d1"].chunks] == ["only"]

    def test_republishing_the_same_input_is_idempotent(self, make_graph):
        graph = make_graph(*KEYWORDS)
        row = acme_row("d1", 1, 2)
        graph.publish(row)
        before = snapshot(graph)

        graph.publish(row)

        assert snapshot(graph) == before

    def test_a_document_is_stored_once_per_namespace(self, make_store):
        first, second = make_store("one"), make_store("two")

        from tests.unit.operators.storage.graph_store.conftest import Graph
        from tests.unit.operators.storage.graph_store.graph_documents import KeywordEmbedder

        Graph(store=first, embedder=KeywordEmbedder([])).publish(document_row("d1", semantic=False))

        assert list(first.read_documents()) == ["d1"]
        assert second.read_documents() == {}


class TestResolution:
    def test_same_name_with_matching_context_merges(self, make_graph):
        graph = make_graph(*KEYWORDS)

        graph.publish(acme_row("d1", 1, 2))
        counts = graph.publish(acme_row("d2", 1, 2))[0]

        assert decisions(graph, "d1", "d2") == {"d1": DECISION_NEW, "d2": DECISION_MERGED}
        assert len(set(canonical_ids(graph, "d1", "d2").values())) == 1
        assert (counts.entities_merged, counts.entities_created) == (1, 0)

    def test_same_name_with_other_context_stays_separate(self, make_graph):
        graph = make_graph(*KEYWORDS)

        graph.publish(acme_row("d1", 1, 2), acme_row("d2", 3, 4))

        assert decisions(graph, "d1", "d2") == {"d1": DECISION_NEW, "d2": DECISION_NEW}
        assert len(set(canonical_ids(graph, "d1", "d2").values())) == 2

    def test_unicode_space_variants_are_candidates_of_one_name(self, make_graph):
        graph = make_graph(*KEYWORDS)
        row = document_row("d2", entities=[entity("d2", "e1", "Acme\u00a0Corp", f"Acme Corp {token(1, 2)}")])

        graph.publish(acme_row("d1", 1, 2), row)

        assert decisions(graph, "d1", "d2")["d2"] == DECISION_MERGED

    def test_two_qualifying_candidates_make_an_ambiguous_separate_entity(self, make_graph):
        graph = make_graph(*KEYWORDS)

        counts = graph.publish(
            acme_row("d1", *range(1, 11)), acme_row("d2", *range(3, 13)), acme_row("d3", *range(2, 12))
        )[2]

        assert decisions(graph, "d3")["d3"] == DECISION_AMBIGUOUS
        assert counts.resolution_ambiguities == 1
        assert len(set(canonical_ids(graph, "d1", "d2", "d3").values())) == 3

    def test_provider_failure_fails_the_document_and_keeps_the_old_revision(self, make_graph):
        graph = make_graph(*KEYWORDS)
        graph.publish(acme_row("d1", 1, 2), acme_row("d2", 3, 4))
        before = snapshot(graph)
        graph.embedder.fail = True

        with pytest.raises(Exception, match="Embedding provider"):
            graph.publish(acme_row("d2", 1, 2))

        assert snapshot(graph) == before

    def test_a_document_never_merges_two_of_its_own_entities(self, make_graph):
        graph = make_graph(*KEYWORDS)
        twin = document_row(
            "d1",
            entities=[
                entity("d1", "e1", NAME, f"{NAME} {token(1, 2)}"),
                entity("d1", "e2", NAME, f"{NAME} {token(1, 2)}"),
            ],
        )

        graph.publish(twin)

        stored = graph.store.read_documents()["d1"].local_entities
        assert len({row["canonical_id"] for row in stored}) == 2

    @pytest.mark.parametrize("order", list(permutations("abc")))
    def test_a_bridging_mention_gives_the_same_entities_in_any_arrival_order(self, make_graph, order):
        mentions = {"a": range(1, 11), "b": range(2, 12), "c": range(3, 13)}
        graph = make_graph(*KEYWORDS)

        for name in order:
            graph.publish(acme_row(name, *mentions[name]))

        assert len(set(canonical_ids(graph, "a", "b", "c").values())) == 1
        # Replaying a document must not move anything.
        before = snapshot(graph)
        graph.publish(acme_row("b", *mentions["b"]))
        assert snapshot(graph) == before

    def test_deleting_the_bridge_separates_the_endpoints_without_embedding(self, make_graph):
        graph = make_graph(*KEYWORDS)
        graph.publish(acme_row("a", *range(1, 11)), acme_row("b", *range(2, 12)), acme_row("c", *range(3, 13)))
        calls = len(graph.embedder.calls)

        assert graph.publisher.delete(document_id="b") is True

        assert len(set(canonical_ids(graph, "a", "c").values())) == 2
        assert len(graph.embedder.calls) == calls

    def test_only_scored_pairs_of_qualifying_context_are_stored(self, make_graph):
        graph = make_graph(*KEYWORDS)

        graph.publish(acme_row("d1", 1, 2), acme_row("d2", 1, 2), acme_row("d3", 3, 4))

        pairs = {(row["document_a"], row["document_b"]) for row in graph.store.read_documents()["d2"].support}
        assert pairs == {("d1", "d2")}


class TestFactsAndAliases:
    def test_grounded_facts_keep_roles_evidence_and_flags(self, make_graph):
        graph = make_graph(*KEYWORDS)
        row = document_row(
            "d1",
            entities=[entity("d1", "e1", NAME, f"{NAME} {token(1)}")],
            facts=[
                fact("d1", "f1", "Acme signs", roles=[("party", "e1")]),
                fact("d1", "f2", "Maybe renewal", disposition="flagged"),
            ],
        )

        counts = graph.publish(row)[0]

        stored = graph.store.read_documents()["d1"]
        assert (counts.facts, counts.flagged_facts) == (2, 1)
        assert [(role["fact_id"], role["role"]) for role in stored.roles] == [("f1", "party")]
        assert {grounding["fact_id"] for grounding in stored.groundings} == {"f1"}
        flagged = next(item for item in stored.facts if item["fact_id"] == "f2")
        assert flagged["disposition"] == "flagged"

    def test_the_attribute_envelope_is_stored_verbatim(self, make_graph):
        graph = make_graph()
        envelope = json.dumps({"literals": {"key": "value"}, "time": None, "diagnostics": {"literals": 1}})

        graph.publish(document_row("d1", facts=[fact("d1", "f1", "Fact one", attributes=envelope)]))

        assert graph.store.read_documents()["d1"].facts[0]["attributes_json"] == envelope

    def test_a_fact_unions_evidence_from_several_chunks(self, make_graph):
        graph = make_graph()
        items = [evidence("d1", 0, "first"), evidence("d1", 1, "second")]

        graph.publish(document_row("d1", ("first", "second"), facts=[fact("d1", "f1", "Both", evidence_items=items)]))

        assert {row["chunk_sequence"] for row in graph.store.read_documents()["d1"].groundings} == {0, 1}

    def test_aliases_are_scoped_to_their_document_and_conflicts_are_marked(self, make_graph):
        graph = make_graph(*KEYWORDS)
        row = document_row(
            "d1",
            entities=[
                entity("d1", "e1", "Acme Corporation", "Acme Corporation (Acme)"),
                entity("d1", "e2", "Acme Capital", "Acme Capital (Acme)"),
            ],
            aliases=[
                alias("d1", "e1", "Acme", "Acme Corporation", "Acme Corporation (Acme)"),
                alias("d1", "e2", "Acme", "Acme Capital", "Acme Capital (Acme)"),
                alias("d1", None, "Zed", "Zed Holdings", "Zed Holdings (Zed)", disposition="flagged"),
            ],
        )

        counts = graph.publish(row)[0]

        statuses = sorted(item["status"] for item in graph.store.read_documents()["d1"].aliases)
        assert statuses == ["conflict", "conflict", "diagnostic"]
        # One short name with two definitions is one conflict.
        assert counts.alias_conflicts == 1

    def test_mentions_are_listed_per_chunk(self, make_graph):
        graph = make_graph()
        row = document_row(
            "d1",
            ("Acme here", "Nothing here"),
            entities=[entity("d1", "e1", NAME, "Acme here", sequence=0)],
        )
        graph.publish(row)

        assert [item["local_id"] for item in graph.store.entities_in_chunk(document_id="d1", chunk_sequence=0)] == [
            "e1"
        ]
        assert graph.store.entities_in_chunk(document_id="d1", chunk_sequence=1) == []

    def test_invalid_input_changes_nothing(self, make_graph):
        graph = make_graph()
        graph.publish(document_row("d1", ("a",), semantic=False))
        before = snapshot(graph)
        bad = document_row("d1", facts=[fact("d1", "f1", "Dangling", roles=[("party", "missing")])])

        with pytest.raises(InvalidDocumentError):
            graph.publish(bad)

        assert snapshot(graph) == before


class TestAtomicity:
    @pytest.mark.parametrize("stage", ["write_document", "update_resolution"])
    def test_a_failure_in_any_stage_keeps_the_previous_revision(self, make_graph, monkeypatch, stage):
        graph = make_graph(*KEYWORDS)
        graph.publish(acme_row("d1", 1, 2), acme_row("d2", 1, 2))
        before = snapshot(graph)
        transaction_type = type(graph.store.document_transaction().__enter__())
        real = getattr(transaction_type, stage)

        def broken(self, **kwargs):
            real(self, **kwargs)
            msg = "injected failure"
            raise RuntimeError(msg)

        monkeypatch.setattr(transaction_type, stage, broken)

        with pytest.raises(RuntimeError, match="injected"):
            graph.publish(acme_row("d1", 3, 4))
        monkeypatch.undo()

        assert snapshot(graph) == before
        assert graph.store.read_documents()["d1"].document["completed_at"] is not None


class TestRetraction:
    def test_deleting_removes_the_document_and_reports_absence(self, make_graph):
        graph = make_graph(*KEYWORDS)
        graph.publish(acme_row("d1", 1, 2))

        assert graph.publisher.delete(document_id="d1") is True
        assert graph.publisher.delete(document_id="d1") is False
        assert graph.store.read_documents() == {}


class TestProjection:
    @staticmethod
    def stored(graph):
        graph.publish(
            document_row(
                "open",
                allowed_users=["ann", "bob"],
                entities=[entity("open", "e1", NAME, f"{NAME} {token(1, 2)}")],
                facts=[fact("open", "f1", "Open fact", roles=[("party", "e1")])],
            ),
            document_row(
                "private",
                allowed_users=["ann"],
                entities=[entity("private", "e1", NAME, f"{NAME} {token(1, 2)}")],
                facts=[fact("private", "f1", "Private fact", roles=[("party", "e1")])],
            ),
        )
        return {doc: rows.document["source_revision"] for doc, rows in graph.store.read_documents().items()}

    def test_protected_sets_check_the_caller_against_current_users(self, make_graph):
        graph = make_graph(*KEYWORDS)
        revisions = self.stored(graph)
        grant = SetGrant(set_id="s", acl_state="protected", documents=revisions)

        assert graph.store.project_evidence(caller="ann", grants=[grant]).documents == ["open", "private"]
        assert graph.store.project_evidence(caller="bob", grants=[grant]).documents == ["open"]

    def test_unprotected_sets_skip_the_user_check_and_unknown_sets_give_nothing(self, make_graph):
        graph = make_graph(*KEYWORDS)
        revisions = self.stored(graph)

        open_set = SetGrant(set_id="s", acl_state="unprotected", documents=revisions)
        unknown = SetGrant(set_id="u", acl_state="unknown", documents=revisions)

        assert graph.store.project_evidence(caller="bob", grants=[open_set]).documents == ["open", "private"]
        assert graph.store.project_evidence(caller="ann", grants=[unknown]).documents == []

    def test_a_protected_document_without_allowed_users_is_hidden_from_everyone(self, make_graph):
        graph = make_graph()
        graph.publish(document_row("d1", allowed_users=None, semantic=False))
        revision = graph.store.read_documents()["d1"].document["source_revision"]
        protected = SetGrant(set_id="s", acl_state="protected", documents={"d1": revision})

        assert graph.store.project_evidence(caller="ann", grants=[protected]).documents == []

    def test_independent_sets_union_their_authorized_documents(self, make_graph):
        graph = make_graph(*KEYWORDS)
        revisions = self.stored(graph)
        mine = SetGrant(set_id="a", acl_state="protected", documents={"private": revisions["private"]})
        open_set = SetGrant(set_id="b", acl_state="unprotected", documents={"open": revisions["open"]})
        unknown = SetGrant(set_id="c", acl_state="unknown", documents=revisions)

        projection = graph.store.project_evidence(caller="ann", grants=[mine, open_set, unknown])
        denied = graph.store.project_evidence(caller="bob", grants=[mine, open_set, unknown])

        assert projection.documents == ["open", "private"]
        assert denied.documents == ["open"]

    def test_a_revision_mismatch_hides_the_document_and_flags_coverage(self, make_graph):
        graph = make_graph(*KEYWORDS)
        revisions = self.stored(graph)
        stale = {**revisions, "open": "0"}

        projection = graph.store.project_evidence(
            caller="ann", grants=[SetGrant(set_id="s", acl_state="protected", documents=stale)]
        )

        assert projection.documents == ["private"]
        assert projection.incomplete_coverage is True
        assert all(fact["document_id"] == "private" for fact in projection.facts)

    def test_identity_groups_join_only_visible_documents(self, make_graph):
        graph = make_graph(*KEYWORDS)
        revisions = self.stored(graph)

        both = graph.store.project_evidence(
            caller="ann", grants=[SetGrant(set_id="s", acl_state="protected", documents=revisions)]
        )
        one = graph.store.project_evidence(
            caller="bob", grants=[SetGrant(set_id="s", acl_state="protected", documents=revisions)]
        )

        assert [sorted(group) for group in both.entity_groups] == [[("open", "e1"), ("private", "e1")]]
        assert one.entity_groups == [[("open", "e1")]]


class TestMentionsAndIdentityAfterDeletion:
    def test_a_mention_keeps_its_source_chunk_quote_and_offsets_until_the_document_goes(self, make_graph):
        graph = make_graph()
        row = document_row(
            "d1",
            ("first", "Acme Corp is here"),
            entities=[entity("d1", "e1", "Acme Corp", "Acme Corp", sequence=1)],
        )
        graph.publish(row)

        mention = graph.store.read_documents()["d1"].mentions[0]

        assert (mention["chunk_sequence"], mention["quote"]) == (1, "Acme Corp")
        in_chunk = graph.store.entities_in_chunk(document_id="d1", chunk_sequence=1)
        assert [(item["document_id"], item["local_id"]) for item in in_chunk] == [("d1", "e1")]
        assert (mention["quote_start"], mention["quote_end"]) == (0, len("Acme Corp"))
        graph.publish(document_row("d1", ("first", "Acme Corp is here")))
        assert graph.store.read_documents()["d1"].mentions == []
        assert graph.store.entities_in_chunk(document_id="d1", chunk_sequence=1) == []

    def test_projected_groups_without_the_bridge_match_a_build_that_never_had_it(self, make_store, tmp_path):
        from tests.unit.operators.storage.graph_store.conftest import Graph
        from tests.unit.operators.storage.graph_store.graph_documents import KeywordEmbedder

        keywords = KEYWORDS
        mentions = {"a": range(1, 11), "b": range(2, 12), "c": range(3, 13)}

        def groups(graph, visible):
            revisions = {doc: rows.document["source_revision"] for doc, rows in graph.store.read_documents().items()}
            grant = SetGrant(
                set_id="s",
                acl_state="unprotected",
                documents={doc: revisions[doc] for doc in visible if doc in revisions},
            )
            return sorted(
                sorted(group) for group in graph.store.project_evidence(caller="x", grants=[grant]).entity_groups
            )

        full = Graph(store=make_store(None), embedder=KeywordEmbedder(keywords))
        full.publish(*(acme_row(name, *mentions[name]) for name in "abc"))
        without = Graph(store=make_store(None), embedder=KeywordEmbedder(keywords))
        without.publish(acme_row("a", *mentions["a"]), acme_row("c", *mentions["c"]))

        assert groups(full, "abc") == [[("a", "e1"), ("b", "e1"), ("c", "e1")]]
        # Denied, revoked or unknown access to the bridge, and deleting it, all leave the endpoints apart.
        assert groups(full, "ac") == groups(without, "ac") == [[("a", "e1")], [("c", "e1")]]
        full.publisher.delete(document_id="b")
        assert groups(full, "abc") == groups(without, "abc")

    def test_a_conflicting_alias_is_not_projected(self, make_graph):
        graph = make_graph()
        graph.publish(
            document_row(
                "d1",
                allowed_users=None,
                entities=[
                    entity("d1", "e1", "Acme Corporation", "Acme Corporation (Acme)"),
                    entity("d1", "e2", "Acme Capital", "Acme Capital (Acme)"),
                    entity("d1", "e3", "Beta Holdings", "Beta Holdings (Beta)"),
                ],
                aliases=[
                    alias("d1", "e1", "Acme", "Acme Corporation", "Acme Corporation (Acme)"),
                    alias("d1", "e2", "Acme", "Acme Capital", "Acme Capital (Acme)"),
                    alias("d1", "e3", "Beta", "Beta Holdings", "Beta Holdings (Beta)"),
                ],
            )
        )
        revision = graph.store.read_documents()["d1"].document["source_revision"]

        projection = graph.store.project_evidence(
            caller="x", grants=[SetGrant(set_id="s", acl_state="unprotected", documents={"d1": revision})]
        )

        assert [item["short_name"] for item in projection.aliases] == ["Beta"]
