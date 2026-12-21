# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""A run that reads a library while its sets, access and documents change underneath it.

Every test builds its own graph through the real writers, so it may change it: remove a set, revoke a reader,
replace or delete a document, let a graph refresh fail. What a run was shown before the change must not survive
into the next call or the final evidence, and what is still open or authorised must stay citable.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Iterator
from functools import partial

import pytest

from docpipe.core.retrieval.domain.agent_run import AgentRunRequest, AgentRunStatus
from tests.integration.retrieval.acceptance_corpus import (
    DENIED_DOC,
    NORTHWIND,
    World,
    fact_ids,
    path_facts,
    source_documents,
)
from tests.integration.retrieval.graph_world import CALLER, STRANGER, Claim, Party, Session, Source, agent_runner
from tests.unit.core.retrieval.agent.fake_llm import asks, call, says
from tests.unit.core.retrieval.agent.test_graph_arm_run import HandleAwareLLM

GENERIC = ("unavailable",)
REPLACEMENT = Source(
    doc_id="prot-ok",
    paragraphs=(
        "Northwind Ltd ships goods through Harbor Logistics each month.",
        "Northwind Ltd now leases a warehouse from Pier Holdings yearly.",
    ),
    parties=(NORTHWIND, Party("harbor", "Harbor Logistics"), Party("pier", "Pier Holdings")),
    claims=(
        Claim(
            "ok-fact",
            "Northwind Ltd ships goods through Harbor Logistics each month.",
            roles=(("shipper", "nw"), ("carrier", "harbor")),
        ),
        Claim(
            "ok-fact-3",
            "Northwind Ltd now leases a warehouse from Pier Holdings yearly.",
            roles=(("lessee", "nw"), ("lessor", "pier")),
        ),
    ),
    users=(CALLER,),
)


@pytest.fixture
def world(build_world: Callable[..., World]) -> World:
    return build_world("open", "protected")


@pytest.fixture
def open_session(world: World) -> Iterator[Callable[..., Session]]:
    sessions: list[Session] = []

    def open_one(*kinds: str) -> Session:
        session = Session(
            read=world.read,
            library_id=world.library(*(kinds or ("open", "protected"))),
            graph_stores=world.graph_stores,
        )
        assert session.graph_ids, session.initialization.reasons
        sessions.append(session)
        return session

    yield open_one
    for session in sessions:
        session.close()


def entity_id(*, session: Session, name: str) -> str:
    (item,) = session.call("find_entities", name=name).items
    return item["entity_id"]


class TestMembershipChange:
    def test_a_set_removed_from_the_library_between_calls_supplies_nothing_afterwards(self, world, open_session):
        session = open_session()
        northwind = entity_id(session=session, name="Northwind Ltd")
        assert fact_ids(session.call("expand_entity", entity_id=northwind).items) == {
            "open-fact",
            "ok-fact",
            "ok-fact-2",
        }
        library = session.library_id

        world.read.libraries.remove_document_set(library_id=library, document_set_id=world.set_ids["protected"])

        assert fact_ids(session.call("expand_entity", entity_id=northwind).items) == {"open-fact"}
        assert not session.call("get_facts", document_id="prot-ok").items
        checked, citations = session.final()
        assert {fact for _, fact in checked.surviving} == {"open-fact"}
        assert {fact for _, fact in checked.lost} == {"ok-fact", "ok-fact-2"}
        assert citations.document_ids == {"open-1"}

    def test_removing_the_only_set_closes_the_target(self, world, open_session):
        session = open_session("protected")
        assert session.call("get_facts", document_id="prot-ok").items

        world.read.libraries.remove_document_set(
            library_id=session.library_id, document_set_id=world.set_ids["protected"]
        )

        result = session.call("get_facts", document_id="prot-ok")
        assert (list(result.items), result.reasons) == ([], GENERIC)
        assert session.final()[1].document_ids == set()


class TestAccessChange:
    def test_a_reader_removed_from_a_document_between_calls_loses_its_facts_and_paths(self, world, open_session):
        session = open_session()
        acme, harbor = entity_id(session=session, name="Acme Corp"), entity_id(session=session, name="Harbor Logistics")
        before = session.call("find_path", start_entity_id=acme, end_entity_id=harbor)
        assert path_facts(before.items) == {("open-fact", "ok-fact")}

        world.read.set_allowed_users(
            document_set_id=world.set_ids["protected"], document_id="prot-ok", users=[STRANGER]
        )

        after = session.call("find_path", start_entity_id=acme, end_entity_id=harbor)
        assert not after.items
        assert not session.call("get_facts", document_id="prot-ok").items
        checked, citations = session.final()
        assert {fact for _, fact in checked.surviving} == {"open-fact"}
        assert "ok-fact" in {fact for _, fact in checked.lost}
        assert "prot-ok" not in citations.document_ids

    def test_a_reader_added_to_a_document_between_calls_sees_it_on_the_next_call(self, world, open_session):
        session = open_session()
        northwind = entity_id(session=session, name="Northwind Ltd")
        assert "denied-fact" not in fact_ids(session.call("expand_entity", entity_id=northwind).items)

        world.read.set_allowed_users(
            document_set_id=world.set_ids["protected"], document_id="prot-denied", users=[CALLER]
        )

        granted = session.call("get_facts", document_id="prot-denied")
        assert fact_ids(granted.items) == {"denied-fact"}
        assert source_documents(session.call("find_entities", name="Northwind Ltd").items) >= {"prot-denied"}

    def test_a_set_whose_acl_state_becomes_unknown_between_calls_contributes_nothing_afterwards(
        self, world, open_session
    ):
        session = open_session()
        assert session.call("get_facts", document_id="prot-ok").items

        world.read.set_acl_flag(document_set_id=world.set_ids["protected"], flag=None)

        assert not session.call("get_facts", document_id="prot-ok").items
        assert session.final()[1].document_ids == set()


class TestReplacement:
    def test_a_replaced_document_supplies_its_new_revision_and_none_of_the_old(self, world, open_session):
        session = open_session()
        assert fact_ids(session.call("get_facts", document_id="prot-ok").items) == {"ok-fact", "ok-fact-2"}
        assert session.call("find_entities", name="Dockside Ltd").items

        with session.graph_writes_allowed():
            world.rewrite("protected", REPLACEMENT, DENIED_DOC)

        assert fact_ids(session.call("get_facts", document_id="prot-ok").items) == {"ok-fact", "ok-fact-3"}
        assert not session.call("find_entities", name="Dockside Ltd").items
        assert session.call("find_entities", name="Pier Holdings").items
        checked, _ = session.final()
        assert "ok-fact-2" not in {fact for _, fact in checked.surviving}
        assert "ok-fact-3" in {fact for _, fact in checked.surviving}

    def test_a_failed_graph_refresh_leaves_stale_evidence_that_no_tool_returns_or_cites(self, world, open_session):
        session = open_session()
        northwind = entity_id(session=session, name="Northwind Ltd")
        assert "ok-fact" in fact_ids(session.call("expand_entity", entity_id=northwind).items)

        with session.graph_writes_allowed():
            world.rewrite("protected", REPLACEMENT, DENIED_DOC, graph_fails_for=["prot-ok"])

        stale = session.call("get_facts", document_id="prot-ok")
        assert not stale.items
        assert stale.reasons
        assert not session.call(
            "get_chunk_context", chunks=[{"document_id": "prot-ok", "chunk_sequence_number": 0}]
        ).items
        assert not session.call("find_entities", name="Dockside Ltd").items
        assert not session.call("find_entities", name="Pier Holdings").items
        assert "prot-ok" not in source_documents(session.call("find_entities", name="Northwind Ltd").items)
        checked, citations = session.final()
        assert not {"ok-fact", "ok-fact-2"} & {fact for _, fact in checked.surviving}
        assert "prot-ok" not in citations.document_ids

    def test_open_evidence_that_does_not_depend_on_the_stale_document_stays_citable(self, world, open_session):
        session = open_session()
        assert source_documents(session.call("find_entities", name="Acme Corp").items) == {"open-1"}
        session.call("get_facts", document_id="prot-ok")

        with session.graph_writes_allowed():
            world.rewrite("protected", REPLACEMENT, DENIED_DOC, graph_fails_for=["prot-ok"])

        assert source_documents(session.call("find_entities", name="Acme Corp").items) == {"open-1"}
        chunk = session.call("get_chunk_context", chunks=[{"document_id": "open-1", "chunk_sequence_number": 0}])
        assert [(item["document_id"], item["chunk_sequence_number"]) for item in chunk.items] == [("open-1", 0)]
        checked, citations = session.final()
        # Whether the open fact that shares the merged identity survives differs by backend; only the stale ones are pinned.
        assert {fact for _, fact in checked.surviving} <= {"open-fact"}
        assert {"ok-fact", "ok-fact-2"} <= {fact for _, fact in checked.lost}
        assert citations.document_ids == {"open-1"}
        assert ("open-1", 0) in citations.chunks


class TestDeletion:
    def test_a_document_deleted_from_its_set_supplies_nothing_although_the_graph_still_holds_it(
        self, world, open_session
    ):
        session = open_session()
        assert fact_ids(session.call("get_facts", document_id="open-1").items) == {"open-fact"}
        assert session.call("find_entities", name="Acme Corp").items

        world.read.delete_attachment_row(document_set_id=world.set_ids["open"], document_id="open-1")

        assert not session.call("get_facts", document_id="open-1").items
        assert not session.call("find_entities", name="Acme Corp").items
        assert source_documents(session.call("find_entities", name="Northwind Ltd").items) == {"prot-ok"}
        checked, citations = session.final()
        assert "open-fact" not in {fact for _, fact in checked.surviving}
        assert citations.document_ids <= {"prot-ok"}

    def test_a_document_deleted_from_the_graph_supplies_nothing_although_its_set_still_lists_it(
        self, world, open_session
    ):
        session = open_session()
        assert session.call("find_entities", name="Dockside Ltd").items

        with session.graph_writes_allowed():
            world.delete_from_graph("protected", document_id="prot-ok")

        assert not session.call("get_facts", document_id="prot-ok").items
        assert not session.call("find_entities", name="Dockside Ltd").items
        assert source_documents(session.call("find_entities", name="Northwind Ltd").items) == {"open-1"}
        assert session.final()[1].document_ids <= {"open-1"}


class TestHydration:
    def test_every_evidence_text_and_page_is_the_chunk_the_document_set_stores(self, world, open_session):
        session = open_session()
        facts = []
        for doc_id in ("open-1", "prot-ok"):
            facts += session.call("get_facts", document_id=doc_id).items
        chunks = session.call(
            "get_chunk_context",
            chunks=[{"document_id": doc, "chunk_sequence_number": n} for doc in ("open-1", "prot-ok") for n in (0, 1)],
        ).items
        evidence = [entry for fact in facts for entry in fact["evidence"]]
        evidence += [entry for chunk in chunks for fact in chunk["facts"] for entry in fact["evidence"]]
        assert evidence

        for entry in evidence:
            kind = "open" if entry["document_id"] == "open-1" else "protected"
            stored = world.read.attachment_chunk(
                document_set_id=world.set_ids[kind],
                document_id=entry["document_id"],
                sequence=entry["chunk_sequence_number"],
            )
            assert entry["source_text"] == stored["chunk"]
            assert entry["pages"] == [page["page_no"] for page in stored["structure"]["pages"]]
            assert entry["quote"] in entry["source_text"]
            assert entry["source_text"][entry["quote_start"] : entry["quote_end"]] == entry["quote"]

    def test_a_chunk_that_differs_from_the_graph_copy_is_withheld_and_the_rest_is_served(self, world, open_session):
        session = open_session()
        assert session.call("get_facts", document_id="prot-ok").items

        world.read.amend_chunk(
            document_set_id=world.set_ids["protected"], document_id="prot-ok", sequence=0, suffix=" (amended)"
        )

        withheld = session.call("get_facts", document_id="prot-ok")
        assert "ok-fact" not in fact_ids(withheld.items)
        # The file reader withholds every fact of this document here, so only the backend-neutral subset form holds.
        assert fact_ids(withheld.items) <= {"ok-fact-2"}
        assert not session.call(
            "get_chunk_context", chunks=[{"document_id": "prot-ok", "chunk_sequence_number": 0}]
        ).items
        checked, citations = session.final()
        assert ("prot-ok", 0) not in citations.chunks
        assert "ok-fact" not in {fact for _, fact in checked.surviving}


class TestAgentRun:
    @staticmethod
    def script(*, answer: str) -> HandleAwareLLM:
        """Describe the library, read the authorised and the denied document, then answer."""
        return HandleAwareLLM(
            asks(call("describe_library", call_id="1")),
            asks(call("get_facts", arguments={"graph_id": "GRAPH", "document_id": "prot-ok"}, call_id="2")),
            asks(call("get_facts", arguments={"graph_id": "GRAPH", "document_id": "prot-denied"}, call_id="3")),
            says(answer),
        )

    @staticmethod
    def run(*, world: World, llm: HandleAwareLLM, library_id: str):
        runner = agent_runner(read=world.read, graph_stores=world.graph_stores, llm=llm)
        request = AgentRunRequest(
            owner=CALLER, document_library_id=library_id, query="Who deals with Northwind?", limit=2
        )
        return asyncio.run(runner(request))

    def test_only_evidence_the_caller_may_read_is_cited_and_delivered(self, world):
        answer = (
            "Northwind ships through Harbor [doc:prot-ok] [chunk:prot-ok:0]; Obsidian Bank finances it "
            "[doc:prot-denied] [chunk:prot-denied:0]."
        )

        result = self.run(world=world, llm=self.script(answer=answer), library_id=world.library("open", "protected"))

        assert "[doc:prot-ok] [chunk:prot-ok:0]" in result.generated_text
        assert "prot-denied" not in result.generated_text
        assert result.status == AgentRunStatus.PARTIAL
        assert {fact["fact_id"] for fact in result.graph_evidence} == {"ok-fact", "ok-fact-2"}
        assert "Obsidian" not in json.dumps(result.graph_evidence)
        for fact in result.graph_evidence:
            for entry in fact["evidence"]:
                stored = world.read.attachment_chunk(
                    document_set_id=world.set_ids["protected"],
                    document_id=entry["document_id"],
                    sequence=entry["chunk_sequence_number"],
                )
                assert entry["source_text"] == stored["chunk"]

    def test_an_access_revoked_after_synthesis_discards_the_answer_and_its_evidence(self, world):
        llm = self.script(answer="Harbor ships for Northwind [doc:prot-ok] [chunk:prot-ok:0].")
        revoke = partial(
            world.read.set_allowed_users,
            document_set_id=world.set_ids["protected"],
            document_id="prot-ok",
            users=[STRANGER],
        )
        llm.on_call = lambda: revoke() if llm.calls == 4 else None

        result = self.run(world=world, llm=llm, library_id=world.library("open", "protected"))

        assert result.graph_evidence == []
        assert "Harbor ships for Northwind" not in result.generated_text
        assert "prot-ok" not in result.generated_text
        assert result.status == AgentRunStatus.PARTIAL
        assert "source_unavailable" in result.graph_coverage["reasons"]
