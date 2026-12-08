"""Agent interface plus the non-provider agents (parser/validator, aggregator, formatter)."""
from __future__ import annotations

import abc
from dataclasses import dataclass
from enum import Enum
from typing import Optional

from . import parsing
from .context import Context, TravelRequest

DEFAULT_ORIGIN = "NYC"  # assumption: used for flights/trains when the user gives no origin


class Status(str, Enum):
    OK = "ok"
    ERROR = "error"
    NEEDS_CLARIFICATION = "needs_clarification"


@dataclass(frozen=True)
class AgentResult:
    status: Status
    context: Context
    message: str = ""
    retryable: bool = False   # only meaningful for ERROR: may the orchestrator retry?

    @classmethod
    def ok(cls, ctx: Context) -> "AgentResult":
        return cls(Status.OK, ctx)

    @classmethod
    def error(cls, ctx: Context, message: str, retryable: bool = False) -> "AgentResult":
        return cls(Status.ERROR, ctx, message, retryable)

    @classmethod
    def clarify(cls, ctx: Context, question: str) -> "AgentResult":
        return cls(Status.NEEDS_CLARIFICATION, ctx, question)


class Agent(abc.ABC):
    """Common interface: take a Context, return an AgentResult holding a NEW Context."""

    name: str = "agent"

    @abc.abstractmethod
    async def run(self, ctx: Context) -> AgentResult: ...


class ParserValidatorAgent(Agent):
    """Extracts type/destination/date/origin and validates that nothing required is missing."""

    name = "ParserValidator"

    def __init__(self, default_origin: str = DEFAULT_ORIGIN):
        self.default_origin = default_origin

    async def run(self, ctx: Context) -> AgentResult:
        text = ctx.user_input
        kind = parsing.parse_type(text)
        dest = parsing.parse_destination(text)
        when, vague = parsing.parse_date(text, ctx.today)

        missing = []
        if kind is None:
            missing.append("type")
        if dest is None:
            missing.append("destination")
        if when is None:
            missing.append("date")
        if missing:
            ctx2 = ctx.with_(missing=tuple(missing))
            vague_phrase = parsing.find_vague_date(text) if vague else None
            return AgentResult.clarify(ctx2, self._question(missing, vague_phrase))

        origin = parsing.parse_origin(text) or (self.default_origin if kind != "hotel" else None)
        req = TravelRequest(kind, dest, when, origin)
        return AgentResult.ok(ctx.with_(request=req))

    @staticmethod
    def _question(missing: list[str], vague_phrase: Optional[str]) -> str:
        asks = {
            "type": "what you want to book (flight, hotel or train)",
            "destination": "where you want to go",
            "date": "an exact travel date" + (f' ("{vague_phrase}" is too vague)' if vague_phrase else ""),
        }
        parts = [asks[m] for m in missing]
        joined = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
        return f"I need a bit more information. Please tell me {joined}."


class AggregatorAgent(Agent):
    """Ranks whatever the providers returned. Works for 1, 2 or 3 results; errors on 0."""

    name = "Aggregator"

    async def run(self, ctx: Context) -> AgentResult:
        if not ctx.offers:
            names = ", ".join(f.agent for f in ctx.failures) or "any provider"
            return AgentResult.error(
                ctx,
                f"Sorry, I couldn't get any results right now ({names} did not respond). "
                "Please try again in a moment.",
            )
        ranked = tuple(sorted(ctx.offers, key=lambda o: (o.price_usd, o.duration_min, o.provider)))
        return AgentResult.ok(ctx.with_(offers=ranked, best=ranked[0]))


class FormatterAgent(Agent):
    """Turns the final context into the user-facing reply."""

    name = "Formatter"

    async def run(self, ctx: Context) -> AgentResult:
        r, best = ctx.request, ctx.best
        assert r is not None and best is not None, "Formatter needs a request and a best offer"
        noun = {"flight": "flight", "hotel": "hotel", "train": "train"}[r.travel_type]
        n = len(ctx.offers)
        prep = "in" if r.travel_type == "hotel" else "to"
        lines = [
            f"I found {n} {noun}{'s' if n != 1 else ''} {prep} {r.destination} on "
            f"{r.travel_date.strftime('%b')} {r.travel_date.day}.",
            f"Best option: {best.carrier} ${best.price_usd} ({_describe(best, r.travel_type)})",
        ]
        if n > 1:
            lines.append("Comparison:")
            lines += [f"  - {o.carrier} (via {o.provider}): ${o.price_usd}, {_describe(o, r.travel_type)}"
                      for o in ctx.offers]
        if ctx.failures:
            lines.append("Note: Not all providers responded")
        return AgentResult.ok(ctx.with_(response="\n".join(lines)))


def _dur(minutes: int) -> str:
    h, m = divmod(minutes, 60)
    return f"{h}h {m:02d}m" if m else f"{h}h"


def _describe(o, travel_type: str) -> str:
    if travel_type == "hotel":
        return o.detail
    return _dur(o.duration_min) + (f", {o.detail}" if o.detail else "")
