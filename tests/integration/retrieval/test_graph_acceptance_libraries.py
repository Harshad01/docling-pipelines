# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Libraries whose document sets name different graph connections, each set written by its own flow.

The alpha set lives in one database, the beta set in another. Both databases use the same namespace on purpose:
a reader that picked its database by namespace, or fell back to ``default`` for a label it does not know,
would show the wrong documents instead of failing. The file variant uses two DuckDB files, the Neo4j variant two
servers.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from docpipe.core.operators.document_sets.document_set_operator import DocumentSetOperator
from docpipe.core.operators.operator_registry import get_docpipe_operators
from docpipe.core.operators.storage.graph_store_operator import GraphStoreOperator
from docpipe.core.retrieval.domain.agent_run import AgentRunRequest, AgentRunStatus
from tests.integration.retrieval.acceptance_corpus import World, fact_ids, source_documents
from tests.integration.retrieval.conftest import graph_target, new_namespace
from tests.integration.retrieval.graph_world import CALLER, GraphTarget, Session, agent_runner
from tests.unit.core.retrieval.agent.fake_llm import ScriptedLLM, asks, call, says

ALPHA_DOCUMENT = "open-1"
BETA_DOCUMENT = "prot-ok"
OPERATOR_NAMES = {
    "acl_operator",
    "branching",
    "chunker",
    "doc_id_hash",
    "doc_quality",
    "document_classifier",
    "document_set",
    "ededup",
    "embeddings",
    "entity_curation",
    "entity_store",
    "extract_operator",
    "graph_store",
    "ingest_source",
    "keyword_count",
    "lang_detect",
    "merge",
    "ml_enrichment",
    "noop",
    "pii_and_hap_extract_redact",
    "readability",
    "redaction",
    "sql_filter",
    "storage_output",
    "vectordb",
}


@dataclass
class TwoDatabases:
    """The alpha world (open set) and the beta world (protected set), one database each, one document-set store."""

    alpha: World
    beta: World

    @staticmethod
    def server_map(*, mapped: dict[str, GraphTarget]) -> dict[str, dict[str, dict]]:
        stores: dict[str, dict[str, dict]] = {}
        for connection, target in mapped.items():
            stores.setdefault(target.backend, {})[connection] = target.reader
        return stores

    @property
    def both_mapped(self) -> dict[str, dict[str, dict]]:
        return self.server_map(mapped={"alpha": self.alpha.target, "beta": self.beta.target})

    def library(self, *connections: str) -> str:
        """A library over the alpha set, the beta set or both."""
        sets = {"alpha": self.alpha.set_ids["open"], "beta": self.beta.set_ids["protected"]}
        name = f"library {len(self.alpha.read.libraries.list_libraries())} {'_'.join(connections)}"
        return self.alpha.read.library_of(name, *(sets[connection] for connection in connections))

    def stored_chunk(self, *, document_id: str, sequence: int) -> dict:
        """The chunk as the document set of the document stores it."""
        world, kind = (self.alpha, "open") if document_id == ALPHA_DOCUMENT else (self.beta, "protected")
        return world.read.attachment_chunk(
            document_set_id=world.set_ids[kind], document_id=document_id, sequence=sequence
        )


@pytest.fixture
def databases(backend: str, data_root: Path) -> Iterator[TwoDatabases]:
    namespace = new_namespace()
    with (
        graph_target(backend=backend, root=data_root, namespace=namespace) as first,
        graph_target(backend=backend, root=data_root, namespace=namespace, other=True) as second,
    ):
        alpha = World.build(root=data_root, target=first, connection="alpha", kinds=("open",))
        beta = World.build(root=data_root, target=second, connection="beta", kinds=("protected",), read=alpha.read)
        yield TwoDatabases(alpha=alpha, beta=beta)


@pytest.fixture
def open_session(databases: TwoDatabases) -> Iterator[Callable[..., Session]]:
    sessions: list[Session] = []

    def open_one(*connections: str, graph_stores: dict | None = None) -> Session:
        session = Session(
            read=databases.alpha.read,
            library_id=databases.library(*connections),
            graph_stores=databases.both_mapped if graph_stores is None else graph_stores,
        )
        sessions.append(session)
        return session

    yield open_one
    for session in sessions:
        session.close()


class TwoHandleLLM(ScriptedLLM):
    """Replaces GRAPH_0 and GRAPH_1 in the scripted arguments with the handles ``describe_library`` listed."""

    def chat_with_tools(self, *, messages, tools, **kwargs):
        reply = super().chat_with_tools(messages=messages, tools=tools, **kwargs)
        handles = list(dict.fromkeys(re.findall(r'\\"?"?graph_id\\?"?: \\?"(graph-[0-9a-f]+)', json.dumps(messages))))
        if not reply.tool_calls or not handles:
            return reply
        calls = []
        for tool_call in reply.tool_calls:
            arguments = tool_call.arguments
            for position, handle in enumerate(handles):
                arguments = arguments.replace(f"GRAPH_{position}", handle)
            calls.append(type(tool_call)(id=tool_call.id, name=tool_call.name, arguments=arguments))
        return type(reply)(
            content=reply.content,
            tool_calls=tuple(calls),
            input_tokens=reply.input_tokens,
            output_tokens=reply.output_tokens,
        )


def facts_of_both_documents(*, answer: str) -> TwoHandleLLM:
    """Describe the library, then ask both handles for both documents; only the right handle can answer each."""
    calls = [
        call(
            "get_facts",
            arguments={"graph_id": f"GRAPH_{handle}", "document_id": document},
            call_id=f"{document}-{handle}",
        )
        for document in (ALPHA_DOCUMENT, BETA_DOCUMENT)
        for handle in (0, 1)
    ]
    return TwoHandleLLM(asks(call("describe_library", call_id="1")), asks(*calls), says(answer))


def run_agent(*, databases: TwoDatabases, llm: ScriptedLLM, library_id: str, graph_stores: dict):
    runner = agent_runner(read=databases.alpha.read, graph_stores=graph_stores, llm=llm)
    request = AgentRunRequest(owner=CALLER, document_library_id=library_id, query="Who deals with Northwind?", limit=2)
    return asyncio.run(runner(request))


def northwind_sources(session: Session) -> list[frozenset[str]]:
    """The documents each handle of the session names for Northwind, sorted so the handle order does not matter."""
    found = [
        frozenset(source_documents(session.call("find_entities", graph=handle, name="Northwind Ltd").items))
        for handle in range(len(session.graph_ids))
    ]
    return sorted(found, key=sorted)


class TestEachConnectionAnswersFromItsOwnDatabase:
    def test_a_library_over_the_alpha_set_reads_only_the_alpha_database(self, databases, open_session):
        session = open_session("alpha")

        assert len(session.graph_ids) == 1
        assert source_documents(session.call("find_entities", name="Acme Corp").items) == {ALPHA_DOCUMENT}
        assert not session.call("find_entities", name="Harbor Logistics").items
        assert northwind_sources(session) == [frozenset({ALPHA_DOCUMENT})]
        assert fact_ids(session.call("get_facts", document_id=ALPHA_DOCUMENT).items) == {"open-fact"}

    def test_a_library_over_the_beta_set_reads_only_the_beta_database(self, databases, open_session):
        session = open_session("beta")

        assert len(session.graph_ids) == 1
        assert source_documents(session.call("find_entities", name="Harbor Logistics").items) == {BETA_DOCUMENT}
        assert not session.call("find_entities", name="Acme Corp").items
        assert northwind_sources(session) == [frozenset({BETA_DOCUMENT})]
        assert fact_ids(session.call("get_facts", document_id=BETA_DOCUMENT).items) == {"ok-fact", "ok-fact-2"}

    def test_a_library_over_both_sets_has_one_handle_per_database_and_never_mixes_them(self, databases, open_session):
        session = open_session("alpha", "beta")

        assert len(session.graph_ids) == 2
        assert northwind_sources(session) == [frozenset({ALPHA_DOCUMENT}), frozenset({BETA_DOCUMENT})]
        assert session.initialization.reasons == ()
        owners = {
            handle: source_documents(session.call("find_entities", graph=handle, name="Acme Corp").items)
            for handle in range(2)
        }
        assert sorted(owners.values(), key=sorted) == [set(), {ALPHA_DOCUMENT}]

    def test_the_caller_still_needs_access_to_the_document_in_the_second_database(self, databases, open_session):
        session = open_session("alpha", "beta")
        denied = [
            session.call("get_facts", graph=handle, document_id="prot-denied")
            for handle in range(len(session.graph_ids))
        ]

        assert [(list(result.items), result.reasons) for result in denied] == [([], ("unavailable",))] * 2


class TestUnmappedConnection:
    """``beta`` is not mapped on the server, while ``default`` points at the very database that holds it."""

    @staticmethod
    def beta_unmapped(databases: TwoDatabases) -> dict[str, dict[str, dict]]:
        return databases.server_map(mapped={"alpha": databases.alpha.target, "default": databases.beta.target})

    def test_an_unmapped_label_gets_no_handle_although_default_points_at_its_database(self, databases, open_session):
        session = open_session("beta", graph_stores=self.beta_unmapped(databases))

        assert session.graph_ids == []
        assert session.initialization.reasons == ("unavailable",)

    def test_a_library_with_a_mapped_and_an_unmapped_label_answers_only_from_the_mapped_one(
        self, databases, open_session
    ):
        session = open_session("alpha", "beta", graph_stores=self.beta_unmapped(databases))

        assert len(session.graph_ids) == 1
        assert session.initialization.reasons == ("unavailable",)
        assert northwind_sources(session) == [frozenset({ALPHA_DOCUMENT})]
        assert not session.call("find_entities", name="Harbor Logistics").items
        assert not session.call("get_facts", document_id=BETA_DOCUMENT).items
        assert session.final()[1].document_ids == {ALPHA_DOCUMENT}

    def test_a_run_reports_partial_unavailable_coverage_and_delivers_only_the_mapped_evidence(self, databases):
        llm = facts_of_both_documents(answer="Acme supplies Northwind [doc:open-1] [chunk:open-1:0].")

        result = run_agent(
            databases=databases,
            llm=llm,
            library_id=databases.library("alpha", "beta"),
            graph_stores=self.beta_unmapped(databases),
        )

        assert result.graph_coverage["incomplete"] is True
        assert "unavailable" in result.graph_coverage["reasons"]
        assert {fact["fact_id"] for fact in result.graph_evidence} == {"open-fact"}
        assert BETA_DOCUMENT not in json.dumps(result.graph_evidence)
        assert result.status == AgentRunStatus.PARTIAL

    def test_a_run_over_only_the_unmapped_label_has_no_graph_evidence_and_says_why(self, databases):
        result = run_agent(
            databases=databases,
            llm=TwoHandleLLM(asks(call("describe_library")), says("I could not read the graph.")),
            library_id=databases.library("beta"),
            graph_stores=self.beta_unmapped(databases),
        )

        assert result.graph_evidence == []
        assert result.graph_coverage["incomplete"] is True
        assert "unavailable" in result.graph_coverage["reasons"]
        assert result.status == AgentRunStatus.PARTIAL


class TestExactSourceCitations:
    def test_every_evidence_entry_is_the_stored_chunk_of_its_own_database(self, databases, open_session):
        session = open_session("alpha", "beta")
        facts = [
            fact
            for handle in range(2)
            for document in (ALPHA_DOCUMENT, BETA_DOCUMENT)
            for fact in session.call("get_facts", graph=handle, document_id=document).items
        ]
        evidence = [entry for fact in facts for entry in fact["evidence"]]

        assert {fact["fact_id"] for fact in facts} == {"open-fact", "ok-fact", "ok-fact-2"}
        for entry in evidence:
            stored = databases.stored_chunk(document_id=entry["document_id"], sequence=entry["chunk_sequence_number"])
            assert entry["source_text"] == stored["chunk"]
            assert entry["pages"] == [page["page_no"] for page in stored["structure"]["pages"]]
            assert entry["source_text"][entry["quote_start"] : entry["quote_end"]] == entry["quote"]
        _, citations = session.final()
        assert citations.document_ids == {ALPHA_DOCUMENT, BETA_DOCUMENT}
        assert {(entry["document_id"], entry["chunk_sequence_number"]) for entry in evidence} <= citations.chunks

    def test_a_run_over_both_databases_cites_each_fact_to_its_own_source(self, databases):
        answer = (
            "Acme supplies Northwind [doc:open-1] [chunk:open-1:0]; "
            "Northwind ships through Harbor [doc:prot-ok] [chunk:prot-ok:0]."
        )

        result = run_agent(
            databases=databases,
            llm=facts_of_both_documents(answer=answer),
            library_id=databases.library("alpha", "beta"),
            graph_stores=databases.both_mapped,
        )

        assert "[doc:open-1] [chunk:open-1:0]" in result.generated_text
        assert "[doc:prot-ok] [chunk:prot-ok:0]" in result.generated_text
        assert {fact["fact_id"] for fact in result.graph_evidence} == {"open-fact", "ok-fact", "ok-fact-2"}
        for fact in result.graph_evidence:
            for entry in fact["evidence"]:
                stored = databases.stored_chunk(
                    document_id=entry["document_id"], sequence=entry["chunk_sequence_number"]
                )
                assert entry["source_text"] == stored["chunk"]


class TestOperatorAndFlowContractsUnchanged:
    def test_the_registry_holds_exactly_the_known_operators(self):
        assert {operator.short_name for operator in get_docpipe_operators()} == OPERATOR_NAMES

    def test_the_writer_operators_keep_their_flow_parameters(self):
        graph_store = GraphStoreOperator.get_metadata()
        document_set = DocumentSetOperator.get_metadata()

        assert set(graph_store["attributes"]) == {
            "connection",
            "embedding_model",
            "embedding_provider",
            "embedding_provider_config",
            "merge_above",
            "namespace",
            "provider",
            "provider_config",
        }
        assert {name for name, spec in graph_store["attributes"].items() if spec.get("required")} == {
            "namespace",
            "provider_config",
        }
        assert set(document_set["attributes"]) == {
            "data_backend",
            "database_path",
            "description",
            "document_set_id",
            "document_set_name",
            "metadata",
        }
        assert {name for name, spec in document_set["attributes"].items() if spec.get("required")} == {
            "document_set_name"
        }
