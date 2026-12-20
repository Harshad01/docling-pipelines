# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the server wiring of the interim retrieval agent."""

from unittest.mock import MagicMock

import pytest

from docpipe.api import retrieval_agent_wiring
from docpipe.api.auth.dependencies import LOCAL_PRINCIPAL_USERNAME
from docpipe.core.assets.derivatives.application.services.derivative_query_service import DerivativeQueryService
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
