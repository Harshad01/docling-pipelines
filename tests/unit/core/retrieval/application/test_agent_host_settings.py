# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the retrieval agent host settings."""

import pytest

from docpipe.core.retrieval.application.agent_host_settings import RetrievalAgentSettings
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader


def load_with(*, config: dict) -> RetrievalAgentSettings:
    DocpipeConfigLoader._config = config
    return RetrievalAgentSettings.load()


@pytest.fixture(autouse=True)
def _restore_config():
    DocpipeConfigLoader.reset()
    yield
    DocpipeConfigLoader.reset()


def test_agent_is_disabled_and_limits_are_defaults_without_a_retrieval_block():
    settings = load_with(config={})

    assert settings == RetrievalAgentSettings(
        enabled=False, default_limit=10, max_pending_jobs=100, max_concurrent_runs=4
    )


@pytest.mark.parametrize(
    "retrieval",
    [
        {"enabled": True},
        {"enabled": True, "agent": {"enabled": False}},
        {"agent": {"enabled": True}},
        {"enabled": False, "agent": {"enabled": True}},
        True,
        "on",
        100,
        [1, 2],
        {"enabled": True, "agent": True},
        {"enabled": True, "agent": "on"},
        {"enabled": True, "agent": 123},
        {"enabled": True, "agent": [1]},
        {"enabled": True, "agent": {"enabled": True}, "async_queue": 100},
        {"enabled": True, "agent": {"enabled": True}, "async_queue": "bad"},
        {"enabled": True, "agent": {"enabled": True}, "async_queue": [1]},
    ],
)
def test_agent_is_disabled_and_never_crashes_on_malformed_non_dict_config(retrieval):
    settings = load_with(config={"retrieval": retrieval})
    assert settings.enabled is False
    assert settings.default_limit == 10
    assert settings.max_pending_jobs == 100
    assert settings.max_concurrent_runs == 4


def test_agent_is_enabled_when_both_switches_are_true():
    assert load_with(config={"retrieval": {"enabled": True, "agent": {"enabled": True}}}).enabled is True


def test_limits_are_read_from_the_retrieval_block():
    settings = load_with(
        config={
            "retrieval": {
                "enabled": True,
                "default_limit": 25,
                "async_queue": {"max_depth": 7},
                "agent": {"enabled": True, "max_concurrent_runs": 2},
            }
        }
    )

    assert settings == RetrievalAgentSettings(enabled=True, default_limit=25, max_pending_jobs=7, max_concurrent_runs=2)


@pytest.mark.parametrize("bad_value", [0, -1, "3", 2.5, True])
@pytest.mark.parametrize(
    "block",
    [
        lambda value: {"default_limit": value},
        lambda value: {"async_queue": {"max_depth": value}},
        lambda value: {"agent": {"max_concurrent_runs": value}},
    ],
)
def test_a_limit_that_is_not_a_positive_integer_is_rejected(block, bad_value):
    with pytest.raises(ValueError, match="positive integer"):
        load_with(config={"retrieval": block(bad_value)})
