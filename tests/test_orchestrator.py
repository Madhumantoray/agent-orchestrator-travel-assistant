"""Tests for the four problem-statement cases plus retry, merge and context behaviour."""
import asyncio
import dataclasses
from datetime import date

import pytest

from travel_orchestrator import (Agent, AgentResult, Context, MockProviderAgent as P,
                                 Orchestrator, Parallel, Sequential, build_orchestrator)

TODAY = date(2026, 12, 8)


def run(text, providers=None, timeout_s=0.5, max_retries=1):
    orch = build_orchestrator(providers, timeout_s=timeout_s, max_retries=max_retries)
    return asyncio.run(orch.run(text, today=TODAY))


# --- Test case 1: happy path -------------------------------------------------------------
def test_happy_path_runs_providers_in_parallel_and_picks_cheapest():
    providers = [P("Provider A", 0.15), P("Provider B", 0.10), P("Provider C", 0.20)]
    res = run("Book a flight to Tokyo for December 1st", providers)
    assert res.status == "ok"
    assert len(res.context.offers) == 3
    assert res.context.best.price_usd == min(o.price_usd for o in res.context.offers)
    assert "Tokyo" in res.reply and "Best option" in res.reply and "Comparison" in res.reply
    assert "Not all providers" not in res.reply
    # parallelism: all three overlapped, and wall time ~ slowest (0.20s), far below the sum (0.45s)
    assert res.trace.overlaps("G1")
    assert res.trace.total_ms < 400


def test_date_rolls_to_next_year_when_already_past():
    res = run("Book a flight to Tokyo for December 1st")
    assert res.context.request.travel_date == date(2027, 12, 1)


# --- Test case 2: partial failure ---------------------------------------------------------
@pytest.mark.parametrize("bad", ["error", "timeout"])
def test_one_provider_fails_continue_with_two(bad):
    providers = [P("Provider A", 0.05), P("Provider B", 0.05), P("Provider C", 0.05, bad)]
    res = run("Book a flight to Tokyo for December 1st", providers, timeout_s=0.2)
    assert res.status == "ok"
    assert len(res.context.offers) == 2
    assert [f.agent for f in res.context.failures] == ["Provider C"]
    assert "Not all providers responded" in res.reply
    failed = [e for e in res.trace.entries if e.agent == "Provider C"]
    assert [e.status for e in failed] == ["error", "error"]  # tried, retried once, gave up


def test_one_of_three_succeeds():
    providers = [P("Provider A", 0.05, "error"), P("Provider B", 0.05), P("Provider C", 0.05, "error")]
    res = run("Book a flight to Tokyo for December 1st", providers)
    assert res.status == "ok" and len(res.context.offers) == 1
    assert "I found 1 flight " in res.reply and "Comparison" not in res.reply


# --- Test case 3: all fail ------------------------------------------------------------------
def test_all_providers_fail_returns_clear_error_without_hanging():
    providers = [P("Provider A", 0.05, "error"), P("Provider B", 0, "timeout"), P("Provider C", 0.05, "error")]
    res = run("Book a flight to Tokyo for December 1st", providers, timeout_s=0.2)
    assert res.status == "error"
    assert "couldn't get any results" in res.reply
    assert res.context.offers == () and len(res.context.failures) == 3
    # bounded: 2 attempts x 0.2s timeout, run in parallel (not 3 providers x 2 attempts serially)
    assert res.trace.total_ms < 700
    assert not any(e.agent == "Formatter" for e in res.trace.entries)


# --- Test case 4: missing information ---------------------------------------------------------
def test_missing_information_asks_for_clarification_and_skips_providers():
    providers = [P("Provider A", 0.05), P("Provider B", 0.05), P("Provider C", 0.05)]
    res = run("I want to travel next month", providers)
    assert res.status == "needs_clarification"
    assert {"type", "destination"} <= set(res.context.missing)
    assert "where you want to go" in res.reply
    assert all(p.calls == 0 for p in providers)
    assert res.trace.groups() == {}


def test_partially_missing_information_names_only_what_is_missing():
    res = run("Book a flight to Paris")
    assert res.status == "needs_clarification" and res.context.missing == ("date",)


# --- Retry, merge, context ---------------------------------------------------------------------
def test_flaky_provider_recovers_on_retry():
    flaky = P("Provider B", 0.02, "flaky", fail_times=1)
    res = run("Book a flight to Tokyo for December 1st", [P("Provider A", 0.02), flaky, P("Provider C", 0.02)])
    assert len(res.context.offers) == 3 and res.context.failures == () and flaky.calls == 2


def test_no_retry_when_disabled():
    flaky = P("Provider B", 0.02, "flaky", fail_times=1)
    res = run("Book a flight to Tokyo for December 1st", [P("Provider A", 0.02), flaky], max_retries=0)
    assert len(res.context.offers) == 1 and len(res.context.failures) == 1


def test_merge_order_is_deterministic_regardless_of_finish_order():
    res = run("Book a flight to Tokyo for December 1st",
              [P("Provider A", 0.15), P("Provider B", 0.01), P("Provider C", 0.08)])
    # ranked by price afterwards, but the set must be identical either way
    assert {o.provider for o in res.context.offers} == {"Provider A", "Provider B", "Provider C"}


def test_context_is_immutable():
    ctx = Context("x", TODAY)
    with pytest.raises(dataclasses.FrozenInstanceError):
        ctx.response = "nope"
    ctx2 = ctx.with_(response="hi")
    assert ctx.response is None and ctx2.response == "hi" and ctx2.version == ctx.version + 1


def test_crashing_agent_is_isolated_from_siblings():
    class Boom(Agent):
        name = "Boom"
        async def run(self, ctx):
            raise RuntimeError("kaput")

    res = run("Book a flight to Tokyo for December 1st", [P("Provider A", 0.02), Boom()])
    assert res.status == "ok" and len(res.context.offers) == 1
    assert "RuntimeError" in res.context.failures[0].reason


def test_trace_has_input_output_timing_and_group_ids():
    res = run("Book a flight to Tokyo for December 1st")
    entries = res.trace.entries
    assert [e.agent for e in entries if e.group is None] == ["ParserValidator", "Aggregator", "Formatter"]
    assert {e.group for e in entries if e.agent.startswith("Provider")} == {"G1"}
    assert all(e.end_ms >= e.start_ms and e.input_summary for e in entries)
    assert "G1" in res.trace.render() and '"entries"' in res.trace.to_json()


def test_extensible_add_fourth_provider():
    providers = [P(f"Provider {c}", 0.02) for c in "ABCD"]
    res = run("Book a flight to Tokyo for December 1st", providers)
    assert len(res.context.offers) == 4


def test_origin_defaults_and_explicit_origin():
    flight = run("Book a flight to Tokyo for December 1st", [P("Provider A", 0.01)])
    hotel = run("Find me a hotel in Goa on Dec 20", [P("Provider A", 0.01)])
    train = run("Book a train from Boston to NYC tomorrow", [P("Provider A", 0.01)])
    assert flight.context.request.origin == "NYC"
    assert hotel.context.request.origin is None
    assert train.context.request.origin == "Boston"
    assert train.context.request.destination == "NYC"


def test_parsing_punctuation_abbreviations_and_leap_day():
    r1 = run("Book a flight to Paris. Tomorrow", [P("Provider A", 0.01)])
    r2 = run("Book a flight to Paris Dec. 20", [P("Provider A", 0.01)])
    r3 = run("Book a flight to St. Louis tomorrow", [P("Provider A", 0.01)])
    r4 = run("Book a flight to Paris on Feb 29", [P("Provider A", 0.01)])
    assert r1.status == "ok" and r1.context.request.destination == "Paris"
    assert r2.status == "ok" and r2.context.request.destination == "Paris"
    assert r2.context.request.travel_date == date(2026, 12, 20)
    assert r3.status == "ok" and r3.context.request.destination == "St. Louis"
    assert r4.status == "ok" and r4.context.request.travel_date == date(2028, 2, 29)


def test_vague_date_quotes_user_phrase():
    res = run("Book a flight to Paris next week")
    assert res.status == "needs_clarification"
    assert '"next week" is too vague' in res.reply


def test_empty_provider_list_is_respected():
    res = run("Book a flight to Tokyo for December 1st", providers=[])
    assert res.status == "error"
    assert res.context.offers == ()
    assert res.trace.groups() == {}
