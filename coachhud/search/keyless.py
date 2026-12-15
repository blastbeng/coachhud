"""Keyless fallback: DuckDuckGo's HTML endpoint, parsed, never scraped for more.

It is the last resort of the chain: public, no account, no key. The endpoint is
a public web page, not private infrastructure, so it lives here as a constant and
is documented; the provider is skipped when the page comes back unusable instead
of retrying in a loop.
"""

from __future__ import annotations

import httpx

from coachhud.search.base import Hit, SearchError, SearchUnavailable, make_client
from coachhud.search.htmlparse import extract_results

DUCKDUCKGO_HTML = "https://html.duckduckgo.com/html/"
MAX_PAGE_CHARS = 400_000

#: What the engine sends when it decides the caller is a robot rather than a browser: HTTP
#: 202 with an ``anomaly-modal`` interstitial. It is not a parser bug and must not be
#: reported as one — the honest answer is that this engine is not a usable backend.
CHALLENGE_MARKERS = ("anomaly-modal", "challenge-form", "bots use duckduckgo")


class DuckDuckGoProvider:
    """``GET https://html.duckduckgo.com/html/`` with a plain query string."""

    name = "duckduckgo"

    def __init__(self, *, client: httpx.Client | None = None, timeout: float = 8.0) -> None:
        self._client = client
        self.timeout = timeout

    def search(self, query: str, max_results: int, *, timeout: float | None = None) -> list[Hit]:
        """Return the hits the HTML page lists, in page order."""
        client = self._client or make_client()
        try:
            response = client.get(
                DUCKDUCKGO_HTML,
                params={"q": query, "kl": "wt-wt"},
                timeout=timeout or self.timeout,
            )
        except httpx.HTTPError as exc:
            raise SearchError(f"{self.name}: cannot reach the engine: {exc}") from exc
        if response.status_code >= 400:
            raise SearchError(f"{self.name}: the engine answered HTTP {response.status_code}")
        page = response.text[:MAX_PAGE_CHARS]
        hits = extract_results(page, max_results=max_results)
        if not hits:
            lowered = page.lower()
            if response.status_code == 202 or any(
                marker in lowered for marker in CHALLENGE_MARKERS
            ):
                raise SearchUnavailable(
                    f"{self.name}: the engine answered a bot challenge instead of results "
                    f"(HTTP {response.status_code}); a keyless engine is not a backend — set "
                    "search.searxng_url or a keyed provider"
                )
            raise SearchError(
                f"{self.name}: no result block on the page; the engine may have changed its markup"
            )
        return hits


def build(*, client: httpx.Client | None = None, timeout: float = 8.0) -> DuckDuckGoProvider:
    """Return the keyless provider; it is always available."""
    return DuckDuckGoProvider(client=client, timeout=timeout)


__all__ = ["DUCKDUCKGO_HTML", "DuckDuckGoProvider", "build"]
