"""The search contract: one hit shape, one provider interface, one bundle.

Every provider — SearXNG, a keyless engine, a keyed API — answers with the same
``list[Hit]``. The chain picks the first provider that returns something, records
where the hits came from and hands back a :class:`SearchBundle` the pipeline can
fence as untrusted data. Nothing here formats a prompt or talks to a model.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

import httpx

from coachhud import __version__

DEFAULT_MAX_RESULTS = 5
HARD_MAX_RESULTS = 10
MAX_TEXT_CHARS = 400_000
USER_AGENT = f"CoachHUD/{__version__} (+https://github.com/blastbeng/coachhud)"


class SearchError(RuntimeError):
    """A provider failed; the message says which one and what to check."""


class SearchUnavailable(SearchError):
    """A provider is not configured for this machine, so the chain skips it."""


@dataclass(frozen=True)
class Hit:
    """One search result, already reduced to what the model may read."""

    title: str
    url: str
    snippet: str = ""

    def lines(self) -> list[str]:
        """Return the hit as plain text lines, URL on its own line."""
        lines = [self.title.strip() or self.url]
        lines.append(self.url)
        if self.snippet.strip():
            lines.append(self.snippet.strip())
        return lines


@dataclass(frozen=True)
class SearchBundle:
    """Everything one query returned, including how it was obtained."""

    query: str
    hits: tuple[Hit, ...] = ()
    provider: str = ""
    cached: bool = False
    page_url: str = ""
    page_text: str = ""
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def empty(self) -> bool:
        """True when no provider returned a usable hit."""
        return not self.hits

    def describe(self) -> str:
        """Return a one-line summary for the CLI, the log and ``--doctor``."""
        source = self.provider or "none"
        if self.cached:
            source += " (cached)"
        page = f", page {len(self.page_text)} chars" if self.page_text else ""
        return f"{len(self.hits)} hit(s) from {source} for {self.query!r}{page}"

    def text(self) -> str:
        """Return the plain-text rendering injected into the prompt."""
        lines = [f"query: {self.query}", f"provider: {self.provider or 'none'}"]
        if self.cached:
            lines.append("served from the local cache")
        for index, hit in enumerate(self.hits, start=1):
            body = hit.lines()
            lines.append(f"{index}. {body[0]}")
            lines.extend(f"   {line}" for line in body[1:])
        if self.page_text:
            lines.append(f"page: {self.page_url}")
            lines.extend(f"   {line}" for line in self.page_text.splitlines())
        if self.notes:
            lines.extend(f"note: {note}" for note in self.notes)
        return "\n".join(lines)


@runtime_checkable
class SearchProvider(Protocol):
    """A single search source."""

    name: str

    def search(self, query: str, max_results: int, *, timeout: float | None = None) -> list[Hit]:
        """Return up to ``max_results`` hits, or raise :class:`SearchError`."""


def clamp_results(value: int | None) -> int:
    """Return a usable hit count: at least one, never above the hard cap."""
    if not value or value < 1:
        return DEFAULT_MAX_RESULTS
    return min(int(value), HARD_MAX_RESULTS)


def make_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """Return the HTTP client every provider shares: redirects on, one user agent."""
    return httpx.Client(
        transport=transport,
        follow_redirects=True,
        headers={"user-agent": USER_AGENT, "accept-language": "en"},
    )


def is_http_url(url: str) -> bool:
    """True for an absolute http(s) URL; everything else is dropped."""
    return url.startswith("http://") or url.startswith("https://")


def require_http_url(url: str, *, label: str) -> str:
    """Return ``url`` without its trailing slash, or raise a fixable error."""
    cleaned = url.strip().rstrip("/")
    if not cleaned:
        raise SearchUnavailable(f"{label}: no endpoint is configured")
    if not is_http_url(cleaned):
        raise SearchUnavailable(f"{label}: {cleaned!r} is not an http(s) URL")
    return cleaned


def normalise(text: object, *, limit: int = 400) -> str:
    """Collapse whitespace in a snippet and cap it, so a hit stays one paragraph."""
    collapsed = " ".join(str(text or "").split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[:limit].rsplit(" ", 1)[0].rstrip(" ,;:.") + "…"


def hits_from(
    entries: Sequence[object], *, max_results: int, url_key: str, title_key: str, snippet_key: str
) -> list[Hit]:
    """Build hits from a provider's result list, skipping entries without a URL."""
    hits: list[Hit] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        url = str(entry.get(url_key) or "").strip()
        if not is_http_url(url):
            continue
        hits.append(
            Hit(
                title=normalise(entry.get(title_key) or url, limit=200),
                url=url,
                snippet=normalise(entry.get(snippet_key)),
            )
        )
        if len(hits) >= max_results:
            break
    return hits


__all__ = [
    "DEFAULT_MAX_RESULTS",
    "HARD_MAX_RESULTS",
    "MAX_TEXT_CHARS",
    "USER_AGENT",
    "Hit",
    "SearchBundle",
    "SearchError",
    "SearchProvider",
    "SearchUnavailable",
    "clamp_results",
    "hits_from",
    "is_http_url",
    "make_client",
    "normalise",
    "require_http_url",
]
