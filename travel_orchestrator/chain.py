"""Default chain: ParserValidator -> [Provider A | Provider B | Provider C] -> Aggregator -> Formatter."""
from __future__ import annotations

from typing import Optional, Sequence

from .agents import AggregatorAgent, FormatterAgent, ParserValidatorAgent, Agent
from .orchestrator import Orchestrator, Parallel, Sequential
from .providers import MockProviderAgent


def build_orchestrator(providers: Optional[Sequence[Agent]] = None, timeout_s: float = 1.0,
                       max_retries: int = 1) -> Orchestrator:
    if providers is None:
        providers = (
            MockProviderAgent("Provider A", 0.32),
            MockProviderAgent("Provider B", 0.18),
            MockProviderAgent("Provider C", 0.25),
        )
    else:
        providers = tuple(providers)
    return Orchestrator(
        [
            Sequential(ParserValidatorAgent()),
            Parallel(providers, timeout_s=timeout_s),
            Sequential(AggregatorAgent()),
            Sequential(FormatterAgent()),
        ],
        max_retries=max_retries,
    )
