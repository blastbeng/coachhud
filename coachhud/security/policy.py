"""Fair-play policy constants and the MCP tool denylist.

The product rules live here so they can be asserted instead of documented only:
CoachHUD is a second monitor with a language model behind it. A third-party MCP
server must never become the way input reaches a game or a process gets touched,
so any tool whose name or input schema looks like input synthesis, process or
memory manipulation, or screen control is refused before it is offered to the
model — regardless of what the configuration says.

The patterns are matched against the tool name and against the property names of
its JSON input schema, both normalised to lowercase words.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

# Written as a list of readable phrases; each is turned into a word-boundary match.
DENIED_TOOL_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"send[ _-]?input", "input synthesis"),
    (r"send[ _-]?key", "input synthesis"),
    (r"key[ _-]?press", "input synthesis"),
    (r"key[ _-]?stroke", "input synthesis"),
    (r"keyboard", "keyboard control"),
    (r"mouse", "mouse control"),
    (r"click", "click injection"),
    (r"tap[ _-]?screen", "touch injection"),
    (r"inject", "input injection"),
    (r"autopilot", "automated play"),
    (r"macro", "automated play"),
    (r"gamepad", "controller injection"),
    (r"virtual[ _-]?key", "input synthesis"),
    (r"memory[ _-]?read", "game memory access"),
    (r"read[ _-]?memory", "game memory access"),
    (r"process(?:[ _-]|$)", "process manipulation"),
    (r"window(?:[ _-]|$)", "window control"),
    (r"screen[ _-]?control", "screen control"),
)

_COMPILED = tuple(
    (re.compile(rf"(?<![a-z0-9]){pattern}"), label) for pattern, label in DENIED_TOOL_PATTERNS
)

# Names that a game or the operating system would recognise: refused even when the
# pattern above would not match them, because the intent is explicit.
DENIED_EXACT = frozenset(
    {
        "sendinput",
        "sendkeys",
        "postkeys",
        "setcursorpos",
        "movecursor",
        "xdotool",
        "keybd_event",
        "mouse_event",
    }
)

_MAX_SCHEMA_NODES = 200


def normalise(name: str) -> str:
    """Return a tool name as lowercase words separated by single spaces."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    return re.sub(r"[^a-z0-9]+", " ", spaced.lower()).strip()


def denied_reason(tool_name: str, schema: Mapping[str, Any] | None = None) -> str | None:
    """Return why this tool is refused, or None when the fair-play policy allows it."""
    variants = {tool_name.lower(), normalise(tool_name).replace(" ", "")}
    for variant in variants:
        if variant in DENIED_EXACT:
            return "reserved input-synthesis name"

    name_text = normalise(tool_name)
    for pattern, label in _COMPILED:
        if pattern.search(name_text):
            return label

    for text in _schema_words(schema):
        for pattern, label in _COMPILED:
            if pattern.search(text):
                return f"its input schema mentions {label}"
    return None


def _schema_words(schema: Mapping[str, Any] | None) -> list[str]:
    """Return the normalised property and parameter names of a JSON schema."""
    if not isinstance(schema, Mapping):
        return []
    words: list[str] = []
    stack: list[Any] = [schema]
    seen = 0
    while stack and seen < _MAX_SCHEMA_NODES:
        node = stack.pop()
        seen += 1
        if isinstance(node, list):
            stack.extend(node)
            continue
        if not isinstance(node, Mapping):
            continue
        properties = node.get("properties")
        if isinstance(properties, Mapping):
            words.extend(normalise(str(key)) for key in properties)
        for key, value in node.items():
            if key in {"properties", "required", "definitions", "$defs"}:
                continue
            if isinstance(value, Mapping | list):
                stack.append(value)
    return words


def denied_tools(names: Mapping[str, Any] | list[str]) -> dict[str, str]:
    """Return ``name -> reason`` for every refused name in a collection."""
    return {name: reason for name in names if (reason := denied_reason(str(name))) is not None}


__all__ = [
    "DENIED_EXACT",
    "DENIED_TOOL_PATTERNS",
    "denied_reason",
    "denied_tools",
    "normalise",
]
