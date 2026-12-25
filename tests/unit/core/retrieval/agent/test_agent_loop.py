# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the bounded agent loop, with a scripted model and fake tools. Nothing leaves the process."""

import asyncio
import json
import time

import pytest

from docpipe.core.ports.llm_tool_calling_port import ToolCall
from docpipe.core.retrieval.agent.agent_loop import AgentLoop
from docpipe.core.retrieval.agent.agent_tool import ToolOutcome
from tests.unit.core.retrieval.agent.fake_llm import (
    FakeTool,
    Gate,
    ScriptedLLM,
    asks,
    call,
    hit_item,
    limits,
    says,
)
from tests.unit.core.retrieval.fake_clock import FakeClock

REMINDER = "Use a tool."
SYNTHESIS = "Answer now."


def run_loop(llm, tools, *, clock=None, before_synthesis=None, started_at=None, **limit_overrides):
    loop = AgentLoop(llm=llm, limits=limits(**limit_overrides), clock=clock or FakeClock())
    return asyncio.run(
        loop.run(
            system_prompt="system",
            user_prompt="question?",
            tool_reminder=REMINDER,
            synthesis_prompt=SYNTHESIS,
            tools=[t.agent_tool for t in tools],
            before_synthesis=before_synthesis,
            started_at=started_at,
        )
    )


def tool_messages(request) -> list[dict]:
    return [message for message in request["messages"] if message["role"] == "tool"]


class TestAnswering:
    def test_a_tool_result_is_returned_to_the_model_under_the_same_call_id(self):
        search = FakeTool()
        llm = ScriptedLLM(
            asks(call("vector_search", call_id="c-1"), input_tokens=11, output_tokens=3), says("Found it.")
        )

        result = run_loop(llm, [search])

        (message,) = tool_messages(llm.requests[1])
        assert message["tool_call_id"] == "c-1"
        assert json.loads(message["content"])["items"] == [hit_item("d1")]
        assert (result.answer, result.budget.llm_calls, result.budget.tool_calls) == ("Found it.", 2, 1)
        assert (result.budget.input_tokens, result.budget.output_tokens) == (21, 8)
        assert [(step.step, step.tool, step.item_count, step.incomplete) for step in result.trace] == [
            (1, "vector_search", 1, False)
        ]
        assert [(record.tool, record.items) for record in result.records] == [("vector_search", [hit_item("d1")])]

    def test_the_first_request_carries_the_prompts_the_schemas_and_a_timeout(self):
        llm = ScriptedLLM(asks(call("vector_search")), says("Done."))

        run_loop(llm, [FakeTool(), FakeTool("describe_library")])

        request = llm.requests[0]
        assert [m["role"] for m in request["messages"]] == ["system", "user"]
        assert [t["function"]["name"] for t in request["tools"]] == ["vector_search", "describe_library"]
        assert 0 < request["kwargs"]["timeout"] <= 120

    def test_an_empty_reply_without_tool_calls_goes_to_the_final_answer_call(self):
        llm = ScriptedLLM(says(None), says("Final."))

        result = run_loop(llm, [FakeTool()])

        assert (result.answer, llm.calls, result.incomplete) == ("Final.", 2, True)
        assert llm.requests[1]["tools"] == []


class TestReplyBeforeAToolHasRun:
    @pytest.mark.parametrize("text", ["I'll look.\n<function=vector_search>\n</function>", "Yes, with 90 days notice."])
    def test_it_is_not_delivered_and_the_reminded_model_can_still_use_its_tools(self, text):
        llm = ScriptedLLM(says(text), asks(call("vector_search")), says("Found it."))

        result = run_loop(llm, [FakeTool()])

        assert llm.requests[1]["messages"][-1] == {"role": "user", "content": REMINDER}
        assert llm.requests[1]["tools"] == llm.requests[0]["tools"]
        assert (result.answer, result.budget.llm_calls, result.incomplete) == ("Found it.", 3, False)

    def test_a_model_that_ignores_the_reminder_gets_the_final_answer_call_and_ends_incomplete(self):
        llm = ScriptedLLM(says("A guess."), says("The same guess."), says("I found nothing."))

        result = run_loop(llm, [FakeTool()])

        assert llm.requests[2]["messages"][-1] == {"role": "user", "content": SYNTHESIS}
        assert llm.requests[2]["tools"] == []
        assert (result.answer, llm.calls, result.incomplete) == ("I found nothing.", 3, True)

    def test_the_reminder_does_not_take_the_model_call_of_the_final_answer(self):
        llm = ScriptedLLM(says("A guess."), says("I found nothing."))

        result = run_loop(llm, [FakeTool()], max_llm_calls=2)

        assert llm.requests[1]["tools"] == []
        assert [message["role"] for message in llm.requests[1]["messages"]] == ["system", "user", "assistant", "user"]
        assert llm.requests[1]["messages"][-1]["content"] == SYNTHESIS
        assert (result.answer, llm.calls, result.incomplete) == ("I found nothing.", 2, True)

    def test_no_reminder_is_sent_when_only_the_time_of_the_final_answer_is_left(self):
        clock = FakeClock()
        llm = ScriptedLLM(says("A guess."), says("I found nothing."))
        llm.on_call = lambda: clock.advance(seconds=100) if llm.calls == 1 else None

        result = run_loop(llm, [FakeTool()], clock=clock, max_elapsed_ms=120_000, synthesis_reserve_ms=30_000)

        assert REMINDER not in [message["content"] for message in llm.requests[1]["messages"]]
        assert (result.answer, llm.calls, result.incomplete) == ("I found nothing.", 2, True)

    @pytest.mark.parametrize(
        "bad_call", [call("no_such_tool"), call("vector_search", arguments="not json"), call("vector_search")]
    )
    def test_a_call_that_runs_no_tool_does_not_make_the_next_text_an_answer(self, bad_call):
        llm = ScriptedLLM(asks(bad_call), says("A guess."), says("The same guess."), says("I found nothing."))

        result = run_loop(llm, [FakeTool(takes_query=True)])

        assert llm.requests[2]["messages"][-1]["content"] == REMINDER
        assert (result.answer, result.budget.tool_calls, result.incomplete) == ("I found nothing.", 1, True)

    def test_a_model_that_calls_a_tool_first_is_never_reminded(self):
        llm = ScriptedLLM(asks(call("vector_search")), says("Found it."))

        run_loop(llm, [FakeTool()])

        assert all(message["content"] != REMINDER for request in llm.requests for message in request["messages"])


class TestPairedToolCalls:
    def test_every_call_of_a_turn_gets_one_answer_even_when_it_cannot_run(self):
        search = FakeTool(takes_query=True)
        llm = ScriptedLLM(
            asks(
                call("vector_search", arguments={"query": "ok"}, call_id="a"),
                call("no_such_tool", call_id="b"),
                call("vector_search", arguments="not json", call_id="c"),
                call("vector_search", arguments={"query": 5, "extra": 1}, call_id="d"),
            ),
            says("Done."),
        )

        result = run_loop(llm, [search])

        answers = {m["tool_call_id"]: json.loads(m["content"]) for m in tool_messages(llm.requests[1])}
        assert list(answers) == ["a", "b", "c", "d"]
        assert answers["b"] == {"error": "unknown_tool"}
        assert answers["c"] == {"error": "invalid_arguments"}
        assert answers["d"] == {"error": "invalid_arguments"}
        assert len(search.calls) == 1
        # An unknown tool name is not a known tool, so it never reaches the public trace.
        assert [step.tool for step in result.trace] == ["vector_search", "vector_search", "vector_search"]

    def test_arguments_sent_as_an_object_instead_of_text_are_refused_without_failing_the_run(self):
        object_arguments = ToolCall(id="a", name="vector_search", arguments={"query": "ok"})  # type: ignore[arg-type]
        llm = ScriptedLLM(asks(object_arguments), asks(call("vector_search", arguments={"query": "ok"})), says("Done."))

        result = run_loop(llm, [FakeTool(takes_query=True)])

        assert json.loads(tool_messages(llm.requests[1])[0]["content"]) == {"error": "invalid_arguments"}
        assert result.answer == "Done."

    def test_a_refused_call_does_not_echo_what_the_model_sent(self):
        llm = ScriptedLLM(
            asks(call("vector_search", arguments={"query": 5, "secret-key": "secret-value"})), says("Done.")
        )

        run_loop(llm, [FakeTool(takes_query=True)])

        content = tool_messages(llm.requests[1])[0]["content"]
        assert "secret" not in content


class TestBudgets:
    def test_the_last_model_call_is_reserved_for_the_final_answer(self):
        llm = ScriptedLLM(asks(call("vector_search")), asks(call("vector_search")), says("Summary."))

        result = run_loop(llm, [FakeTool()], max_llm_calls=3)

        assert llm.calls == 3
        assert llm.requests[2]["tools"] == []
        assert llm.requests[2]["messages"][-1] == {"role": "user", "content": SYNTHESIS}
        assert (result.answer, result.budget.llm_calls, result.incomplete) == ("Summary.", 3, True)

    def test_a_model_that_never_stops_calling_tools_is_cut_off_at_the_call_limit(self):
        # The model asks for a tool even in the final request, where it has none, and never produces text.
        llm = ScriptedLLM(fallback=asks(call("vector_search")))

        result = run_loop(llm, [FakeTool()], max_llm_calls=4)

        assert llm.calls == 4
        assert (result.answer, result.incomplete) == (None, True)

    def test_calls_beyond_the_tool_budget_are_answered_but_not_run(self):
        search = FakeTool()
        llm = ScriptedLLM(
            asks(
                call("vector_search", call_id="a"),
                call("vector_search", call_id="b"),
                call("vector_search", call_id="c"),
            ),
            says("Done."),
        )

        result = run_loop(llm, [search], max_tool_calls=2)

        answers = {m["tool_call_id"]: json.loads(m["content"]) for m in tool_messages(llm.requests[1])}
        assert answers["c"] == {"error": "tool_budget_exhausted"}
        assert (len(search.calls), result.budget.tool_calls) == (2, 2)
        assert result.incomplete is True

    def test_exploration_stops_when_only_the_time_reserve_is_left_and_the_answer_is_still_asked(self):
        clock = FakeClock()
        llm = ScriptedLLM(asks(call("vector_search")), says("Late answer."))
        llm.on_call = lambda: clock.advance(seconds=100) if llm.calls == 1 else None

        result = run_loop(llm, [FakeTool()], clock=clock, max_elapsed_ms=120_000, synthesis_reserve_ms=30_000)

        assert (result.answer, llm.calls, result.incomplete) == ("Late answer.", 2, True)
        assert llm.requests[1]["tools"] == []

    def test_no_model_call_is_made_once_the_whole_time_budget_is_spent(self):
        clock = FakeClock()
        llm = ScriptedLLM(asks(call("vector_search")), says("never asked"))
        llm.on_call = lambda: clock.advance(seconds=200)

        result = run_loop(llm, [FakeTool()], clock=clock, max_elapsed_ms=120_000)

        assert (result.answer, llm.calls, result.incomplete) == (None, 1, True)
        assert result.budget.elapsed_ms == 200_000

    def test_a_hanging_tool_is_stopped_before_the_reserve_so_the_final_answer_still_fits(self):
        def hangs(*, arguments, deadline):
            time.sleep(1.0)
            return ToolOutcome(items=[hit_item("late")])

        llm = ScriptedLLM(asks(call("vector_search")), says("Partial."))
        llm.on_call = lambda: time.sleep(0.1) if llm.calls == 2 else None

        result = run_loop(
            llm, [FakeTool(outcome=hangs)], clock=time.monotonic, max_elapsed_ms=800, synthesis_reserve_ms=400
        )

        delivered = json.loads(tool_messages(llm.requests[1])[0]["content"])
        assert (delivered["items"], delivered["incomplete"], delivered["reasons"]) == ([], True, ["deadline"])
        assert result.trace[0].incomplete is True
        assert (result.answer, result.incomplete) == ("Partial.", True)

    def test_a_hanging_exploration_call_is_stopped_before_the_reserve_so_the_final_answer_still_fits(self):
        llm = ScriptedLLM(asks(call("vector_search")), says("Partial."))
        llm.on_call = lambda: time.sleep(1.0 if llm.calls == 1 else 0.1)
        search = FakeTool()

        result = run_loop(llm, [search], clock=time.monotonic, max_elapsed_ms=800, synthesis_reserve_ms=400)

        assert (result.answer, result.incomplete, llm.calls, search.calls) == ("Partial.", True, 2, [])
        assert llm.requests[1]["tools"] == []

    def test_only_the_final_call_may_use_the_synthesis_reserve(self):
        llm = ScriptedLLM(asks(call("vector_search")), says(None), says("Done."))

        run_loop(llm, [FakeTool()], max_elapsed_ms=120_000, synthesis_reserve_ms=15_000)

        assert [request["kwargs"]["timeout"] for request in llm.requests] == [105.0, 105.0, 120.0]

    def test_a_tool_call_that_starts_inside_the_reserve_is_not_run(self):
        clock = FakeClock()
        llm = ScriptedLLM(asks(call("vector_search")), says("Late answer."))
        llm.on_call = lambda: clock.advance(seconds=100) if llm.calls == 1 else None
        search = FakeTool()

        result = run_loop(llm, [search], clock=clock, max_elapsed_ms=120_000, synthesis_reserve_ms=30_000)

        delivered = json.loads(tool_messages(llm.requests[1])[0]["content"])
        assert (search.calls, delivered["reasons"]) == ([], ["deadline"])
        assert (result.answer, result.budget.tool_calls) == ("Late answer.", 1)


class TestFailures:
    def test_a_failed_model_call_is_not_retried_and_ends_the_run(self):
        llm = ScriptedLLM(RuntimeError("host llm.internal refused"), says("never reached"))

        result = run_loop(llm, [FakeTool()])

        assert (llm.calls, result.answer, result.budget.llm_calls) == (1, None, 1)

    def test_a_failed_final_answer_call_loses_the_answer_but_keeps_the_evidence(self):
        llm = ScriptedLLM(asks(call("vector_search")), RuntimeError("down"))

        result = run_loop(llm, [FakeTool()], max_llm_calls=2)

        assert (llm.calls, result.answer, len(result.records)) == (2, None, 1)

    def test_a_failing_tool_is_unavailable_and_its_error_text_is_not_sent_to_the_model(self):
        def broken(*, arguments, deadline):
            raise RuntimeError("password=hunter2 at http://search.internal")

        llm = ScriptedLLM(asks(call("vector_search")), says("Done."))

        result = run_loop(llm, [FakeTool(outcome=broken)])

        content = tool_messages(llm.requests[1])[0]["content"]
        assert json.loads(content) == {"items": [], "incomplete": True, "reasons": ["unavailable"]}
        assert "hunter2" not in content
        assert result.incomplete is True


class TestCancellation:
    def test_cancelling_the_task_stops_the_run_before_any_further_call(self):
        gate = Gate()
        llm = ScriptedLLM(asks(call("vector_search")), says("never"), says("never"))
        llm.on_call = gate
        search = FakeTool()
        loop = AgentLoop(llm=llm, limits=limits(), clock=FakeClock())

        async def scenario() -> None:
            task = asyncio.create_task(
                loop.run(
                    system_prompt="s",
                    user_prompt="q",
                    tool_reminder=REMINDER,
                    synthesis_prompt=SYNTHESIS,
                    tools=[search.agent_tool],
                )
            )
            await asyncio.to_thread(gate.entered.wait, 5)
            task.cancel()
            gate.open.set()
            try:
                await task
            except asyncio.CancelledError:
                return
            raise AssertionError("the run was not cancelled")

        asyncio.run(scenario())

        assert (llm.calls, search.calls) == (1, [])


class TestResultSize:
    def test_whole_items_are_dropped_to_fit_the_result_cap_and_the_json_stays_valid(self):
        items = [hit_item(f"d{n}", text="x" * 100) for n in range(10)]
        llm = ScriptedLLM(asks(call("vector_search")), says("Done."))

        result = run_loop(llm, [FakeTool(outcome=ToolOutcome(items=items))], max_tool_result_chars=450)

        content = tool_messages(llm.requests[1])[0]["content"]
        delivered = json.loads(content)
        assert len(content) <= 450
        assert 0 < len(delivered["items"]) < 10
        assert all(item in items for item in delivered["items"])
        assert (delivered["incomplete"], delivered["reasons"]) == (True, ["output_limit"])
        assert result.incomplete is True
        assert len(result.records[0].items) == len(delivered["items"])

    def test_the_only_passage_loses_its_name_before_it_is_dropped(self):
        passage = hit_item("d1", text="x" * 100)
        llm = ScriptedLLM(asks(call("vector_search")), says("Done."))
        outcome = ToolOutcome(items=[passage | {"document_name": "\u6587" * 40}])

        run_loop(llm, [FakeTool(outcome=outcome)], max_tool_result_chars=300)

        assert json.loads(tool_messages(llm.requests[1])[0]["content"])["items"] == [passage]

    def test_once_the_synthesis_cap_is_spent_a_call_still_gets_an_answer_with_no_items(self):
        items = [hit_item(f"d{n}", text="x" * 100) for n in range(3)]
        llm = ScriptedLLM(asks(call("vector_search")), asks(call("vector_search")), says("Done."))

        result = run_loop(
            llm, [FakeTool(outcome=ToolOutcome(items=items))], max_tool_result_chars=1_000, max_synthesis_chars=600
        )

        first, second = (json.loads(m["content"]) for m in tool_messages(llm.requests[-1]))
        assert len(first["items"]) == 3
        assert second == {"items": [], "incomplete": True, "reasons": ["output_limit"]}
        assert [len(record.items) for record in result.records] == [3, 0]


class TestBeforeSynthesis:
    def test_the_hook_sees_what_the_tools_delivered_and_true_lets_the_answer_call_happen(self):
        seen = []

        def hook(records, seconds):
            seen.append(records)
            return True

        llm = ScriptedLLM(asks(call("vector_search")), says(None), says("Final."))

        result = run_loop(llm, [FakeTool()], before_synthesis=hook)

        assert [[record.tool for record in records] for records in seen] == [["vector_search"]]
        assert (result.answer, llm.calls) == ("Final.", 3)

    def test_false_skips_the_answer_call_and_ends_incomplete(self):
        llm = ScriptedLLM(asks(call("vector_search")), says(None), says("Never asked."))

        result = run_loop(llm, [FakeTool()], before_synthesis=lambda records, seconds: False)

        assert (result.answer, result.incomplete, llm.calls) == (None, True, 2)

    def test_the_hook_gets_half_of_the_time_the_run_has_left(self):
        clock = FakeClock()
        allowed = []
        llm = ScriptedLLM(asks(call("vector_search")), says(None), says("Final."))
        llm.on_call = lambda: clock.advance(seconds=100) if llm.calls == 2 else None

        def hook(records, seconds):
            allowed.append(seconds)
            return True

        run_loop(llm, [FakeTool()], clock=clock, before_synthesis=hook)

        assert allowed == [pytest.approx(10)]

    def test_a_run_that_started_before_the_loop_counts_that_time(self):
        clock = FakeClock()
        clock.advance(seconds=100)
        llm = ScriptedLLM(says("Done."))

        result = run_loop(llm, [FakeTool()], clock=clock, started_at=clock() - 10)

        assert result.budget.elapsed_ms == 10_000

    def test_a_model_that_answers_during_exploration_never_reaches_the_hook(self):
        calls = []

        def hook(records, seconds):
            calls.append(1)
            return True

        llm = ScriptedLLM(asks(call("vector_search")), says("Found it."))

        run_loop(llm, [FakeTool()], before_synthesis=hook)

        assert calls == []

    def test_the_reasons_of_a_delivered_result_are_kept_on_its_record(self):
        search = FakeTool(outcome=ToolOutcome(items=[hit_item("d1")], incomplete=True, reasons=("result_limit",)))
        llm = ScriptedLLM(asks(call("vector_search")), says("Done."))

        result = run_loop(llm, [search])

        assert result.records[0].reasons == ("result_limit",)
