"""Fetch the top result as plain text, size-capped and honest about it.

The page is read over the same public HTTP the user's browser would use, with an
explicit byte cap and a character cap, and HTML is flattened to text before it
ever reaches the model. Only ``text/html`` and ``text/plain`` are accepted: a PDF
or an archive is not the model's problem, and a huge page is truncated with a
visible notice instead of silently swallowed.
"""

from __future__ import annotations

import httpx

from coachhud.search.base import MAX_TEXT_CHARS, SearchError, is_http_url, make_client
from coachhud.search.htmlparse import html_to_text

TEXT_TYPES = ("text/html", "text/plain", "application/xhtml+xml")


def fetch_page(
    url: str,
    *,
    client: httpx.Client | None = None,
    timeout: float = 8.0,
    max_bytes: int = 400_000,
    char_cap: int = 4000,
) -> str:
    """Return the readable text of ``url``, capped, or raise :class:`SearchError`."""
    if not is_http_url(url):
        raise SearchError(f"page fetch: {url!r} is not an http(s) URL")
    client = client or make_client()
    try:
        response = client.get(
            url,
            timeout=timeout,
            headers={"accept": "text/html,application/xhtml+xml,text/plain;q=0.9"},
        )
    except httpx.HTTPError as exc:
        raise SearchError(f"page fetch: cannot reach {url}: {exc}") from exc
    if response.status_code >= 400:
        raise SearchError(f"page fetch: {url} answered HTTP {response.status_code}")

    content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type and content_type not in TEXT_TYPES:
        raise SearchError(f"page fetch: {url} is {content_type}, not a text page")

    raw = response.content[: max(1, max_bytes)]
    note_bytes = f" [truncated at {max_bytes} bytes]" if len(response.content) > len(raw) else ""
    charset = response.encoding or "utf-8"
    try:
        text = raw.decode(charset, errors="ignore")
    except LookupError:
        text = raw.decode("utf-8", errors="ignore")

    body = html_to_text(text) if "html" in content_type or "<html" in text[:2000].lower() else text
    body = body.strip()
    if not body:
        raise SearchError(f"page fetch: {url} had no readable text")
    body = body[: max(1, min(char_cap, MAX_TEXT_CHARS))]
    if len(body) >= char_cap:
        body += f"\n… [page truncated at {char_cap} characters]"
    return body + note_bytes


__all__ = ["fetch_page"]
