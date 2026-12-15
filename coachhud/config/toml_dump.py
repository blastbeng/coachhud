"""A small, deterministic TOML writer for the configuration tree.

``tomllib`` in the standard library only reads TOML, so dumping (``--dump-config``,
``--set``, round-trip tests) needs a writer. The subset handled here is exactly
what the schema uses: scalars, string lists, one level of nested tables
(``[profiles.<name>]``) and arrays of tables (``[[mcp.servers]]`` with their own
nested policy tables). Order is preserved, which is what makes the
``dump -> load -> dump`` gate stable.
"""

from __future__ import annotations

import json
import re
from typing import Any

_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")


def _key(name: str) -> str:
    """Quote a table or key name that is not a TOML bare key (e.g. a tool name)."""
    return name if _BARE_KEY.fullmatch(name) else json.dumps(name, ensure_ascii=False)


def _is_table_array(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(item, dict) for item in value)


def _scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        # JSON string escaping is valid TOML basic-string escaping.
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(_scalar(item) for item in value) + "]"
    raise TypeError(f"cannot serialise {type(value).__name__} to TOML")


def _emit_table(table: dict[str, Any], path: tuple[str, ...], lines: list[str]) -> None:
    scalars = [
        (key, value)
        for key, value in table.items()
        if not isinstance(value, dict) and not _is_table_array(value)
    ]
    tables = [(key, value) for key, value in table.items() if isinstance(value, dict) and value]
    arrays = [(key, value) for key, value in table.items() if _is_table_array(value)]

    for key, value in scalars:
        lines.append(f"{_key(key)} = {_scalar(value)}")

    for key, value in tables:
        lines.append("")
        lines.append(f"[{'.'.join(_key(part) for part in (*path, key))}]")
        _emit_table(value, (*path, key), lines)

    for key, items in arrays:
        for item in items:
            lines.append("")
            lines.append(f"[[{'.'.join(_key(part) for part in (*path, key))}]]")
            # Scalars of this element go right under its header; nested tables use
            # the same dotted prefix and attach to the array element just written.
            _emit_table(item, (*path, key), lines)


def dumps(data: dict[str, Any]) -> str:
    """Serialise the configuration mapping to TOML text."""
    lines: list[str] = []
    _emit_table(data, (), lines)
    return "\n".join(lines).lstrip("\n").rstrip("\n") + "\n"


__all__ = ["dumps"]
