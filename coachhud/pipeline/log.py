"""The request log: one redacted JSONL line per ask, local and size-capped.

A line describes the request, never its content in full: question and answer are
counted, the frame is a size, and everything textual passes through
:func:`coachhud.security.redact` first. Screenshots are never written here — and
nowhere else either, unless ``--debug-capture`` asks for one explicitly.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from coachhud.config.paths import logs_dir
from coachhud.security.redaction import redact_value

REQUEST_LOG_FILE = "requests.jsonl"


def default_request_log_path() -> Path:
    """Return the request log in the per-user data directory."""
    return logs_dir() / REQUEST_LOG_FILE


class RequestLog:
    """Append-only JSONL request log, newest last on disk, trimmed to a cap."""

    def __init__(self, path: Path | None = None, max_entries: int = 1000) -> None:
        self.path = Path(path) if path is not None else default_request_log_path()
        self.max_entries = max(1, int(max_entries))

    def append(self, record: Mapping[str, Any]) -> dict[str, Any]:
        """Redact, append and trim one record; return the line as it was written."""
        payload = redact_value(dict(record))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self._trim()
        return payload

    def _trim(self) -> None:
        records = self._read()
        if len(records) <= self.max_entries:
            return
        kept = records[-self.max_entries :]
        descriptor, name = tempfile.mkstemp(prefix="requests-", dir=self.path.parent)
        temporary = Path(name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                for record in kept:
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            temporary.replace(self.path)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise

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
        """Return the records, newest first."""
        records = list(reversed(self._read()))
        return records if limit is None else records[: max(0, limit)]

    def size_bytes(self) -> int:
        """Return the size of the log file, for the log viewer's indicator."""
        try:
            return self.path.stat().st_size
        except OSError:
            return 0

    def clear(self) -> None:
        """Delete the log file."""
        self.path.unlink(missing_ok=True)


__all__ = ["REQUEST_LOG_FILE", "RequestLog", "default_request_log_path"]
