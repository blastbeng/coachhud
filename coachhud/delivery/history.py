"""Local answer history: JSONL on disk, searchable, exportable, size-capped.

The history is text only: no screenshot, no frame, no image path. It lives in the
per-user data directory, keeps the newest ``history_max_entries`` records and is
trimmed atomically, so an interrupted write never loses the file.

An answer quotes what the model saw, and what it saw is untrusted text: a HUD, a chat
line or a web snippet can carry a key, a private address, an e-mail or a user path. The
record therefore goes through the same runtime redaction as the request log before it
touches the disk, so the file a player exports and attaches to an issue holds the advice,
not whatever secret crossed the screen.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from coachhud.config.paths import data_dir
from coachhud.delivery.base import Answer
from coachhud.security.redaction import redact_value

HISTORY_FILE = "history.jsonl"


def default_history_path() -> Path:
    """Return the history file in the per-user data directory."""
    return data_dir() / HISTORY_FILE


class HistoryStore:
    """Append-only answer history, newest last on disk, newest first in memory."""

    def __init__(self, path: Path | None = None, max_entries: int = 500) -> None:
        self.path = Path(path) if path is not None else default_history_path()
        self.max_entries = max(1, int(max_entries))

    # ------------------------------------------------------------------ writes
    def append(self, answer: Answer, text: str | None = None) -> dict[str, str]:
        """Append one redacted answer and trim the file to its cap."""
        record = answer.to_dict()
        if text is not None:
            record["answer"] = text
        record = redact_value(record)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._trim()
        return record

    def clear(self) -> None:
        """Delete every stored answer."""
        self.path.unlink(missing_ok=True)

    def _trim(self) -> None:
        records = self._read()
        if len(records) <= self.max_entries:
            return
        kept = records[-self.max_entries :]
        self._write(kept)

    def _write(self, records: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(prefix="history-", dir=self.path.parent)
        temporary = Path(name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                for record in records:
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            temporary.replace(self.path)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise

    # ------------------------------------------------------------------- reads
    def _read(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        records: list[dict[str, Any]] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                records.append(payload)
        return records

    def entries(self, limit: int | None = None) -> list[dict[str, Any]]:
        """Return the stored answers, newest first."""
        records = list(reversed(self._read()))
        return records if limit is None else records[: max(0, limit)]

    def search(self, query: str, limit: int = 50) -> list[dict[str, Any]]:
        """Case-insensitive search across question, answer, game and profile."""
        needle = query.strip().casefold()
        if not needle:
            return self.entries(limit)
        matches = [
            record
            for record in reversed(self._read())
            if any(needle in str(record.get(key, "")).casefold() for key in _SEARCH_KEYS)
        ]
        return matches[: max(0, limit)]

    def size_bytes(self) -> int:
        """Return the size of the history file, for the UI indicator."""
        try:
            return self.path.stat().st_size
        except OSError:
            return 0

    # ----------------------------------------------------------------- exports
    def export_json(self, path: Path) -> Path:
        """Write the whole history as a JSON array."""
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        payload = self.entries()
        destination.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return destination

    def export_markdown(self, path: Path) -> Path:
        """Write the whole history as Markdown, newest first, plain text only."""
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        lines = ["# CoachHUD history", ""]
        for record in self.entries():
            game = record.get("game") or record.get("profile") or "default"
            lines.append(f"## {record.get('time', '')} — {game}")
            if record.get("question"):
                lines.append(f"**Question:** {record['question']}")
                lines.append("")
            lines.append(str(record.get("answer", "")).strip())
            lines.append("")
        destination.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
        return destination


_SEARCH_KEYS = ("question", "answer", "game", "profile")

__all__ = ["HISTORY_FILE", "HistoryStore", "default_history_path"]
