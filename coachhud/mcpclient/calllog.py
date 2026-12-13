"""Per-call MCP log: one redacted JSONL line per tool call.

The line records what the user needs to audit a third-party server without
becoming a copy of the data: server, tool, the argument *keys* with a short
digest, the duration, the result size and whether it was truncated. Argument
values are never written; the whole record still passes through
:func:`coachhud.security.redact` before it touches the disk.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from coachhud.config.paths import logs_dir
from coachhud.security.redaction import redact_value

MCP_CALL_LOG_FILE = "mcp-calls.jsonl"


def default_call_log_path() -> Path:
    """Return the MCP call log in the per-user data directory."""
    return logs_dir() / MCP_CALL_LOG_FILE


def argument_digest(arguments: Mapping[str, Any] | None) -> dict[str, Any]:
    """Return a recordable summary of the arguments: keys, size and a digest."""
    if not arguments:
        return {"keys": [], "chars": 0, "sha256": hashlib.sha256(b"").hexdigest()[:16]}
    encoded = json.dumps(dict(arguments), sort_keys=True, ensure_ascii=False, default=str)
    return {
        "keys": sorted(str(key) for key in arguments),
        "chars": len(encoded),
        "sha256": hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16],
    }


class MCPCallLog:
    """Append-only JSONL tool-call log, newest last on disk, trimmed to a cap."""

    def __init__(self, path: Path | None = None, max_entries: int = 2000) -> None:
        self.path = Path(path) if path is not None else default_call_log_path()
        self.max_entries = max(1, int(max_entries))

    def append(self, record: Mapping[str, Any]) -> dict[str, Any]:
        """Redact, append and trim one record; return the line as it was written."""
        payload = redact_value(dict(record))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self._trim()
        return payload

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

    def _trim(self) -> None:
        records = self._read()
        if len(records) <= self.max_entries:
            return
        descriptor, name = tempfile.mkstemp(prefix="mcp-calls-", dir=self.path.parent)
        temporary = Path(name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                for record in records[-self.max_entries :]:
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            temporary.replace(self.path)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise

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


__all__ = [
    "MCP_CALL_LOG_FILE",
    "MCPCallLog",
    "argument_digest",
    "default_call_log_path",
]
