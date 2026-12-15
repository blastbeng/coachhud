"""Web search: an opt-in chain whose output is always untrusted data.

The package owns the network call and nothing else. It never sees a screenshot,
never sees a provider key for the model, and never formats a system prompt: it
returns hits, a chain state and, when allowed, the text of the top page. The
pipeline fences that text with :func:`coachhud.security.fence` before the model
reads a character of it.
"""

from __future__ import annotations

from coachhud.search.base import (
    DEFAULT_MAX_RESULTS,
    HARD_MAX_RESULTS,
    Hit,
    SearchBundle,
    SearchError,
    SearchProvider,
    SearchUnavailable,
)
from coachhud.search.cache import SearchCache
from coachhud.search.chain import (
    KEYLESS_PROVIDERS,
    SEARCH_PROVIDERS,
    ProviderSlot,
    SearchService,
    build_providers,
    default_cache,
    search_enabled,
)
from coachhud.search.page import fetch_page

__all__ = [
    "DEFAULT_MAX_RESULTS",
    "HARD_MAX_RESULTS",
    "KEYLESS_PROVIDERS",
    "SEARCH_PROVIDERS",
    "Hit",
    "ProviderSlot",
    "SearchBundle",
    "SearchCache",
    "SearchError",
    "SearchProvider",
    "SearchService",
    "SearchUnavailable",
    "build_providers",
    "default_cache",
    "fetch_page",
    "search_enabled",
]
