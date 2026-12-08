# Travel Planning Assistant (Agent Orchestrator)

A chain of agents that takes a request like "Book me a flight to Paris next Friday" and returns the best option
from three mock providers that are queried in parallel. It is Python 3.10+ with only the standard library
(pytest for the tests). All APIs are mocked and no LLM is used.

## Running it

```
python demo.py            # runs 5 scenarios and prints the execution traces (--json also dumps one as JSON)
pip install pytest
python -m pytest -q       # 19 tests
```

The output of `python demo.py` is saved in `example_output.txt`.

## How it works

```
user text
  -> ParserValidator       pulls out type, destination, date, origin and checks them
                           (if something is missing it asks a question and stops)
  -> Provider A, B, C      run in parallel, each with a timeout and one retry
  -> Aggregator            ranks the offers and picks the best (0 offers is an error)
  -> Formatter             writes the reply, with a note if a provider failed
```

Files:

- `travel_orchestrator/context.py`: the frozen `Context` plus `TravelRequest`, `Offer` and `Failure`
- `travel_orchestrator/parsing.py`: rule-based extraction of type, destination, origin and date
- `travel_orchestrator/agents.py`: the `Agent` base class, `AgentResult`, and the parser, aggregator and formatter agents
- `travel_orchestrator/providers.py`: `MockProviderAgent`, which can be scripted to succeed, fail, time out or be flaky
- `travel_orchestrator/orchestrator.py`: `Sequential` and `Parallel` steps, timeouts, retries and merging
- `travel_orchestrator/trace.py`: the execution trace and how it is printed
- `travel_orchestrator/chain.py`: the default chain (change the chain here)

## Design decisions

Why 6 agents? Each one has a single job and a single reason to change.

- The parser and validator are one agent. They work on the same data and fail in the same way ("I could not
  find X"), so splitting them would only add a hop. I would split them if parsing became an LLM call while
  validation stayed as simple rules.
- There is one agent per provider, since each upstream has its own latency, failures and timeout. Adding a
  fourth provider is one line in `chain.py`, and a test does it.
- The aggregator and formatter are separate. The aggregator holds the business logic (ranking, deciding that 0
  results is an error) and the formatter only does wording. I would merge them if the output was a single line.
- I did not add a separate "comparison" agent. It would have no input or latency of its own, so it would just be
  a function call.

What runs in parallel: only the three providers. They take the same validated request and none needs another's
output. Everything else depends on the step before it, so it stays sequential. The wall time is about that of the
slowest provider (around 320 ms in the demo) instead of the sum (around 750 ms).

Failure handling:

- Every agent call has a timeout.
- A timeout, an exception or an error marked retryable is retried once. Other errors and clarification requests
  are not retried. If one agent crashes, the others are not affected.
- Parallel steps are best effort. A failed provider is recorded as a `Failure` on the context and the chain
  carries on. I preferred partial results to failing the whole request, because the user still gets an answer
  with a note that not all providers responded.
- 0, 1, 2 or 3 successes all work. With 0 the aggregator returns an error and the chain stops. It cannot hang,
  because each wait is bounded by the timeout and the providers wait at the same time.
- `needs_clarification` stops the chain and returns the question, so no provider is called.

Context: `Context` is a frozen dataclass. An agent returns a new one with `with_()`, which also bumps `version`.
Parallel agents all get the same snapshot and cannot see each other's changes, so there are no races. After
`gather`, the orchestrator merges the results in the order the agents were declared, so the result does not
depend on which one finished first. The cost is a small copy per agent.

Asyncio instead of threads: the work is I/O-bound, so one event loop is enough and needs no locks.
`asyncio.wait_for` also cancels a call that times out, which a thread can't do. The downside is that a provider
using a blocking SDK would need `run_in_executor` and then couldn't be cancelled. The `Agent` interface would stay
the same.

Tracing: every attempt, including retries, becomes a `TraceEntry` with the step, parallel group id (like `G1`),
agent, attempt number, start and end time in ms, status, a short summary of the input and output context, and
the error if there was one. `trace.render()` prints a timeline and, for each group, whether the agents overlapped
and the wall time compared with running them one after another. `trace.to_json()` gives the same data as JSON.
The `orchestrator` logger also writes one line per attempt.

## Assumptions

- A request needs a type (flight, hotel or train), a destination and an exact date. "Next month" is too vague.
- Origin is optional. For flights and trains it defaults to `NYC`, as in the problem's example. Hotels don't need one.
- Dates are worked out from a `today` value that can be passed in. A month and day that have already passed roll
  to next year (on Dec 8, "December 1st" means Dec 1 next year). A weekday or "next Friday" means the next
  one after today.
- Parsing uses regexes and word lists, not real NLU. It is enough for the demo and is the first thing I would replace.
- Prices and durations are fake but fixed for a given request, so runs can be repeated.
- One retry for retryable failures, with no backoff (`retry_delay_s` exists). The provider timeout is 1 s by default.

## Not built (stretch goals)

- Conditional routing (flight vs hotel chain): `build_orchestrator` could pick a different list of steps based on
  `request.travel_type`. The providers already return data for each type.
- Dynamic chains and loop-back: `Orchestrator.steps` is a plain list, so steps can be added at run time. A
  loop-back would need the orchestrator to go back to an earlier step based on a new `AgentResult` status.
