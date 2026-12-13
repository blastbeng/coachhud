"""Tolerant HTML readers: result blocks from an engine page, text from a page.

Search engines that have no JSON API still return predictable markup. Instead of
pulling in a parser library, two small :class:`html.parser.HTMLParser` subclasses
read the two shapes CoachHUD needs: the result list (title anchor, URL, snippet)
and a fetched page reduced to readable text. Both are deterministic and tested
against saved fixtures, so the search chain works offline in CI.
"""

from __future__ import annotations

from html.parser import HTMLParser
from urllib.parse import parse_qs, urlparse

from coachhud.search.base import Hit, is_http_url, normalise

RESULT_TOKENS = frozenset(
    {"result", "results_links", "web-result", "result-default", "result-snippet-block"}
)
SNIPPET_TOKENS = frozenset({"content", "snippet", "result__snippet", "result-snippet"})
URL_ONLY_TOKENS = frozenset({"url_header", "url-header", "url_wrapper", "url"})
SKIP_TAGS = frozenset({"script", "style", "noscript", "template", "svg"})
BLOCK_TAGS = frozenset(
    {
        "p",
        "div",
        "section",
        "article",
        "li",
        "ul",
        "ol",
        "br",
        "tr",
        "td",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "blockquote",
        "pre",
        "table",
        "header",
        "footer",
        "main",
        "nav",
        "aside",
    }
)


def _classes(attrs: list[tuple[str, str | None]]) -> set[str]:
    for name, value in attrs:
        if name == "class" and value:
            return set(value.split())
    return set()


def _attr(attrs: list[tuple[str, str | None]], name: str) -> str:
    for key, value in attrs:
        if key == name and value:
            return value
    return ""


def unwrap_href(href: str) -> str:
    """Return a usable target URL, unwrapping engine redirects and dropping ads."""
    raw = href.strip()
    if raw.startswith("//"):
        raw = "https:" + raw
    elif raw.startswith("/"):
        return ""
    if not is_http_url(raw):
        return ""
    parsed = urlparse(raw)
    host = parsed.netloc.lower()
    if host.endswith("duckduckgo.com"):
        if parsed.path.startswith("/l/"):
            target = parse_qs(parsed.query).get("uddg", [""])[0]
            return target if is_http_url(target) else ""
        return ""
    return raw


class _ResultParser(HTMLParser):
    """Collect result blocks from a SearXNG or DuckDuckGo HTML page."""

    def __init__(self, max_results: int) -> None:
        super().__init__(convert_charrefs=True)
        self.hits: list[Hit] = []
        self._max = max_results
        self._stack: list[dict[str, bool | str]] = []
        self._in_block = False
        self._url = ""
        self._title: list[str] = []
        self._snippet: list[str] = []
        self._anchor_depth = 0
        self._anchor_buf: list[str] | None = None
        self._snippet_depth = 0
        self._skip_depth = 0

    # ---------------------------------------------------------------- parser API
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        classes = _classes(attrs)
        frame: dict[str, bool | str] = {
            "tag": tag,
            "block": False,
            "anchor": False,
            "snippet": False,
        }
        if not self._in_block and classes & RESULT_TOKENS:
            self._start_block()
            frame["block"] = True
        elif self._in_block and classes & SNIPPET_TOKENS:
            frame["snippet"] = True
            self._snippet_depth += 1
        if (
            tag == "a"
            and self._in_block
            and not classes & SNIPPET_TOKENS
            and not classes & URL_ONLY_TOKENS
        ):
            target = unwrap_href(_attr(attrs, "href"))
            if target and not self._url:
                self._url = target
                frame["anchor"] = True
                self._anchor_depth += 1
                self._anchor_buf = []
            elif target and target == self._url and self._anchor_buf is None:
                frame["anchor"] = True
                self._anchor_depth += 1
                self._anchor_buf = []
        self._stack.append(frame)

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIP_TAGS:
            if self._skip_depth:
                self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        for index in range(len(self._stack) - 1, -1, -1):
            frame = self._stack[index]
            if frame["tag"] != tag:
                continue
            del self._stack[index]
            if frame["anchor"] and self._anchor_depth:
                self._anchor_depth -= 1
                buffer, self._anchor_buf = self._anchor_buf, None
                title = normalise("".join(buffer or []), limit=200)
                if title and not self._title:
                    self._title.append(title)
            if frame["snippet"] and self._snippet_depth:
                self._snippet_depth -= 1
            if frame["block"]:
                self._finish_block()
            return

    def handle_data(self, data: str) -> None:
        if self._skip_depth or not self._in_block:
            return
        if self._anchor_buf is not None:
            self._anchor_buf.append(data)
        elif self._snippet_depth:
            self._snippet.append(data)

    def close(self) -> None:
        super().close()
        if self._in_block:
            self._finish_block()

    # ------------------------------------------------------------------ helpers
    def _start_block(self) -> None:
        self._in_block = True
        self._url = ""
        self._title = []
        self._snippet = []
        self._anchor_depth = 0
        self._anchor_buf = None
        self._snippet_depth = 0

    def _finish_block(self) -> None:
        if not self._in_block:
            return
        self._in_block = False
        url = self._url
        self._url = ""
        title = normalise("".join(self._title), limit=200)
        snippet = normalise("".join(self._snippet))
        self._title = []
        self._snippet = []
        self._anchor_depth = 0
        self._anchor_buf = None
        self._snippet_depth = 0
        if not url or len(self.hits) >= self._max:
            return
        self.hits.append(Hit(title=title or url, url=url, snippet=snippet))


def extract_results(html: str, *, max_results: int) -> list[Hit]:
    """Return the result blocks found in ``html``, in page order."""
    parser = _ResultParser(max_results)
    try:
        parser.feed(html)
        parser.close()
    except Exception:  # a broken tag must not break the chain
        return parser.hits
    return parser.hits[:max_results]


class _TextExtractor(HTMLParser):
    """Reduce a page to readable text: no scripts, no tags, one block per line."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._chunks: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in SKIP_TAGS:
            self._skip_depth += 1
        elif tag in BLOCK_TAGS:
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIP_TAGS:
            if self._skip_depth:
                self._skip_depth -= 1
        elif tag in BLOCK_TAGS:
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self._chunks.append(data)

    def text(self) -> str:
        raw = "".join(self._chunks)
        lines = [" ".join(line.split()) for line in raw.splitlines()]
        kept = [line for line in lines if line]
        return "\n".join(kept)


def html_to_text(html: str) -> str:
    """Return the visible text of ``html``, paragraphs separated by one newline."""
    parser = _TextExtractor()
    try:
        parser.feed(html)
        parser.close()
    except Exception:  # tolerate broken markup
        return " ".join(html.split())
    return parser.text()


__all__ = ["extract_results", "html_to_text", "unwrap_href"]
