#!/usr/bin/env python3
"""Turn the JSON catalogues into Qt ``.ts`` files and compile them with lrelease.

The JSON files stay the place a translator edits; this script is what makes them a Qt
resource. Every English key becomes one ``<message>`` with the key as its ``<source>``
and the locale's string as its ``<translation>`` — an untranslated key stays empty and
``type="unfinished"``, which is what Linguist shows and what the coverage gate counts.

``pyside6-lrelease`` comes from the PySide6 wheel inside ``.venv``: Qt's own tools are
never installed system-wide.

    python scripts/gen-ts.py            # write the .ts files and compile the .qm ones
    python scripts/gen-ts.py --check    # exit 1 when either is stale (the gate)
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from coachhud.i18n import (  # noqa: E402
    CATALOG_DIR,
    DEFAULT_LANGUAGE,
    PSEUDO_LOCALE,
    QT_CONTEXT,
    QT_DIR_NAME,
    available_languages,
    load_catalog,
    qt_catalog_path,
)

HEADER = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE TS>
<TS version="2.1" language="{language}" sourcelanguage="{source_language}">
<context>
    <name>{context}</name>
"""

FOOTER = """</context>
</TS>
"""


def render(code: str, source: dict[str, str], translated: dict[str, str]) -> str:
    """Return the ``.ts`` text for one locale.

    Every key of the locale is rendered, not only the English ones: a plural form exists in
    the catalog of the languages that need it (``mcp.saved_few`` is Russian, not English), and
    a locale-only key dropped here would disappear from the interface the moment the
    compiled catalogue wins over the JSON one.
    """
    lines = [HEADER.format(language=code, source_language=DEFAULT_LANGUAGE, context=QT_CONTEXT)]
    for key in sorted(set(source) | set(translated)):
        value = translated.get(key, "")
        lines.append("    <message>\n")
        lines.append(f"        <source>{escape(key)}</source>\n")
        if value:
            lines.append(f"        <translation>{escape(value)}</translation>\n")
        else:
            lines.append('        <translation type="unfinished"></translation>\n')
        lines.append("    </message>\n")
    lines.append(FOOTER)
    return "".join(lines)


def lrelease() -> Path:
    """Return the lrelease that ships with the venv, never a system Qt."""
    for name in ("pyside6-lrelease.exe", "pyside6-lrelease"):
        candidate = Path(sys.executable).parent / name
        if candidate.is_file():
            return candidate
    found = shutil.which("pyside6-lrelease")
    if found:
        return Path(found)
    raise SystemExit(
        "pyside6-lrelease is missing: run `make env` so the PySide6 wheel in .venv "
        "provides Qt's tools (they are never installed system-wide)"
    )


def compile_ts(ts_path: Path, qm_path: Path) -> bytes:
    """Compile one ``.ts`` and return the ``.qm`` bytes, without touching the tree."""
    with tempfile.TemporaryDirectory(prefix="coachhud-lrelease-") as tmp:
        temporary = Path(tmp) / qm_path.name
        completed = subprocess.run(
            [str(lrelease()), str(ts_path), "-qm", str(temporary)],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            raise SystemExit(
                f"lrelease failed on {ts_path.name}:\n{completed.stdout}{completed.stderr}"
            )
        return temporary.read_bytes()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate and compile the Qt .ts catalogues")
    parser.add_argument("--check", action="store_true", help="fail when the tree is stale")
    args = parser.parse_args(argv)

    source = load_catalog(DEFAULT_LANGUAGE)
    target = CATALOG_DIR / QT_DIR_NAME
    stale: list[str] = []
    written = 0
    for code in available_languages():
        if code == PSEUDO_LOCALE:  # generated at load time, never a file
            continue
        strings = load_catalog(code) if code != DEFAULT_LANGUAGE else source
        expected = render(code, source, strings).encode("utf-8")
        ts_path = target / f"{code}.ts"
        qm_path = qt_catalog_path(code)
        if args.check:
            if not ts_path.is_file() or ts_path.read_bytes() != expected:
                stale.append(f"{ts_path.relative_to(ROOT)} is stale")
                continue
            if not qm_path.is_file() or qm_path.read_bytes() != compile_ts(ts_path, qm_path):
                stale.append(f"{qm_path.relative_to(ROOT)} is stale")
            continue
        target.mkdir(parents=True, exist_ok=True)
        if not ts_path.is_file() or ts_path.read_bytes() != expected:
            ts_path.write_bytes(expected)
            written += 1
        qm_path.write_bytes(compile_ts(ts_path, qm_path))
        os.chmod(qm_path, 0o644)

    if args.check:
        if stale:
            for line in stale:
                print(f"gen-ts: {line} — run python scripts/gen-ts.py", file=sys.stderr)
            return 1
        print("gen-ts: the Qt catalogues are current")
        return 0
    print(f"gen-ts: {written} .ts file(s) rewritten, {len(available_languages())} compiled")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
