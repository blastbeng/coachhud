"""Per-session spend, and the cap that stops the next request.

A paid provider has no ceiling of its own, so one session keeps what it has spent —
tokens and requests, per provider id — and refuses the next ask once the configured
cap is reached, instead of overrunning it silently. ``0`` means unlimited, which is
what the configuration range already implies, and the counters reset when the app
starts again.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from coachhud import i18n
from coachhud.config import Config
from coachhud.providers import ProviderError, Usage

TOKENS_KEY = "provider.budget_tokens_per_session"
REQUESTS_KEY = "provider.budget_requests_per_session"
DEFAULT_TOKENS_CAP = 200_000
UNLIMITED = 0


class BudgetExceeded(ProviderError):
    """The session cap is spent; the next ask would overrun it."""


@dataclass
class Spend:
    """What one provider has cost so far in this session."""

    tokens: int = 0
    requests: int = 0

    def describe(self) -> str:
        """Return the counters as one readable fragment."""
        return i18n.tr("budget.spend", tokens=f"{self.tokens:,}", requests=f"{self.requests:,}")


@dataclass
class SessionBudget:
    """The counters of one session, with the caps that stop them."""

    tokens_cap: int = DEFAULT_TOKENS_CAP
    requests_cap: int = UNLIMITED
    spend: dict[str, Spend] = field(default_factory=dict)

    @classmethod
    def from_config(cls, config: Config) -> SessionBudget:
        """Return a fresh session budget with the caps of ``config``."""
        return cls().apply(config)

    def apply(self, config: Config) -> SessionBudget:
        """Re-read the caps from ``config``, keeping the counters of this session.

        A saved configuration must take effect without a restart, and losing the spend
        on every save would make the cap unenforceable.
        """
        self.tokens_cap = _cap(config.get(TOKENS_KEY, DEFAULT_TOKENS_CAP))
        self.requests_cap = _cap(config.get(REQUESTS_KEY, UNLIMITED))
        return self

    def for_provider(self, provider: str) -> Spend:
        """Return the counters of ``provider``, creating them on first use."""
        return self.spend.setdefault(provider or "unknown", Spend())

    def check(self, provider: str) -> None:
        """Raise :class:`BudgetExceeded` when the next ask would pass a cap."""
        spent = self.for_provider(provider)
        if self.requests_cap and spent.requests >= self.requests_cap:
            raise BudgetExceeded(self._message(provider))
        if self.tokens_cap and spent.tokens >= self.tokens_cap:
            raise BudgetExceeded(self._message(provider))

    def record(self, provider: str, usage: Usage | None = None, *, requests: int = 1) -> Spend:
        """Add one completed request, and the usage the provider reported, to the session."""
        spent = self.for_provider(provider)
        spent.requests += max(0, requests)
        if usage is not None:
            spent.tokens += max(0, usage.total_tokens)
        return spent

    def describe(self, provider: str) -> str:
        """Return the spend of ``provider`` against its caps, for the status line."""
        spent = self.for_provider(provider)
        unlimited = i18n.tr("budget.unlimited")
        tokens = f"{self.tokens_cap:,}" if self.tokens_cap else unlimited
        requests = f"{self.requests_cap:,}" if self.requests_cap else unlimited
        return i18n.tr(
            "budget.session",
            tokens=f"{spent.tokens:,}",
            token_cap=tokens,
            requests=f"{spent.requests:,}",
            request_cap=requests,
            provider=provider or "unknown",
        )

    def caps(self) -> str:
        """Return what the two caps are, and when the counters forget about them."""
        tokens = self._cap_text(self.tokens_cap, "tokens")
        requests = self._cap_text(self.requests_cap, "requests")
        return f"{tokens}, {requests} per session (per provider, reset when the app starts)"

    def reset(self) -> None:
        """Forget every counter, as a new session would."""
        self.spend.clear()

    @staticmethod
    def _cap_text(cap: int, unit: str) -> str:
        return f"{cap:,} {unit}" if cap else f"unlimited {unit}"

    def _message(self, provider: str) -> str:
        """Return why the next request is refused, naming the numbers and the two keys.

        The sentence is translated, so nothing downstream may read it looking for an English
        word: the budget pause is recognised by the exception class, never by this text.
        """
        return i18n.tr(
            "budget.exhausted",
            session=self.describe(provider),
            tokens_key=TOKENS_KEY,
            requests_key=REQUESTS_KEY,
        )


def _cap(value: object) -> int:
    """Return a cap as a non-negative integer; ``0`` keeps its meaning of unlimited."""
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return UNLIMITED


__all__ = [
    "DEFAULT_TOKENS_CAP",
    "REQUESTS_KEY",
    "TOKENS_KEY",
    "UNLIMITED",
    "BudgetExceeded",
    "SessionBudget",
    "Spend",
]
