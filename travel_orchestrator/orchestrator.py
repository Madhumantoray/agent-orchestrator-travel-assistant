"""Orchestrator: runs a chain of Sequential and Parallel steps over an immutable Context."""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import date
from typing import Callable, Optional, Sequence, Union

from .agents import Agent, AgentResult, Status
from .context import Context, Failure
from .trace import Trace, TraceEntry

log = logging.getLogger("orchestrator")


@dataclass(frozen=True)
class Sequential:
    agent: Agent


@dataclass(frozen=True)
class Parallel:
    """Independent agents run concurrently from the SAME input context.

    Best-effort: failures are recorded on the context, they do not abort the step.
    Whether zero successes is fatal is decided by the next agent (the Aggregator).
    """
    agents: tuple[Agent, ...]
    timeout_s: float = 2.0


Step = Union[Sequential, Parallel]


@dataclass
class RunResult:
    status: str               # "ok" | "needs_clarification" | "error"
    reply: str
    context: Context
    trace: Trace


class Orchestrator:
    def __init__(self, steps: Sequence[Step], default_timeout_s: float = 2.0,
                 max_retries: int = 1, retry_delay_s: float = 0.0):
        self.steps = list(steps)
        self.default_timeout_s = default_timeout_s
        self.max_retries = max_retries
        self.retry_delay_s = retry_delay_s

    async def run(self, user_input: str, today: Optional[date] = None) -> RunResult:
        ctx = Context(user_input=user_input, today=today or date.today())
        t0 = time.perf_counter()
        trace = Trace(user_input)
        group_n = 0
        outcome: Optional[RunResult] = None

        for idx, step in enumerate(self.steps, start=1):
            if isinstance(step, Sequential):
                res = await self._attempts(step.agent, ctx, idx, None, self.default_timeout_s, t0, trace)
                if res.status is Status.ERROR:
                    outcome = RunResult("error", res.message, res.context, trace)
                elif res.status is Status.NEEDS_CLARIFICATION:
                    outcome = RunResult("needs_clarification", res.message, res.context, trace)
                else:
                    ctx = res.context
            else:
                group_n += 1
                gid = f"G{group_n}"
                results = await asyncio.gather(*(
                    self._attempts(a, ctx, idx, gid, step.timeout_s, t0, trace) for a in step.agents))
                ctx = self._merge(ctx, step.agents, results)
                log.info("%s finished: %d ok, %d failed", gid,
                         sum(r.status is Status.OK for r in results),
                         sum(r.status is not Status.OK for r in results))
            if outcome:
                break

        trace.total_ms = (time.perf_counter() - t0) * 1000
        if outcome is None:
            outcome = RunResult("ok", ctx.response or "", ctx, trace)
        return outcome

    @staticmethod
    def _merge(base: Context, agents: Sequence[Agent], results: Sequence[AgentResult]) -> Context:
        """Fold parallel outputs into one new context, in declared agent order (deterministic).

        Each ok child appended its offers to `base.offers`; we take only what is new.
        Failed/clarifying children contribute a Failure and no data.
        """
        offers, failures = list(base.offers), list(base.failures)
        for agent, res in zip(agents, results):
            if res.status is Status.OK:
                offers.extend(res.context.offers[len(base.offers):])
            else:
                failures.append(Failure(agent.name, res.message or res.status.value))
        return base.with_(offers=tuple(offers), failures=tuple(failures))

    async def _attempts(self, agent: Agent, ctx: Context, step: int, group: Optional[str],
                        timeout_s: float, t0: float, trace: Trace) -> AgentResult:
        """Run one agent with a timeout; retry only retryable errors, up to max_retries."""
        res = AgentResult.error(ctx, "not run")
        for attempt in range(1, self.max_retries + 2):
            start = (time.perf_counter() - t0) * 1000
            try:
                res = await asyncio.wait_for(agent.run(ctx), timeout=timeout_s)
            except asyncio.TimeoutError:
                res = AgentResult.error(ctx, f"{agent.name}: timed out after {timeout_s:g}s", retryable=True)
            except Exception as exc:  # an agent bug must not take down its siblings
                res = AgentResult.error(ctx, f"{agent.name}: {type(exc).__name__}: {exc}", retryable=True)
            end = (time.perf_counter() - t0) * 1000
            trace.entries.append(TraceEntry(
                step, group, agent.name, attempt, start, end, res.status.value,
                ctx.summary(), res.context.summary() if res.status is not Status.ERROR else "-",
                res.message if res.status is Status.ERROR else ""))
            log.info("step %d %s attempt %d -> %s (%.0fms)", step, agent.name, attempt, res.status.value, end - start)
            if res.status is not Status.ERROR or not res.retryable:
                break
            if attempt <= self.max_retries and self.retry_delay_s:
                await asyncio.sleep(self.retry_delay_s)
        return res
