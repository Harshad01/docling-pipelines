# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the server wiring of the interim retrieval agent."""

from unittest.mock import MagicMock

import pytest

from docpipe.api import retrieval_agent_wiring
from docpipe.api.auth.dependencies import LOCAL_PRINCIPAL_USERNAME
from docpipe.core.assets.derivatives.application.services.derivative_query_service import DerivativeQueryService
from docpipe.core.assets.document_sets.adapters.duckdb.source_reader import DuckDBSourceReader
from docpipe.core.retrieval.application.agent_host_settings import RetrievalAgentSettings
from docpipe.core.retrieval.factories.retrieval_agent_factory import RetrievalAgentFactory
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader


@pytest.fixture(autouse=True)
def _config():
    DocpipeConfigLoader.reset()
    yield
    DocpipeConfigLoader.reset()


def test_the_agent_is_off_with_the_default_configuration():
    DocpipeConfigLoader._config = {}

    assert retrieval_agent_wiring.build_retrieval_agent_run() is None


def test_the_factory_gets_the_reserved_local_principal_and_a_lazy_resolver(monkeypatch):
    create = MagicMock(return_value="callback")
    monkeypatch.setattr(RetrievalAgentFactory, "create", create)

    assert retrieval_agent_wiring.build_retrieval_agent_run() == "callback"

    arguments = create.call_args.kwargs
    assert arguments["reserved_principals"] == frozenset({LOCAL_PRINCIPAL_USERNAME})
    assert arguments["resolver_factory"] is retrieval_agent_wiring._derivative_resolver


def test_the_resolver_is_built_over_the_cached_asset_repositories(monkeypatch):
    for getter in (
        "get_document_set_repository",
        "get_document_set_data_store",
        "get_document_set_attachment_repository",
        "get_document_library_repository",
    ):
        monkeypatch.setattr(retrieval_agent_wiring, getter, MagicMock())

    assert isinstance(retrieval_agent_wiring._derivative_resolver(), DerivativeQueryService)


class TestArmSelection:
    @pytest.fixture(autouse=True)
    def _reader(self, monkeypatch):
        monkeypatch.setattr(retrieval_agent_wiring, "_source_reader", MagicMock(return_value="reader"))

    @staticmethod
    def _configure(*, agent: dict) -> None:
        DocpipeConfigLoader._config = {"retrieval": {"enabled": True, "agent": {"enabled": True, **agent}}}

    def test_the_baseline_arm_passes_no_extension(self, monkeypatch):
        create = MagicMock(return_value="callback")
        monkeypatch.setattr(RetrievalAgentFactory, "create", create)
        self._configure(agent={})

        retrieval_agent_wiring.build_retrieval_agent_run()

        assert create.call_args.kwargs["extension"] is None
        assert create.call_args.kwargs["source_reader"] == "reader"

    def test_another_document_set_store_starts_the_baseline_without_a_reader(self, monkeypatch):
        create = MagicMock(return_value="callback")
        monkeypatch.setattr(RetrievalAgentFactory, "create", create)
        monkeypatch.setattr(retrieval_agent_wiring, "_source_reader", MagicMock(return_value=None))
        self._configure(agent={})

        assert retrieval_agent_wiring.build_retrieval_agent_run() == "callback"
        assert create.call_args.kwargs["source_reader"] is None

    def test_a_failing_reader_only_costs_the_baseline_its_table_tools(self, monkeypatch, caplog):
        create = MagicMock(return_value="callback")
        monkeypatch.setattr(RetrievalAgentFactory, "create", create)
        monkeypatch.setattr(retrieval_agent_wiring, "_source_reader", MagicMock(side_effect=OSError("/secret/path")))
        self._configure(agent={})

        assert retrieval_agent_wiring.build_retrieval_agent_run() == "callback"
        assert create.call_args.kwargs["source_reader"] is None
        assert "OSError" in caplog.text and "/secret/path" not in caplog.text

    def test_another_document_set_store_keeps_the_graph_arm_off(self, monkeypatch):
        monkeypatch.setattr(retrieval_agent_wiring, "_source_reader", MagicMock(return_value=None))
        self._configure(agent={"graph_tools": True})

        assert retrieval_agent_wiring.build_retrieval_agent_run() is None

    def test_the_graph_arm_passes_the_graph_extension(self, monkeypatch):
        create = MagicMock(return_value="callback")
        monkeypatch.setattr(RetrievalAgentFactory, "create", create)
        built = MagicMock(return_value="extension")
        monkeypatch.setattr(retrieval_agent_wiring, "_graph_extension", built)
        self._configure(agent={"graph_tools": True})

        assert retrieval_agent_wiring.build_retrieval_agent_run() == "callback"

        assert create.call_args.kwargs["extension"] == "extension"
        assert built.call_args.kwargs["source_reader"] == create.call_args.kwargs["source_reader"] == "reader"
        assert built.call_args.kwargs["reserved_principals"] == frozenset({LOCAL_PRINCIPAL_USERNAME})

    def test_a_graph_arm_that_cannot_be_built_keeps_the_agent_off_and_logs_no_detail(self, monkeypatch, caplog):
        create = MagicMock()
        monkeypatch.setattr(RetrievalAgentFactory, "create", create)
        monkeypatch.setattr(
            retrieval_agent_wiring, "_graph_extension", MagicMock(side_effect=ValueError("password=hunter2"))
        )
        self._configure(agent={"graph_tools": True})

        assert retrieval_agent_wiring.build_retrieval_agent_run() is None

        create.assert_not_called()
        assert "ValueError" in caplog.text
        assert "hunter2" not in caplog.text

    def test_the_graph_extension_is_composed_from_the_config_blocks_and_the_duckdb_store(self, monkeypatch):
        DocpipeConfigLoader._config = {
            "retrieval": {"graph_stores": {"file": {"default": {"storage_path": "/data/g.duckdb"}}}}
        }
        monkeypatch.setattr(retrieval_agent_wiring, "_derivative_resolver", MagicMock())
        settings = RetrievalAgentSettings.load()

        extension = retrieval_agent_wiring._graph_extension(
            settings=settings,
            reserved_principals=frozenset({LOCAL_PRINCIPAL_USERNAME}),
            source_reader=MagicMock(),
        )

        assert callable(extension.start_run)


@pytest.mark.parametrize(("adapter", "expected"), [("postgres", type(None)), ("duckdb", DuckDBSourceReader)])
def test_only_a_duckdb_document_set_store_has_a_source_reader(monkeypatch, tmp_path, adapter, expected):
    config = {"storage_adapter": adapter, "database_path": str(tmp_path / "sets.duckdb")}
    monkeypatch.setattr(
        retrieval_agent_wiring.AssetRepositoryFactory, "get_repository_config", MagicMock(return_value=("sets", config))
    )
    monkeypatch.setattr(retrieval_agent_wiring, "get_document_set_attachment_repository", MagicMock())

    assert type(retrieval_agent_wiring._source_reader()) is expected
