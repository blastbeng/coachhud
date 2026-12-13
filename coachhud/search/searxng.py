"""SearXNG: the JSON API first, the HTML page as fallback.

A SearXNG instance is the preferred source because it needs no key and the user
owns it. The base URL is never committed: it comes from ``search.searxng_url`` or
the configured environment variable, and the docs only ever show
``<searxng-url>``. When the instance refuses ``format=json`` the HTML provider
reads the same page instead of failing the chain.
"""

from __future__ import annotations

import os

import httpx

from coachhud.config import Config
from coachhud.search.base import (
    Hit,
    SearchError,
    SearchUnavailable,
    make_client,
    require_http_url,
)
from coachhud.search.htmlparse import extract_results

MAX_PAGE_CHARS = 400_000


def searxng_url(config: Config) -> str:
    """Return the configured instance URL, falling back to the environment."""
    url = str(config.get("search.searxng_url", "") or "").strip()
    if url:
        return url
    env_name = str(config.get("search.searxng_url_env", "COACH_SEARXNG_URL") or "").strip()
    if not env_name:
        return ""
    return os.environ.get(env_name, "").strip()


class SearxngJsonProvider:
    """``GET /search?format=json`` on a SearXNG instance the user runs."""

    name = "searxng"
    wants_json = True

    def __init__(
        self,
        base_url: str,
        *,
        client: httpx.Client | None = None,
        timeout: float = 8.0,
    ) -> None:
        self.base_url = require_http_url(base_url, label=self.name)
        self._client = client
        self.timeout = timeout

    @property
    def endpoint(self) -> str:
        """Return the search endpoint of the instance."""
        return f"{self.base_url}/search"

    def search(self, query: str, max_results: int, *, timeout: float | None = None) -> list[Hit]:
        """Return the first ``max_results`` hits, or raise :class:`SearchError`."""
        client = self._client or make_client()
        params = {"q": query, "safesearch": "1"}
        if self.wants_json:
            params["format"] = "json"
        try:
            response = client.get(self.endpoint, params=params, timeout=timeout or self.timeout)
        except httpx.HTTPError as exc:
            raise SearchError(f"{self.name}: cannot reach the instance: {exc}") from exc

        if response.status_code in (401, 403):
            raise SearchUnavailable(
                f"{self.name}: the instance refused the request (HTTP {response.status_code}); "
                "enable the json format in its settings.yml or use the searxng-html provider"
            )
        if response.status_code >= 400:
            raise SearchError(f"{self.name}: the instance answered HTTP {response.status_code}")
        return self._parse(response, max_results)

    def _parse(self, response: httpx.Response, max_results: int) -> list[Hit]:
        if self.wants_json:
            try:
                payload = response.json()
            except ValueError as exc:
                raise SearchError(
                    f"{self.name}: the instance did not return JSON; "
                    "use the searxng-html provider or enable format=json"
                ) from exc
            results = payload.get("results") if isinstance(payload, dict) else None
            return _hits_from_searxng(results, max_results)
        return extract_results(response.text[:MAX_PAGE_CHARS], max_results=max_results)


class SearxngHtmlProvider(SearxngJsonProvider):
    """Read the HTML result page of the same instance, for instances without JSON."""

    name = "searxng-html"
    wants_json = False


def _hits_from_searxng(results: object, max_results: int) -> list[Hit]:
    hits: list[Hit] = []
    if not isinstance(results, list):
        return hits
    for entry in results:
        if not isinstance(entry, dict):
            continue
        url = str(entry.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            continue
        hits.append(
            Hit(
                title=_snippet(entry.get("title"), 200) or url,
                url=url,
                snippet=_snippet(entry.get("content"), 400),
            )
        )
        if len(hits) >= max_results:
            break
    return hits


def _snippet(value: object, limit: int) -> str:
    collapsed = " ".join(str(value or "").split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[:limit].rsplit(" ", 1)[0].rstrip(" ,;:.") + "…"


def build(config: Config, *, client: httpx.Client | None = None) -> list[SearxngJsonProvider]:
    """Return both SearXNG providers, or an empty list when no URL is configured."""
    url = searxng_url(config)
    if not url:
        return []
    timeout = float(config.get("search.timeout_s", 8.0))
    return [
        SearxngJsonProvider(url, client=client, timeout=timeout),
        SearxngHtmlProvider(url, client=client, timeout=timeout),
    ]


__all__ = ["SearxngHtmlProvider", "SearxngJsonProvider", "build", "searxng_url"]
