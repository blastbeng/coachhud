"""Runtime redaction: the last gate before text reaches a log or the memory.

The patterns below are the ones a desktop app can genuinely see and must never
persist: provider keys, bearer tokens, private network addresses, internal
hostnames, e-mail addresses and absolute user paths. Redaction runs on every
request-log record and, from the memory milestone on, on every memory write.

This module is the one place that is *supposed* to contain those patterns, which
is why ``scripts/check-hygiene.py`` lists it as an explicit exception.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

REDACTED = "<redacted>"

_KEY_SHAPES = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}"),
    re.compile(r"\bglpat-[A-Za-z0-9_-]{10,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)
_BEARER = re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}")

_PRIVATE_V4 = (
    re.compile(r"\b10\.\d{1,3}\.\d{1,3}\.\d{1,3}\b"),
    re.compile(r"\b172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}\b"),
    re.compile(r"\b192\.168\.\d{1,3}\.\d{1,3}\b"),
)
_PRIVATE_V6 = re.compile(r"\bfd[0-9a-f]{2}:[0-9a-f:]{2,}", re.IGNORECASE)
# A host may follow a URL separator ("//media.lan:4000") but must not be a path
# segment or a file name: "~/.local/share" and "config.local.toml" stay untouched.
_HOST_TOKEN = r"(?<![\w.~-])[A-Za-z0-9][A-Za-z0-9-]*"
_INTERNAL_HOST = re.compile(
    rf"{_HOST_TOKEN}\.(?:local|lan|home|internal|corp|intranet)\b"
    r"(?![(\w-])(?!\.(?:toml|ya?ml|json|ini|cfg|conf|md|py|env))",
    re.IGNORECASE,
)
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_HOME_UNIX = re.compile(r"/(?:home|Users)/[^/\s]+")
_HOME_WINDOWS = re.compile(r"[A-Za-z]:\\{1,2}Users\\{1,2}[^\\\s]+", re.IGNORECASE)

_SECRET_KEYS = re.compile(
    r"(?i)(password|passwd|secret|api[_-]?key"
    r"|(?:access|auth|refresh|session|bearer)[_-]?token"
    r"|authorization|credential)"
)


def redact(text: str) -> str:
    """Return ``text`` with every recognised secret or private value replaced."""
    cleaned = text
    for pattern in _KEY_SHAPES:
        cleaned = pattern.sub(REDACTED, cleaned)
    cleaned = _BEARER.sub(lambda match: f"{match.group(1)} {REDACTED}", cleaned)
    for pattern in _PRIVATE_V4:
        cleaned = pattern.sub("<private-ip>", cleaned)
    cleaned = _PRIVATE_V6.sub("<private-ip>", cleaned)
    cleaned = _INTERNAL_HOST.sub("<internal-host>", cleaned)
    cleaned = _EMAIL.sub("<email>", cleaned)
    cleaned = _HOME_WINDOWS.sub("%USERPROFILE%", cleaned)
    cleaned = _HOME_UNIX.sub("~", cleaned)
    return cleaned


def redact_value(value: Any) -> Any:
    """Redact a nested JSON-like value, keeping its shape for the log."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, Mapping):
        return {
            str(key): REDACTED if _SECRET_KEYS.search(str(key)) else redact_value(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_value(item) for item in value]
    return value


__all__ = ["REDACTED", "redact", "redact_value"]
