"""Runs the scenarios from the problem statement and prints replies plus execution traces.

    python demo.py            # all scenarios
    python demo.py --json     # also dump the happy-path trace as JSON
"""
import asyncio
import sys
from datetime import date

from travel_orchestrator import MockProviderAgent as P, build_orchestrator

TODAY = date(2026, 12, 8)  # fixed so output is reproducible


async def scenario(title, text, providers=None, timeout_s=0.6):
    print("=" * 100)
    print(title)
    print("=" * 100)
    result = await build_orchestrator(providers, timeout_s=timeout_s).run(text, today=TODAY)
    print(result.trace.render())
    print(f"\nSTATUS: {result.status}\nREPLY:\n{result.reply}\n")
    return result


async def main():
    r = await scenario("1. Happy path: 3 providers in parallel",
                       "Book a flight to Tokyo for December 1st")
    if "--json" in sys.argv:
        print(r.trace.to_json())
    await scenario("2. Partial failure: Provider B times out, A and C still answer",
                   "Book me a flight to Paris next Friday",
                   [P("Provider A", 0.32), P("Provider B", 0, "timeout"), P("Provider C", 0.25)])
    await scenario("3. Flaky provider: Provider B fails once, retry succeeds",
                   "Find me a hotel in Goa on Dec 20",
                   [P("Provider A", 0.32), P("Provider B", 0.18, "flaky"), P("Provider C", 0.25)])
    await scenario("4. All providers fail: clear error, no hang",
                   "Book a flight to Rome tomorrow",
                   [P("Provider A", 0.1, "error"), P("Provider B", 0, "timeout"), P("Provider C", 0.1, "error")])
    await scenario("5. Missing information: asks for clarification, providers never called",
                   "I want to travel next month")


if __name__ == "__main__":
    asyncio.run(main())
