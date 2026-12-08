"""Immutable context passed between agents.

Every agent receives a Context and returns a *new* one (via `with_`). Nothing is
ever mutated in place, so parallel agents can all read the same snapshot safely
and the orchestrator merges their outputs afterwards in one place.
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from datetime import date
from typing import Optional


@dataclass(frozen=True)
class TravelRequest:
    travel_type: str          # "flight" | "hotel" | "train"
    destination: str
    travel_date: date
    origin: Optional[str] = None


@dataclass(frozen=True)
class Offer:
    provider: str
    carrier: str
    price_usd: int
    duration_min: int
    detail: str = ""


@dataclass(frozen=True)
class Failure:
    agent: str
    reason: str


@dataclass(frozen=True)
class Context:
    user_input: str
    today: date
    version: int = 0
    request: Optional[TravelRequest] = None
    missing: tuple[str, ...] = ()
    offers: tuple[Offer, ...] = ()
    failures: tuple[Failure, ...] = ()
    best: Optional[Offer] = None
    response: Optional[str] = None

    def with_(self, **changes) -> "Context":
        """Return a new Context with `changes` applied and the version bumped."""
        return dataclasses.replace(self, version=self.version + 1, **changes)

    def summary(self) -> str:
        """One-line description used in the execution trace."""
        parts = [f"v{self.version}"]
        if self.request:
            r = self.request
            parts.append(f"req={r.travel_type}->{r.destination} {r.travel_date.isoformat()}")
        if self.missing:
            parts.append(f"missing={','.join(self.missing)}")
        if self.offers:
            parts.append(f"offers={len(self.offers)}")
        if self.failures:
            parts.append(f"failures={len(self.failures)}")
        if self.best:
            parts.append(f"best={self.best.carrier} ${self.best.price_usd}")
        if self.response:
            parts.append("response=set")
        return " ".join(parts)
