"""Mock provider agents. No network: latency is simulated with asyncio.sleep."""
from __future__ import annotations

import asyncio
import hashlib
from typing import Optional

from .agents import Agent, AgentResult
from .context import Context, Offer

_CARRIERS = {
    "flight": {"Provider A": "Air France", "Provider B": "Delta", "Provider C": "United"},
    "hotel": {"Provider A": "Grand Plaza", "Provider B": "City Inn", "Provider C": "Harbor Suites"},
    "train": {"Provider A": "Express Rail", "Provider B": "Metro Line", "Provider C": "Scenic Rail"},
}


class MockProviderAgent(Agent):
    """One travel provider. `behavior` scripts what it does so failures are reproducible.

    behavior:
      "ok"      respond after `latency_s`
      "error"   raise a provider error after `latency_s`
      "timeout" hang far longer than any sane timeout
      "flaky"   fail the first `fail_times` calls, then succeed (exercises retry)
    """

    def __init__(self, name: str, latency_s: float = 0.2, behavior: str = "ok", fail_times: int = 1):
        self.name = name
        self.latency_s = latency_s
        self.behavior = behavior
        self.fail_times = fail_times
        self.calls = 0

    async def run(self, ctx: Context) -> AgentResult:
        self.calls += 1
        req = ctx.request
        assert req is not None, "providers must run after the parser"
        if self.behavior == "timeout":
            await asyncio.sleep(3600)
        await asyncio.sleep(self.latency_s)
        if self.behavior == "error" or (self.behavior == "flaky" and self.calls <= self.fail_times):
            return AgentResult.error(ctx, f"{self.name}: upstream API returned 503", retryable=True)
        offer = self._make_offer(ctx)
        return AgentResult.ok(ctx.with_(offers=ctx.offers + (offer,)))

    def _make_offer(self, ctx: Context) -> Offer:
        r = ctx.request
        seed = hashlib.sha256(
            f"{self.name}|{r.travel_type}|{r.destination.lower()}|{r.travel_date}".encode()
        ).digest()
        base = {"flight": 380, "hotel": 120, "train": 60}[r.travel_type]
        price = base + seed[0] % (base // 2 + 1) + seed[1] % 60
        duration = {"flight": 360, "hotel": 24 * 60, "train": 180}[r.travel_type] + (seed[2] % 6) * 15
        carrier = _CARRIERS[r.travel_type].get(self.name, self.name)
        detail = {"flight": "direct" if seed[3] % 2 else "1 stop", "hotel": "per night", "train": "reserved seat"}[r.travel_type]
        if r.travel_type == "hotel":
            duration = 60 * 24
        return Offer(self.name, carrier, price, duration, detail)
