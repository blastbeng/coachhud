"""On-disk search cache: one JSON file per query, aged out and size-capped.

Search is the only network call the app makes on its own behalf, so a repeated
question costs nothing: the cache stores the rendered hits and the fetched page
text, serves them while the entry is young enough and deletes the oldest entries
when the folder grows past ``search.cache_max_mb``. Entries hold no key and no
authorisation header — only what a page already made public.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from coachhud.search.base import Hit


class SearchCache:
    """A folder of small JSON files, one per cached query."""

    def __init__(
        self,
        directory: Path,
        *,
        ttl_s: int = 900,
        max_bytes: int = 16 * 1024 * 1024,
        clock=time.time,
    ) -> None:
        self.directory = Path(directory)
        self.ttl_s = max(0, int(ttl_s))
        self.max_bytes = max(0, int(max_bytes))
        self._clock = clock

    # ------------------------------------------------------------------ lookup
    @staticmethod
    def key(signature: str, query: str, max_results: int) -> str:
        """Return a stable file name for one query on one chain."""
        digest = hashlib.sha256(
            f"{signature}\n{query.strip().lower()}\n{max_results}".encode()
        ).hexdigest()
        return digest[:32]

    def _path(self, key: str) -> Path:
        return self.directory / f"{key}.json"

    def get(self, key: str) -> dict[str, Any] | None:
        """Return the cached payload while it is young enough, else None."""
        if self.ttl_s <= 0:
            return None
        path = self._path(key)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(payload, dict):
            return None
        stored = float(payload.get("time") or 0.0)
        if self._clock() - stored > self.ttl_s:
            return None
        return payload

    # ------------------------------------------------------------------- store
    def put(self, key: str, payload: Mapping[str, Any]) -> None:
        """Write one entry atomically, then trim the folder to its cap."""
        record = {**payload, "time": self._clock()}
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            handle, temp_path = tempfile.mkstemp(dir=self.directory, prefix=".search-")
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(record, stream, ensure_ascii=False)
            os.replace(temp_path, self._path(key))
        except OSError:
            return  # a read-only data folder must not break an answer
        self.prune()

    def prune(self) -> int:
        """Delete the oldest entries until the folder fits its cap; return the count."""
        if self.max_bytes <= 0:
            return 0
        try:
            files = [entry for entry in self.directory.iterdir() if entry.suffix == ".json"]
        except OSError:
            return 0
        entries: list[tuple[float, int, Path]] = []
        for path in files:
            try:
                stat = path.stat()
            except OSError:
                continue
            entries.append((stat.st_mtime, stat.st_size, path))
        total = sum(size for _, size, _ in entries)
        removed = 0
        for _, size, path in sorted(entries):
            if total <= self.max_bytes:
                break
            try:
                path.unlink()
            except OSError:
                continue
            total -= size
            removed += 1
        return removed

    def size_bytes(self) -> int:
        """Return the folder size in bytes, ignoring unreadable entries."""
        try:
            return sum(
                entry.stat().st_size
                for entry in self.directory.iterdir()
                if entry.suffix == ".json"
            )
        except OSError:
            return 0

    def clear(self) -> int:
        """Delete every cached entry; return how many were removed."""
        try:
            files = [entry for entry in self.directory.iterdir() if entry.suffix == ".json"]
        except OSError:
            return 0
        removed = 0
        for path in files:
            try:
                path.unlink()
            except OSError:
                continue
            removed += 1
        return removed


def hits_to_payload(bundle_hits: tuple[Hit, ...]) -> list[dict[str, str]]:
    """Serialise hits for the cache file."""
    return [{"title": hit.title, "url": hit.url, "snippet": hit.snippet} for hit in bundle_hits]


def hits_from_payload(entries: object) -> tuple[Hit, ...]:
    """Read hits back from a cache file, ignoring malformed entries."""
    if not isinstance(entries, list):
        return ()
    hits: list[Hit] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        url = str(entry.get("url") or "")
        if not url:
            continue
        hits.append(
            Hit(
                title=str(entry.get("title") or url),
                url=url,
                snippet=str(entry.get("snippet") or ""),
            )
        )
    return tuple(hits)


__all__ = ["SearchCache", "hits_from_payload", "hits_to_payload"]
