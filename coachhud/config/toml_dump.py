"""A small, deterministic TOML writer for the configuration tree.

``tomllib`` in the standard library only reads TOML, so dumping (``--dump-config``,
``--set``, round-trip tests) needs a writer. The subset handled here is exactly
what the schema uses: scalars, string lists and one level of nested tables
(``[profiles.<name>]``). Order is preserved, which is what makes the
``dump -> load -> dump`` gate stable.
"""

from __future__ import annotations

import json
from typing import Any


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
    scalars = [(key, value) for key, value in table.items() if not isinstance(value, dict)]
    tables = [(key, value) for key, value in table.items() if isinstance(value, dict)]

    for key, value in scalars:
        lines.append(f"{key} = {_scalar(value)}")

    for key, value in tables:
        lines.append("")
        lines.append(f"[{'.'.join((*path, key))}]")
        _emit_table(value, (*path, key), lines)


def dumps(data: dict[str, Any]) -> str:
    """Serialise the configuration mapping to TOML text."""
    lines: list[str] = []
    _emit_table(data, (), lines)
    return "\n".join(lines).lstrip("\n").rstrip("\n") + "\n"


__all__ = ["dumps"]
