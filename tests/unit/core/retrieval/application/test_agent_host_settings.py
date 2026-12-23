# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the retrieval agent host settings."""

import pytest

from docpipe.core.retrieval.application.agent_host_settings import AgentLimits, RetrievalAgentSettings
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


class TestRunLimits:
    def test_a_run_may_spend_the_documented_defaults(self):
        limits = load_with(config={"retrieval": {"enabled": True, "agent": {"enabled": True}}}).limits

        assert limits == AgentLimits(
            max_llm_calls=16,
            max_tool_calls=24,
            max_elapsed_ms=120_000,
            max_tool_result_chars=8_000,
            max_synthesis_chars=30_000,
            synthesis_reserve_ms=15_000,
        )

    def test_each_budget_is_read_from_the_agent_block(self):
        agent = {
            "enabled": True,
            "max_llm_calls": 3,
            "max_tool_calls": 4,
            "max_elapsed_ms": 5_000,
            "max_tool_result_chars": 600,
            "max_synthesis_chars": 900,
            "synthesis_reserve_ms": 700,
        }

        limits = load_with(config={"retrieval": {"enabled": True, "agent": agent}}).limits

        assert limits == AgentLimits(3, 4, 5_000, 600, 900, 700)

    @pytest.mark.parametrize("key", list(AgentLimits.__dataclass_fields__))
    def test_a_budget_that_is_not_a_positive_integer_is_refused(self, key):
        with pytest.raises(ValueError):
            load_with(config={"retrieval": {"enabled": True, "agent": {"enabled": True, key: 0}}})

    @pytest.mark.parametrize("reserve", [5_000, 6_000])
    def test_a_reserve_that_leaves_no_time_to_explore_is_refused_with_a_clear_error(self, reserve):
        with pytest.raises(ValueError, match="synthesis_reserve_ms must be smaller than max_elapsed_ms"):
            AgentLimits(max_elapsed_ms=5_000, synthesis_reserve_ms=reserve)

    def test_the_same_check_applies_to_configured_budgets(self):
        agent = {"enabled": True, "max_elapsed_ms": 10_000}

        with pytest.raises(ValueError, match="synthesis_reserve_ms must be smaller than max_elapsed_ms"):
            load_with(config={"retrieval": {"enabled": True, "agent": agent}})


@pytest.mark.parametrize(
    ("agent", "expected"),
    [
        ({"enabled": True}, False),
        ({"enabled": True, "graph_tools": False}, False),
        ({"enabled": True, "graph_tools": "true"}, False),
        ({"enabled": True, "graph_tools": 1}, False),
        ({"enabled": True, "graph_tools": True}, True),
    ],
)
def test_the_graph_arm_is_on_only_for_an_explicit_true(agent, expected):
    settings = load_with(config={"retrieval": {"enabled": True, "agent": agent}})

    assert settings.graph_tools is expected
