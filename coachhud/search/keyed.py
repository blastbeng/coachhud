"""Optional keyed search APIs: Tavily, Brave, Serper and Google CSE.

They are off unless the user has a key, which is read from an environment
variable named in the configuration (``search.<provider>_api_key_env``) — the key
itself is never written to the config file, the repo or a log. A provider without
a key is reported as unavailable, so the chain moves on without a warning noise.
"""

from __future__ import annotations

import os
from collections.abc import Callable

import httpx

from coachhud.config import Config
from coachhud.search.base import Hit, SearchError, SearchUnavailable, hits_from, make_client

TAVILY_ENDPOINT = "https://api.tavily.com/search"
BRAVE_ENDPOINT = "https://api.search.brave.com/res/v1/web/search"
SERPER_ENDPOINT = "https://google.serper.dev/search"
GOOGLE_CSE_ENDPOINT = "https://www.googleapis.com/customsearch/v1"

KEY_FIELDS = {
    "tavily": "search.tavily_api_key_env",
    "brave": "search.brave_api_key_env",
    "serper": "search.serper_api_key_env",
    "google-cse": "search.google_cse_api_key_env",
}


def api_key(config: Config, name: str) -> str:
    """Return the key from the configured environment variable, or an empty string."""
    env_name = str(config.get(KEY_FIELDS[name], "") or "").strip()
    return os.environ.get(env_name, "").strip() if env_name else ""


class _KeyedProvider:
    """Shared HTTP behaviour for the keyed APIs."""

    name = ""

    def __init__(
        self, key: str, *, client: httpx.Client | None = None, timeout: float = 8.0
    ) -> None:
        if not key:
            raise SearchUnavailable(f"{self.name}: no API key is configured")
        self._key = key
        self._client = client
        self.timeout = timeout

    def _get(
        self,
        url: str,
        *,
        params: dict[str, str],
        headers: dict[str, str],
        timeout: float | None,
    ) -> dict:
        return self._request("get", url, params=params, headers=headers, timeout=timeout)

    def _post(
        self,
        url: str,
        *,
        payload: dict,
        headers: dict[str, str],
        timeout: float | None,
    ) -> dict:
        return self._request("post", url, json=payload, headers=headers, timeout=timeout)

    def _request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, str] | None = None,
        json: dict | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> dict:
        client = self._client or make_client()
        try:
            response = client.request(
                method,
                url,
                timeout=timeout or self.timeout,
                headers={"accept": "application/json", **(headers or {})},
                params=params,
                json=json,
            )
        except httpx.HTTPError as exc:
            raise SearchError(f"{self.name}: cannot reach the API: {exc}") from exc
        if response.status_code in (401, 403):
            raise SearchUnavailable(
                f"{self.name}: the API rejected the key (HTTP {response.status_code})"
            )
        if response.status_code == 429:
            raise SearchError(f"{self.name}: rate limited by the API (HTTP 429)")
        if response.status_code >= 400:
            raise SearchError(f"{self.name}: the API answered HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise SearchError(f"{self.name}: the API did not return JSON") from exc
        return payload if isinstance(payload, dict) else {}


class TavilyProvider(_KeyedProvider):
    """Tavily: ``POST /search`` with the key in the body."""

    name = "tavily"

    def search(self, query: str, max_results: int, *, timeout: float | None = None) -> list[Hit]:
        """Return Tavily's results."""
        data = self._post(
            TAVILY_ENDPOINT,
            payload={
                "api_key": self._key,
                "query": query,
                "max_results": max_results,
                "search_depth": "basic",
                "include_answer": False,
            },
            headers={"content-type": "application/json"},
            timeout=timeout,
        )
        return hits_from(
            data.get("results") or [],
            max_results=max_results,
            url_key="url",
            title_key="title",
            snippet_key="content",
        )


class BraveProvider(_KeyedProvider):
    """Brave Search: subscription token in a header."""

    name = "brave"

    def search(self, query: str, max_results: int, *, timeout: float | None = None) -> list[Hit]:
        """Return Brave's web results."""
        data = self._get(
            BRAVE_ENDPOINT,
            params={"q": query, "count": str(max_results)},
            headers={"x-subscription-token": self._key},
            timeout=timeout,
        )
        web = data.get("web")
        entries = web.get("results") if isinstance(web, dict) else None
        return hits_from(
            entries or [],
            max_results=max_results,
            url_key="url",
            title_key="title",
            snippet_key="description",
        )


class SerperProvider(_KeyedProvider):
    """Serper: ``POST /search`` with the key in ``x-api-key``."""

    name = "serper"

    def search(self, query: str, max_results: int, *, timeout: float | None = None) -> list[Hit]:
        """Return Serper's organic results."""
        data = self._post(
            SERPER_ENDPOINT,
            payload={"q": query, "num": max_results},
            headers={"x-api-key": self._key, "content-type": "application/json"},
            timeout=timeout,
        )
        return hits_from(
            data.get("organic") or [],
            max_results=max_results,
            url_key="link",
            title_key="title",
            snippet_key="snippet",
        )


class GoogleCseProvider(_KeyedProvider):
    """Google Programmable Search: key plus engine id."""

    name = "google-cse"

    def __init__(
        self,
        key: str,
        engine_id: str,
        *,
        client: httpx.Client | None = None,
        timeout: float = 8.0,
    ) -> None:
        super().__init__(key, client=client, timeout=timeout)
        self.engine_id = engine_id

    def search(self, query: str, max_results: int, *, timeout: float | None = None) -> list[Hit]:
        """Return Google CSE items."""
        data = self._get(
            GOOGLE_CSE_ENDPOINT,
            params={
                "key": self._key,
                "cx": self.engine_id,
                "q": query,
                "num": str(max_results),
            },
            headers={},
            timeout=timeout,
        )
        return hits_from(
            data.get("items") or [],
            max_results=max_results,
            url_key="link",
            title_key="title",
            snippet_key="snippet",
        )


def build(config: Config, name: str, *, client: httpx.Client | None = None) -> _KeyedProvider:
    """Return the keyed provider ``name`` or raise :class:`SearchUnavailable`."""
    timeout = float(config.get("search.timeout_s", 8.0))
    key = api_key(config, name)
    if name == "google-cse":
        engine_id = str(config.get("search.google_cse_cx", "") or "").strip()
        if not engine_id:
            raise SearchUnavailable("google-cse: set search.google_cse_cx to the engine id")
        return GoogleCseProvider(key, engine_id, client=client, timeout=timeout)
    builders: dict[str, Callable[..., _KeyedProvider]] = {
        "tavily": TavilyProvider,
        "brave": BraveProvider,
        "serper": SerperProvider,
    }
    builder = builders.get(name)
    if builder is None:
        raise SearchUnavailable(f"{name}: unknown search provider")
    return builder(key, client=client, timeout=timeout)


__all__ = [
    "BRAVE_ENDPOINT",
    "GOOGLE_CSE_ENDPOINT",
    "KEY_FIELDS",
    "SERPER_ENDPOINT",
    "TAVILY_ENDPOINT",
    "BraveProvider",
    "GoogleCseProvider",
    "SerperProvider",
    "TavilyProvider",
    "api_key",
    "build",
]
