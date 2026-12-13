#!/usr/bin/env python3
"""Fail unless the current interpreter is the project's single virtual environment.

Every gate starts here, so a stray ``python`` (system or user site) can never
silently run the test suite or install packages outside ``.venv``.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENV = ROOT / ".venv"


def main() -> int:
    """Return 0 only when ``sys.executable`` lives inside ``<repo>/.venv``."""
    problems: list[str] = []

    if sys.prefix == sys.base_prefix:
        problems.append("no virtual environment is active (sys.prefix == sys.base_prefix)")

    # Compare sys.prefix rather than the executable: in a venv the interpreter is
    # usually a symlink to the base Python, so resolving it is misleading.
    prefix = Path(sys.prefix)
    if prefix.name != VENV.name or prefix.resolve() != VENV.resolve():
        problems.append(f"active environment {prefix} is not {VENV}")

    exe = Path(sys.executable)
    if VENV.name not in exe.parts:
        problems.append(f"interpreter {exe} does not come from {VENV.name}")

    if problems:
        print("require-venv: FAIL", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        print(
            "Create it with scripts/dev-env.sh (POSIX) or scripts/dev-env.ps1 (Windows).",
            file=sys.stderr,
        )
        return 1

    print(f"require-venv: OK {exe}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
