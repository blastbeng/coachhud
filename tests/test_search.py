"""Web search: parsers, providers, chain, cache and page fetch, all offline.

Every network hop is an injected ``httpx.MockTransport``: the fixtures here are
the shapes real engines and APIs return, so the chain logic is exercised without
touching the internet.
"""

from __future__ import annotations

import json

import httpx
import pytest

from coachhud.config import Config
from coachhud.search import (
    Hit,
    SearchBundle,
    SearchCache,
    SearchError,
    SearchService,
    SearchUnavailable,
    build_providers,
    keyed,
    keyless,
    search_enabled,
    searxng,
)
from coachhud.search.chain import ProviderSlot
from coachhud.search.htmlparse import extract_results, html_to_text, unwrap_href
from coachhud.search.page import fetch_page

SEARXNG_HTML = """
<html><body>
<article class="result result-default">
  <a class="url_header" href="https://example.com/a"><span class="url_wrapper">example.com</span></a>
  <h3><a href="https://example.com/a">First <b>result</b></a></h3>
  <p class="content">A snippet about the first result.</p>
</article>
<article class="result result-default">
  <h3><a href="https://example.org/b">Second result</a></h3>
  <p class="content">Second snippet.</p>
</article>
</body></html>
"""

DUCKDUCKGO_HTML = """
<div class="result results_links results_links_deep web-result">
 <div class="links_main links_deep result__body">
  <h2 class="result__title">
    <a rel="nofollow" class="result__a"
       href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.net%2Fc&amp;rut=abc">Engine <b>hit</b></a>
  </h2>
  <a class="result__snippet"
     href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.net%2Fc">Snippet text here.</a>
 </div>
</div>
<div class="result results_links web-result">
  <h2 class="result__title"><a class="result__a" href="https://duckduckgo.com/y.js?ad=1">Ad</a></h2>
</div>
"""


def client_for(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


def config_with(**search: object) -> Config:
    config = Config.defaults()
    config.data["search"].update(search)
    config.require_valid()
    return config


class FakeProvider:
    """A provider that returns hits or raises, and counts its calls."""

    def __init__(self, name: str, hits: list[Hit] | None = None, error: Exception | None = None):
        self.name = name
        self._hits = hits or []
        self._error = error
        self.calls = 0
        self.queries: list[str] = []

    def search(self, query, max_results, *, timeout=None):
        self.calls += 1
        self.queries.append(query)
        if self._error is not None:
            raise self._error
        return self._hits[:max_results]


def service_with(
    providers: list[FakeProvider],
    *,
    cache: SearchCache | None = None,
    config: Config | None = None,
    clock=None,
) -> SearchService:
    slots = [ProviderSlot(provider.name, provider) for provider in providers]
    return SearchService(
        config or config_with(fetch_top_result=False),
        slots=slots,
        cache=cache or SearchCache(_unused_dir(), ttl_s=0),
        clock=clock,
    )


def _unused_dir():
    import tempfile
    from pathlib import Path

    return Path(tempfile.mkdtemp(prefix="coachhud-search-test-"))


# ------------------------------------------------------------------ html parsing
def test_searxng_html_result_blocks_are_read() -> None:
    hits = extract_results(SEARXNG_HTML, max_results=5)
    assert [hit.url for hit in hits] == ["https://example.com/a", "https://example.org/b"]
    assert hits[0].title == "First result"
    assert hits[0].snippet == "A snippet about the first result."
    assert hits[1].title == "Second result"


def test_duckduckgo_redirects_are_unwrapped_and_ads_dropped() -> None:
    hits = extract_results(DUCKDUCKGO_HTML, max_results=5)
    assert len(hits) == 1
    assert hits[0].url == "https://example.net/c"
    assert hits[0].title == "Engine hit"
    assert hits[0].snippet == "Snippet text here."


def test_unwrap_href_rejects_internal_and_non_http() -> None:
    assert unwrap_href("javascript:alert(1)") == ""
    assert unwrap_href("/relative/path") == ""
    assert unwrap_href("https://duckduckgo.com/settings") == ""
    assert unwrap_href("https://example.com/ok") == "https://example.com/ok"


def test_html_to_text_drops_scripts_and_keeps_paragraphs() -> None:
    text = html_to_text(
        "<html><head><style>x{}</style></head><body><script>bad()</script>"
        "<h1>Title</h1><p>One   two</p><div>Three</div></body></html>"
    )
    assert text == "Title\nOne two\nThree"


def test_result_limit_is_respected() -> None:
    assert len(extract_results(SEARXNG_HTML, max_results=1)) == 1


# ------------------------------------------------------------------------ searxng
def test_searxng_json_provider_reads_hits_and_skips_bad_urls() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return httpx.Response(
            200,
            json={
                "results": [
                    {"title": "A", "url": "https://example.com/a", "content": "alpha"},
                    {"title": "B", "url": "not-a-url", "content": "skipped"},
                    {"title": "C", "url": "https://example.com/c", "content": "gamma"},
                ]
            },
        )

    provider = searxng.SearxngJsonProvider("https://searx.example.com", client=client_for(handler))
    hits = provider.search("build", 5)
    assert [hit.url for hit in hits] == ["https://example.com/a", "https://example.com/c"]
    assert "format=json" in seen["url"]
    assert seen["url"].startswith("https://searx.example.com/search?")


def test_searxng_refusing_json_is_unavailable_and_html_takes_over() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "format=json" in str(request.url):
            return httpx.Response(403, text="json disabled")
        return httpx.Response(200, text=SEARXNG_HTML, headers={"content-type": "text/html"})

    client = client_for(handler)
    json_provider = searxng.SearxngJsonProvider("https://searx.example.com", client=client)
    html_provider = searxng.SearxngHtmlProvider("https://searx.example.com", client=client)
    service = SearchService(
        config_with(fetch_top_result=False),
        slots=[ProviderSlot("searxng", json_provider), ProviderSlot("searxng-html", html_provider)],
        cache=SearchCache(_unused_dir(), ttl_s=0),
    )
    bundle = service.search("build")
    assert bundle.provider == "searxng-html"
    assert len(bundle.hits) == 2
    assert any("refused" in note for note in bundle.notes)


def test_searxng_without_a_url_is_reported_not_raised() -> None:
    config = config_with(chain=["searxng", "duckduckgo"])
    slots = build_providers(config)
    assert slots[0].usable is False
    assert "no SearXNG URL" in slots[0].reason
    assert slots[1].usable is True


def test_searxng_url_comes_from_the_environment(monkeypatch) -> None:
    monkeypatch.setenv("COACH_SEARXNG_URL", "https://from-env.example.com")
    config = config_with(chain=["searxng"])
    assert build_providers(config)[0].usable is True


# ---------------------------------------------------------------------- keyless
def test_duckduckgo_provider_parses_the_page() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "q=build" in str(request.url)
        return httpx.Response(200, text=DUCKDUCKGO_HTML, headers={"content-type": "text/html"})

    provider = keyless.DuckDuckGoProvider(client=client_for(handler))
    hits = provider.search("build", 5)
    assert len(hits) == 1 and hits[0].url == "https://example.net/c"


def test_duckduckgo_without_results_is_a_search_error() -> None:
    provider = keyless.build(client=client_for(lambda request: httpx.Response(200, text="<html/>")))
    with pytest.raises(SearchError, match="no result block"):
        provider.search("build", 5)


# ------------------------------------------------------------------------ keyed
def test_tavily_sends_the_key_in_the_body(monkeypatch) -> None:
    monkeypatch.setenv("COACH_TAVILY_KEY", "tv-secret")
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        seen["url"] = str(request.url)
        return httpx.Response(
            200,
            json={"results": [{"title": "T", "url": "https://example.com/t", "content": "c"}]},
        )

    provider = keyed.build(config_with(), "tavily", client=client_for(handler))
    hits = provider.search("build", 3)
    assert hits[0].url == "https://example.com/t"
    assert seen["url"] == keyed.TAVILY_ENDPOINT
    assert seen["body"]["api_key"] == "tv-secret"
    assert seen["body"]["query"] == "build"


def test_brave_sends_the_subscription_header(monkeypatch) -> None:
    monkeypatch.setenv("COACH_BRAVE_KEY", "brave-secret")
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["headers"] = dict(request.headers)
        return httpx.Response(
            200,
            json={
                "web": {
                    "results": [{"title": "B", "url": "https://example.com/b", "description": "d"}]
                }
            },
        )

    provider = keyed.build(config_with(), "brave", client=client_for(handler))
    assert provider.search("build", 3)[0].title == "B"
    assert seen["headers"]["x-subscription-token"] == "brave-secret"


def test_serper_and_google_cse_parse_organic_results(monkeypatch) -> None:
    monkeypatch.setenv("COACH_SERPER_KEY", "serper-secret")
    monkeypatch.setenv("COACH_GOOGLE_CSE_KEY", "cse-secret")
    payloads = {
        keyed.SERPER_ENDPOINT: {
            "organic": [{"title": "S", "link": "https://example.com/s", "snippet": "x"}]
        },
        keyed.GOOGLE_CSE_ENDPOINT: {
            "items": [{"title": "G", "link": "https://example.com/g", "snippet": "y"}]
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payloads[str(request.url).split("?")[0]])

    config = config_with(google_cse_cx="engine-id")
    client = client_for(handler)
    assert keyed.build(config, "serper", client=client).search("q", 2)[0].url.endswith("/s")
    cse = keyed.build(config, "google-cse", client=client)
    assert cse.search("q", 2)[0].title == "G"
    assert cse.engine_id == "engine-id"


def test_keyed_provider_without_a_key_is_unavailable(monkeypatch) -> None:
    monkeypatch.delenv("COACH_SERPER_KEY", raising=False)
    with pytest.raises(SearchUnavailable, match="no API key"):
        keyed.build(config_with(), "serper")


def test_rejected_key_is_unavailable(monkeypatch) -> None:
    monkeypatch.setenv("COACH_TAVILY_KEY", "wrong")
    provider = keyed.build(
        config_with(), "tavily", client=client_for(lambda request: httpx.Response(401))
    )
    with pytest.raises(SearchUnavailable, match="rejected the key"):
        provider.search("build", 3)


# ------------------------------------------------------------------------ chain
def test_chain_falls_through_a_failing_provider() -> None:
    broken = FakeProvider("broken", error=SearchError("broken: timeout"))
    working = FakeProvider("working", hits=[Hit("W", "https://example.com/w", "s")])
    bundle = service_with([broken, working]).search("build")
    assert bundle.provider == "working"
    assert any("timeout" in note for note in bundle.notes)


def test_chain_returns_an_empty_bundle_when_nothing_answers() -> None:
    broken = FakeProvider("broken", error=SearchError("broken: timeout"))
    bundle = service_with([broken]).search("build")
    assert bundle.empty
    assert any("timeout" in note for note in bundle.notes)


def test_budget_stops_the_chain_before_the_next_provider() -> None:
    clock = iter([0.0, 5.0, 5.0, 5.0])
    first = FakeProvider("first", error=SearchError("first: slow"))
    second = FakeProvider("second", hits=[Hit("S", "https://example.com/s")])
    service = service_with(
        [first, second],
        config=config_with(fetch_top_result=False, budget_s=2.0),
        clock=lambda: next(clock),
    )
    bundle = service.search("build")
    assert bundle.empty
    assert any("budget exhausted" in note for note in bundle.notes)
    assert second.calls == 0


def test_empty_chain_is_reported() -> None:
    service = SearchService(config_with(chain=[]), slots=[], cache=SearchCache(_unused_dir()))
    bundle = service.search("build")
    assert bundle.empty
    assert any("chain is empty" in note for note in bundle.notes)


def test_bundle_text_prints_urls_as_plain_text() -> None:
    bundle = SearchBundle(
        query="build",
        hits=(Hit("Title", "https://example.com/a", "snippet"),),
        provider="fake",
        page_url="https://example.com/a",
        page_text="page body",
    )
    text = bundle.text()
    assert "https://example.com/a" in text
    assert "page body" in text
    assert "<a " not in text


def test_search_enabled_follows_the_profile_switch() -> None:
    config = config_with(enabled=False)
    assert search_enabled(config) is False
    config.data["profiles"]["default"]["search"] = "on"
    assert search_enabled(config) is True
    config.data["search"]["enabled"] = True
    config.data["profiles"]["default"]["search"] = "off"
    assert search_enabled(config) is False


# ------------------------------------------------------------------------ cache
def test_cache_serves_a_repeat_without_a_second_call() -> None:
    cache = SearchCache(_unused_dir(), ttl_s=900)
    provider = FakeProvider("fake", hits=[Hit("A", "https://example.com/a")])
    service = service_with([provider], cache=cache)
    first = service.search("build")
    second = service.search("build")
    assert first.cached is False and second.cached is True
    assert provider.calls == 1
    assert second.hits == first.hits


def test_cache_expires_after_its_ttl() -> None:
    now = [1000.0]
    cache = SearchCache(_unused_dir(), ttl_s=60, clock=lambda: now[0])
    provider = FakeProvider("fake", hits=[Hit("A", "https://example.com/a")])
    service = service_with([provider], cache=cache)
    service.search("build")
    now[0] += 61
    service.search("build")
    assert provider.calls == 2


def test_cache_prunes_the_oldest_entries_to_its_cap(tmp_path) -> None:
    cache = SearchCache(tmp_path, ttl_s=900, max_bytes=300)
    for index in range(6):
        cache.put(
            f"key{index}",
            {"provider": "fake", "hits": [{"url": f"https://e.com/{index}", "title": "t" * 20}]},
        )
    files = list(tmp_path.glob("*.json"))
    assert 0 < len(files) < 6
    assert cache.size_bytes() <= 300


def test_cache_clear_removes_every_entry(tmp_path) -> None:
    cache = SearchCache(tmp_path, ttl_s=900)
    cache.put("key", {"provider": "fake", "hits": []})
    assert cache.clear() == 1
    assert cache.get("key") is None


# --------------------------------------------------------------------- page fetch
def test_page_fetch_flattens_html_and_caps_characters() -> None:
    body = "<html><body><script>x()</script><p>" + ("word " * 100) + "</p></body></html>"
    page = fetch_page(
        "https://example.com/a",
        client=client_for(
            lambda request: httpx.Response(200, text=body, headers={"content-type": "text/html"})
        ),
        char_cap=50,
    )
    assert "<p>" not in page
    assert page.startswith("word word")
    assert "truncated at 50 characters" in page


def test_page_fetch_refuses_a_binary_page() -> None:
    with pytest.raises(SearchError, match="not a text page"):
        fetch_page(
            "https://example.com/file.pdf",
            client=client_for(
                lambda request: httpx.Response(
                    200, content=b"%PDF-1.7", headers={"content-type": "application/pdf"}
                )
            ),
        )


def test_page_fetch_rejects_a_non_http_url() -> None:
    with pytest.raises(SearchError, match="not an http"):
        fetch_page("file:///etc/passwd")


def test_top_page_is_attached_to_the_bundle_when_enabled() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text="<html><body><p>page body</p></body></html>",
            headers={"content-type": "text/html"},
        )

    provider = FakeProvider("fake", hits=[Hit("A", "https://example.com/a")])
    service = SearchService(
        config_with(fetch_top_result=True),
        slots=[ProviderSlot("fake", provider)],
        cache=SearchCache(_unused_dir(), ttl_s=0),
        client=client_for(handler),
    )
    bundle = service.search("build")
    assert bundle.page_url == "https://example.com/a"
    assert bundle.page_text == "page body"


def test_a_bot_challenge_is_unavailable_not_a_changed_markup() -> None:
    """DuckDuckGo answers 202 with an anomaly page for a non-browser user agent.

    Calling that "the engine may have changed its markup" sent the user looking for a
    parser bug: the page is a challenge, the engine is not a backend, and the fix is a
    real one. SearchUnavailable is what the chain and the doctor report as unconfigured.
    """
    page = (
        '<html><body><div class="anomaly-modal__box">'
        "Unfortunately, bots use DuckDuckGo too."
        "</div></body></html>"
    )
    provider = keyless.build(client=client_for(lambda request: httpx.Response(202, text=page)))

    with pytest.raises(SearchUnavailable, match="bot challenge"):
        provider.search("build", 5)


def test_a_200_page_with_the_challenge_is_still_a_challenge() -> None:
    """The status is not the contract: a challenge served with 200 is the same answer."""
    page = '<html><body><form class="challenge-form">one moment</form></body></html>'
    provider = keyless.build(client=client_for(lambda request: httpx.Response(200, text=page)))

    with pytest.raises(SearchUnavailable, match="keyless engine is not a backend"):
        provider.search("build", 5)
