"""Execution trace: every agent attempt with timing, input/output summaries and group id."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Optional


@dataclass
class TraceEntry:
    step: int
    group: Optional[str]      # parallel group id, e.g. "G1"; None for sequential steps
    agent: str
    attempt: int
    start_ms: float           # relative to the start of the run
    end_ms: float
    status: str
    input_summary: str
    output_summary: str
    error: str = ""

    @property
    def duration_ms(self) -> float:
        return self.end_ms - self.start_ms


@dataclass
class Trace:
    user_input: str
    entries: list[TraceEntry] = field(default_factory=list)
    total_ms: float = 0.0

    def group(self, group_id: str) -> list[TraceEntry]:
        return [e for e in self.entries if e.group == group_id]

    def groups(self) -> dict[str, list[TraceEntry]]:
        out: dict[str, list[TraceEntry]] = {}
        for e in self.entries:
            if e.group:
                out.setdefault(e.group, []).append(e)
        return out

    def overlaps(self, group_id: str) -> bool:
        """True if every agent in the group was running at the same instant (first attempts)."""
        firsts = [e for e in self.group(group_id) if e.attempt == 1]
        return len(firsts) > 1 and max(e.start_ms for e in firsts) < min(e.end_ms for e in firsts)

    def to_json(self) -> str:
        return json.dumps(
            {"user_input": self.user_input, "total_ms": round(self.total_ms, 1),
             "entries": [asdict(e) | {"duration_ms": round(e.duration_ms, 1)} for e in self.entries]},
            indent=2, default=str)

    def render(self, width: int = 36) -> str:
        total = max(self.total_ms, 1e-9)
        lines = [f"TRACE  input={self.user_input!r}  total={self.total_ms:.0f}ms",
                 f"{'step':<5}{'grp':<5}{'agent':<16}{'try':<4}{'status':<21}{'start':>6}{'dur':>7}  timeline"]
        for e in self.entries:
            a = min(width - 1, int(e.start_ms / total * width))
            b = min(width, max(a + 1, int(e.end_ms / total * width)))
            bar = " " * a + "#" * (b - a)
            lines.append(f"{e.step:<5}{e.group or '-':<5}{e.agent:<16}{e.attempt:<4}{e.status:<21}"
                         f"{e.start_ms:>5.0f}m{e.duration_ms:>6.0f}m  |{bar:<{width}}|")
            lines.append(f"      in : {e.input_summary}")
            lines.append(f"      out: {e.output_summary}" + (f"   ERROR: {e.error}" if e.error else ""))
        for gid, entries in self.groups().items():
            firsts = [e for e in entries if e.attempt == 1]
            seq = sum(e.duration_ms for e in entries)
            wall = max(e.end_ms for e in entries) - min(e.start_ms for e in entries)
            lines.append(f"group {gid}: {len(firsts)} agents ran concurrently={self.overlaps(gid)}; "
                         f"wall {wall:.0f}ms vs {seq:.0f}ms if run one after another (incl. retries)")
        return "\n".join(lines)
