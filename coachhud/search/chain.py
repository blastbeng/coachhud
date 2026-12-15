"""The search chain: first provider that returns hits wins, inside one budget.

Order matters and is data: ``search.chain`` lists the providers, SearXNG first by
factory default because the user owns that instance, keyless engines last. Each
attempt gets a per-query timeout; the whole lookup (page fetch included) stops at
``search.budget_s``. Every failure is a note, never an exception thrown at the
model: a broken search must not break an answer that could still be useful.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx

from coachhud.config import Config, data_dir
from coachhud.search import keyed, keyless, searxng
from coachhud.search.base import (
    Hit,
    SearchBundle,
    SearchError,
    SearchProvider,
    SearchUnavailable,
    clamp_results,
)
from coachhud.search.cache import SearchCache, hits_from_payload, hits_to_payload
from coachhud.search.page import fetch_page

SEARCH_PROVIDERS = (
    "searxng",
    "searxng-html",
    "duckduckgo",
    "tavily",
    "brave",
    "serper",
    "google-cse",
)
#: Engines that answer without a key. They are the last resort of the chain and they are not
#: a backend on their own: the public endpoints answer a bot challenge to anything that is
#: not a browser, so a chain made only of these reports ``needs setup`` instead of querying.
KEYLESS_PROVIDERS = ("duckduckgo",)
MAX_PAGE_FETCH_SHARE = 0.5  # a page fetch never eats more than half the remaining budget


def search_enabled(config: Config) -> bool:
    """Return True when this request may search: the profile switch wins."""
    profile = config.profiles().get(config.active_profile, {})
    mode = str(profile.get("search", "inherit") or "inherit")
    if mode == "on":
        return True
    if mode == "off":
        return False
    return bool(config.get("search.enabled", False))


@dataclass(frozen=True)
class ProviderSlot:
    """One entry of the chain: a provider, or the reason it is not configured."""

    name: str
    provider: SearchProvider | None = None
    reason: str = ""

    @property
    def usable(self) -> bool:
        """True when the slot can actually be tried."""
        return self.provider is not None

    def describe(self) -> str:
        """Return a one-line state for the doctor and the settings screen."""
        return f"{self.name}: ok" if self.usable else f"{self.name}: {self.reason}"


def build_providers(config: Config, *, client: httpx.Client | None = None) -> list[ProviderSlot]:
    """Resolve ``search.chain`` into slots, folding duplicates and unknown names."""
    chain = config.get("search.chain") or []
    names = [str(name).strip() for name in chain] if isinstance(chain, list) else []
    timeout = float(config.get("search.timeout_s", 8.0))
    url = searxng.searxng_url(config)
    slots: list[ProviderSlot] = []
    seen: set[str] = set()
    for name in names:
        if not name or name in seen:
            continue
        seen.add(name)
        slots.append(_slot(config, name, url=url, timeout=timeout, client=client))
    return slots


def _slot(
    config: Config,
    name: str,
    *,
    url: str,
    timeout: float,
    client: httpx.Client | None,
) -> ProviderSlot:
    if name == "searxng":
        if not url:
            return ProviderSlot(
                name, None, "no SearXNG URL: set search.searxng_url or its env variable"
            )
        try:
            return ProviderSlot(
                name, searxng.SearxngJsonProvider(url, client=client, timeout=timeout)
            )
        except SearchUnavailable as exc:
            return ProviderSlot(name, None, str(exc))
    if name == "searxng-html":
        if not url:
            return ProviderSlot(
                name, None, "no SearXNG URL: set search.searxng_url or its env variable"
            )
        try:
            return ProviderSlot(
                name, searxng.SearxngHtmlProvider(url, client=client, timeout=timeout)
            )
        except SearchUnavailable as exc:
            return ProviderSlot(name, None, str(exc))
    if name == "duckduckgo":
        return ProviderSlot(name, keyless.build(client=client, timeout=timeout))
    try:
        return ProviderSlot(name, keyed.build(config, name, client=client))
    except SearchUnavailable as exc:
        return ProviderSlot(name, None, str(exc))


def default_cache(config: Config) -> SearchCache:
    """Return the cache folder the app uses, capped by the configuration."""
    return SearchCache(
        data_dir() / "search-cache",
        ttl_s=int(config.get("search.cache_ttl_s", 900)),
        max_bytes=int(config.get("search.cache_max_mb", 16)) * 1024 * 1024,
    )


@dataclass
class SearchService:
    """Runs one query through the chain and returns a :class:`SearchBundle`."""

    config: Config
    slots: list[ProviderSlot] = field(default_factory=list)
    cache: SearchCache | None = None
    client: httpx.Client | None = None
    clock: Callable[[], float] = time.monotonic

    def __post_init__(self) -> None:
        if not self.slots:
            self.slots = build_providers(self.config, client=self.client)
        if self.clock is None:  # an injected None must not break the budget
            self.clock = time.monotonic

    @property
    def signature(self) -> str:
        """Return the chain fingerprint used in cache keys."""
        return ",".join(slot.name for slot in self.slots)

    def describe(self) -> str:
        """Return the chain and its state, one line, for ``--doctor``."""
        states = "; ".join(slot.describe() for slot in self.slots) or "empty chain"
        return f"{states}"

    def cache_size(self) -> int:
        """Return the on-disk cache size in bytes, without building a network client."""
        cache = self.cache if self.cache is not None else default_cache(self.config)
        return cache.size_bytes()

    # -------------------------------------------------------------------- search
    def search(
        self,
        query: str,
        *,
        max_results: int | None = None,
        use_cache: bool = True,
    ) -> SearchBundle:
        """Return hits for ``query``: cache first, then the chain, inside the budget."""
        cleaned = " ".join(str(query or "").split())
        if not cleaned:
            raise SearchError("search: the query is empty")
        limit = clamp_results(
            max_results
            if max_results is not None
            else int(self.config.get("search.max_results", 5))
        )
        cache = self.cache if self.cache is not None else default_cache(self.config)
        key = SearchCache.key(self.signature, cleaned, limit)
        if use_cache and cache.ttl_s > 0 and (payload := cache.get(key)) is not None:
            hits = hits_from_payload(payload.get("hits"))
            if hits:
                return SearchBundle(
                    query=cleaned,
                    hits=hits,
                    provider=str(payload.get("provider") or ""),
                    cached=True,
                    page_url=str(payload.get("page_url") or ""),
                    page_text=str(payload.get("page_text") or ""),
                )

        budget = float(self.config.get("search.budget_s", 20.0))
        per_query = float(self.config.get("search.timeout_s", 8.0))
        deadline = self.clock() + budget
        notes: list[str] = []
        for slot in self.slots:
            if slot.provider is None:
                continue
            remaining = deadline - self.clock()
            if remaining <= 0.2:
                notes.append("search budget exhausted before a provider answered")
                break
            timeout = max(0.2, min(per_query, remaining))
            try:
                hits = slot.provider.search(cleaned, limit, timeout=timeout)
            except SearchUnavailable as exc:
                notes.append(str(exc))
                continue
            except SearchError as exc:
                notes.append(str(exc))
                continue
            if not hits:
                notes.append(f"{slot.name}: returned no hits")
                continue
            page_url, page_text = self._page(cleaned, hits, deadline=deadline, notes=notes)
            bundle = SearchBundle(
                query=cleaned,
                hits=tuple(hits[:limit]),
                provider=slot.name,
                page_url=page_url,
                page_text=page_text,
                notes=tuple(notes),
            )
            cache.put(
                key,
                {
                    "provider": bundle.provider,
                    "hits": hits_to_payload(bundle.hits),
                    "page_url": bundle.page_url,
                    "page_text": bundle.page_text,
                },
            )
            return bundle

        if not self.slots:
            notes.append("search.enabled is on but search.chain is empty")
        return SearchBundle(query=cleaned, notes=tuple(notes))

    def _page(
        self,
        query: str,
        hits: list[Hit],
        *,
        deadline: float,
        notes: list[str],
    ) -> tuple[str, str]:
        """Fetch the top page when configured, with the share of budget left."""
        if not self.config.get("search.fetch_top_result", True) or not hits:
            return "", ""
        remaining = deadline - self.clock()
        if remaining <= 0.5:
            notes.append("no time left to fetch the top page")
            return "", ""
        timeout = max(0.5, min(remaining * MAX_PAGE_FETCH_SHARE, remaining))
        try:
            text = fetch_page(
                hits[0].url,
                client=self.client,
                timeout=timeout,
                max_bytes=int(self.config.get("search.fetch_max_bytes", 400_000)),
                char_cap=int(self.config.get("search.fetch_char_cap", 4000)),
            )
        except SearchError as exc:
            notes.append(str(exc))
            return "", ""
        return hits[0].url, text


__all__ = [
    "KEYLESS_PROVIDERS",
    "SEARCH_PROVIDERS",
    "ProviderSlot",
    "SearchService",
    "build_providers",
    "default_cache",
    "search_enabled",
]
