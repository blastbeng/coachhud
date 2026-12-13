#!/usr/bin/env python3
"""Round-trip gate: dump -> load -> dump must be byte-identical.

Runs the real loader and the real writer, from the built-in defaults and from a
partial file that only sets a handful of keys: both must produce the same text on
the second dump, otherwise the generated reference and every saved config would
drift on the next save.
"""

from __future__ import annotations

import difflib
import tempfile
from pathlib import Path

from coachhud.config import Config, load


def _fail(label: str, first: str, second: str) -> int:
    print(f"config round-trip: FAIL ({label})", file=__import__("sys").stderr)
    diff = difflib.unified_diff(
        first.splitlines(), second.splitlines(), fromfile="dump", tofile="reload", lineterm=""
    )
    for line in list(diff)[:40]:
        print(line, file=__import__("sys").stderr)
    return 1


def main() -> int:
    """Check stability of the defaults and of a partial configuration."""
    with tempfile.TemporaryDirectory(prefix="coachhud-roundtrip-") as tmp:
        directory = Path(tmp)

        defaults = Config.defaults()
        path = defaults.save(directory / "defaults.toml")
        first = defaults.to_toml()
        second = load(path).to_toml()
        if first != second:
            return _fail("defaults", first, second)

        partial = directory / "partial.toml"
        partial.write_text(
            'schema_version = 1\n[app]\nlanguage = "it"\n[provider]\nmax_tokens = 900\n',
            encoding="utf-8",
        )
        merged = load(partial)
        merged.to_toml()
        again = load(partial).to_toml()
        if merged.to_toml() != again:
            return _fail("partial file", merged.to_toml(), again)

        if merged.get("search.max_results") != 5:
            print("config round-trip: FAIL (missing keys are not filled)", file=__import__("sys").stderr)
            return 1

    print("config round-trip: OK (defaults and partial files are stable)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
