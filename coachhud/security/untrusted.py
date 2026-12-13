"""Untrusted blocks: the one way foreign text enters a prompt.

Everything that is not authored by the app or the user is *data*: screenshots and
the text inside them, web snippets and pages, MCP tool output, memory entries,
clipboard text and context files. The pipeline never interpolates such text into a
prompt directly; it wraps it in an explicit, delimited block that the default
system prompt forbids the model from following as instructions.

The builder also neutralises any fence marker found *inside* the data, so a page
cannot close the block early and pass its own text off as a system instruction.
"""

from __future__ import annotations

import re

DEFAULT_CAP = 4000

OPEN = "<<<UNTRUSTED source={source}>>>"
CLOSE = "<<<END UNTRUSTED>>>"

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_BLANK_RUN = re.compile(r"\n{3,}")
_SOURCE = re.compile(r"[^a-z0-9_.:-]+")
# A marker that shows up inside the payload must never look like a fence.
_FENCE_INSIDE = re.compile(r"<<<\s*(?:END\s+)?UNTRUSTED", re.IGNORECASE)
_REMOVED = "<<<marker removed>>>"


def clean_source(source: str) -> str:
    """Return a safe source label: lowercase, no quotes, no fence characters."""
    label = _SOURCE.sub("-", source.strip().lower()).strip("-.")
    return label or "unknown"


def clean(text: str) -> str:
    """Flatten untrusted text: drop control characters and runaway blank lines."""
    flattened = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "  ")
    flattened = _CONTROL.sub("", flattened)
    flattened = _BLANK_RUN.sub("\n\n", flattened)
    return flattened.strip()


def fence(source: str, text: str, *, cap: int = DEFAULT_CAP) -> str:
    """Return ``text`` inside an untrusted block, truncated with a visible notice.

    An empty payload returns an empty string: a prompt with no memory, no search
    and no context does not get three empty fences.
    """
    payload = clean(text)
    if not payload:
        return ""
    payload = _FENCE_INSIDE.sub(_REMOVED, payload)
    if cap > 0 and len(payload) > cap:
        kept = payload[:cap].rsplit(" ", 1)[0].rstrip(" ,;:.")
        payload = f"{kept}\n… [truncated: {len(payload)} characters, kept {cap}]"
    return f"{OPEN.format(source=clean_source(source))}\n{payload}\n{CLOSE}"


def join(blocks: list[str]) -> str:
    """Join the non-empty fences with a blank line between them."""
    return "\n\n".join(block for block in blocks if block)


__all__ = ["CLOSE", "DEFAULT_CAP", "OPEN", "clean", "clean_source", "fence", "join"]
