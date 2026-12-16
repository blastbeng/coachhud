"""Import allowlist for the capture and picker packages.

Two guarantees are checked mechanically:

* every module imported by ``coachhud/capture`` and ``coachhud/picker`` comes from
  a small, declared allowlist — no shell, no network, no process-inspection
  library can sneak in behind a feature;
* importing those packages does not pull the platform backends (``mss``,
  ``windows_capture``) or Qt into the process, so the headless gates stay headless.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = (ROOT / "coachhud" / "capture", ROOT / "coachhud" / "picker")

ALLOWED_ROOTS = {
    "__future__",
    "asyncio",
    "collections",
    "contextlib",
    "ctypes",
    "dataclasses",
    "io",
    "logging",
    "os",
    "pathlib",
    "re",
    "sys",
    "tempfile",
    "urllib",
    "threading",
    "time",
    "typing",
    "PIL",
    "PySide6",
    "gi",
    "coachhud",
    # Real capture backends, imported lazily and only where they can exist. ``dbus_next``
    # is the Wayland portal transport, imported inside the call that needs it; ``gi`` is
    # PyGObject, the optional ``[fast-capture]`` decoder for the Wayland PipeWire stream,
    # imported inside the probe that reports whether the extra is present.
    "dbus_next",
    "mss",
    "windows_capture",
}


def _imported_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def test_every_capture_and_picker_import_is_allowlisted() -> None:
    unexpected: dict[str, set[str]] = {}
    for package in PACKAGES:
        for path in sorted(package.glob("*.py")):
            extra = _imported_roots(path) - ALLOWED_ROOTS
            if extra:
                unexpected[str(path.relative_to(ROOT))] = extra
    assert unexpected == {}, f"imports outside the allowlist: {unexpected}"


def test_packages_import_without_platform_or_qt_backends() -> None:
    code = (
        "import sys\n"
        "import coachhud.capture\n"
        "import coachhud.picker\n"
        "loaded = [name for name in ('mss', 'windows_capture', 'PySide6', 'dbus_next', 'gi')"
        " if name in sys.modules]\n"
        "print(','.join(loaded))\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert completed.stdout.strip() == "", f"eager imports: {completed.stdout.strip()}"


def test_platform_modules_are_only_imported_lazily() -> None:
    for path in PACKAGES[0].glob("_*.py"):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        top_level = [
            node
            for node in tree.body
            if isinstance(node, ast.Import | ast.ImportFrom)
            and getattr(node, "module", "") is not None
        ]
        names = set()
        for node in top_level:
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif node.module:
                names.add(node.module)
        assert "mss" not in names and "windows_capture" not in names
