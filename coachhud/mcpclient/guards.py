"""Guards around a tool call: budget, cap and truncation.

The numbers come from the configuration and are enforced here, not trusted to the
model: a request may run at most ``mcp.max_tool_iterations`` rounds, the session at
most ``mcp.max_calls_per_hour`` calls, one call at most
``min(mcp.call_timeout_s, server.timeout_s)`` seconds, and one output at most the smaller of the
server cap and
``mcp.output_char_cap`` characters. A truncated output says so, visibly.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

HOUR_S = 3600.0


def truncate(text: str, cap: int) -> tuple[str, bool]:
    """Return the text capped at ``cap`` characters and whether it was cut."""
    if cap <= 0 or len(text) <= cap:
        return text, False
    kept = text[:cap]
    if " " in kept[cap // 2 :]:
        kept = kept.rsplit(" ", 1)[0]
    return f"{kept}\n… [truncated: {len(text)} characters, kept {cap}]", True


@dataclass
class CallBudget:
    """A sliding one-hour window of tool calls, shared by every server."""

    max_per_hour: int
    clock: Callable[[], float] = time.monotonic
    _stamps: deque[float] = field(default_factory=deque)

    def _prune(self, now: float) -> None:
        while self._stamps and now - self._stamps[0] > HOUR_S:
            self._stamps.popleft()

    def used(self) -> int:
        """Return how many calls happened in the last hour."""
        self._prune(self.clock())
        return len(self._stamps)

    def remaining(self) -> int:
        """Return how many calls are still allowed in this hour."""
        return max(0, self.max_per_hour - self.used())

    def take(self) -> bool:
        """Reserve one call; False when the hourly budget is exhausted."""
        now = self.clock()
        self._prune(now)
        if self.max_per_hour <= 0 or len(self._stamps) >= self.max_per_hour:
            return False
        self._stamps.append(now)
        return True

    def describe(self) -> str:
        """Return a one-line state for the doctor and the settings panel."""
        return f"{self.used()}/{self.max_per_hour} calls in the last hour"


__all__ = ["HOUR_S", "CallBudget", "truncate"]
