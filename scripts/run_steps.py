#!/usr/bin/env python3
"""The single executor for every local gate.

``make check``, ``scripts/check.ps1`` and CI all call this script, so local and CI
cannot drift. Steps run in a fixed order and the first failure stops the chain:

    require-venv -> system packages -> i18n -> lint -> test -> self-test -> doctor
    -> config round-trip -> generated docs -> hygiene -> qa walk -> visual check -> docs
    (``docs`` is the alignment gate plus ``mkdocs build --strict``; ``qa`` is the scripted
    walkthrough, which drives the real window with real events)

Local and CI use this same script, so the two cannot drift.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
VENV_GUARD = str(ROOT / "scripts" / "require-venv.py")
SYSTEM_DEPS = str(ROOT / "scripts" / "system-deps.sh")
SHELL = "/bin/sh" if Path("/bin/sh").exists() else "sh"

# Command templates per step. Placeholders keep the interpreter explicit: the
# gate runs with the very interpreter that executes this file, which must be the
# project environment (enforced by require-venv).
STEPS: dict[str, list[list[str]]] = {
    "deps": [
        # Never installs: it reports what the Linux runtime is missing and exits 1.
        [SHELL, SYSTEM_DEPS, "--check"],
    ],
    "i18n": [
        [PY, str(ROOT / "scripts" / "i18n-status.py"), "--check"],
        [PY, str(ROOT / "scripts" / "gen-ts.py"), "--check"],
    ],
    "lint": [
        [PY, "-m", "ruff", "format", "--check", "."],
        [PY, "-m", "ruff", "check", "."],
    ],
    "test": [
        [PY, "-m", "pytest", "--durations=10", "-q"],
    ],
    "selftest": [
        [PY, "-m", "coachhud", "--self-test"],
    ],
    "doctor": [
        [PY, "-m", "coachhud", "--doctor"],
    ],
    "config": [
        [PY, str(ROOT / "scripts" / "check-config-roundtrip.py")],
    ],
    "gendocs": [
        [PY, str(ROOT / "scripts" / "gen-config-docs.py"), "--check"],
        [PY, str(ROOT / "scripts" / "gen-provider-docs.py"), "--check"],
    ],
    "hygiene": [
        [PY, str(ROOT / "scripts" / "check-hygiene.py")],
    ],
    "qa": [
        # The walkthrough walks the app; the capability and reachability gates run in
        # pytest, because they assert on the object graph the walk drives.
        [PY, str(ROOT / "scripts" / "qa-walk.py")],
    ],
    "visual": [
        [PY, str(ROOT / "scripts" / "visual-check.py")],
    ],
    "docs": [
        # Alignment first: nav, links, keys, flags, README claims and versions must agree
        # with the code before the site is built from those pages.
        [PY, str(ROOT / "scripts" / "docs-check.py")],
        [PY, "-m", "mkdocs", "build", "--strict"],
    ],
}

ORDER = [
    "deps",
    "i18n",
    "lint",
    "test",
    "selftest",
    "doctor",
    "config",
    "gendocs",
    "hygiene",
    "qa",
    "visual",
    "docs",
]


def _windows_font_dir() -> Path:
    """Return the folder Windows keeps its fonts in, without importing anything exotic."""
    return Path(os.environ.get("WINDIR") or os.environ.get("SYSTEMROOT") or r"C:\Windows") / "Fonts"


def _environment(home: Path | None = None) -> dict[str, str]:
    """Return the child environment: headless Qt, throwaway data, no bytecode noise.

    ``QT_QPA_PLATFORM`` is only a *default*: a developer who exports ``xcb`` keeps it, so
    ``visual-check.py --display`` is not silently rendered offscreen by the chain. The
    two CoachHUD directories point at a fresh temporary folder for every step, so no
    gate ever reads or writes the real configuration and data of the machine.
    """
    env = dict(os.environ)
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    # The offscreen plugin looks for its font directory inside the Qt package, and a
    # PySide6 wheel on Windows can ship without one: the platform then has no fonts, every
    # render comes out textless and every character looks like a missing glyph. Pointing
    # the basic font database at the system fonts is the documented knob, and it is only a
    # default like the platform above.
    if sys.platform == "win32":
        env.setdefault("QT_QPA_FONTDIR", str(_windows_font_dir()))
    # No gate may open a window: a bare ``coachhud`` invocation stays headless here.
    env["COACHHUD_NO_GUI"] = "1"
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("COACHHUD_GATE", "1")
    if home is not None:
        env["COACHHUD_HOME"] = str(home / "data")
        env["COACHHUD_CONFIG_HOME"] = str(home / "config")
        env.pop("COACHHUD_CONFIG", None)
    return env


def _run(cmd: list[str], env: dict[str, str]) -> int:
    print(f"$ {' '.join(cmd)}", flush=True)
    started = time.monotonic()
    completed = subprocess.run(cmd, cwd=ROOT, env=env, check=False)
    elapsed = time.monotonic() - started
    status = "ok" if completed.returncode == 0 else f"FAILED ({completed.returncode})"
    print(f"  -> {status} in {elapsed:.1f}s\n", flush=True)
    return completed.returncode


def main(argv: list[str] | None = None) -> int:
    """Run the requested steps in order and return the first failing exit code."""
    parser = argparse.ArgumentParser(description="CoachHUD gate runner")
    parser.add_argument(
        "steps",
        nargs="*",
        default=["all"],
        choices=[*ORDER, "all"],
        help="steps to run (default: all)",
    )
    args = parser.parse_args(argv)

    requested = ORDER if "all" in args.steps else [step for step in ORDER if step in args.steps]
    env = _environment()

    # The guard is not optional: it is the contract that keeps gates inside .venv.
    code = _run([PY, VENV_GUARD], env)
    if code != 0:
        print("gate chain aborted: not running inside .venv", file=sys.stderr)
        return code

    for step in requested:
        if step == "deps" and sys.platform == "win32":
            # The manifest names Linux runtime libraries: nothing to check on Windows.
            print("=== deps ===\n  -> skipped on Windows (the venv is the whole dependency)\n")
            continue
        print(f"=== {step} ===", flush=True)
        # One temporary root per step: a gate that writes a config, a memory database
        # or a log leaves it behind with the folder, never in the user's home.
        with tempfile.TemporaryDirectory(
            prefix=f"coachhud-gate-{step}-", ignore_cleanup_errors=True
        ) as home:
            step_env = _environment(Path(home))
            for cmd in STEPS[step]:
                code = _run(cmd, step_env)
                if code != 0:
                    print(f"gate failed at step '{step}'", file=sys.stderr)
                    return code
    print("all gates passed" if requested else "nothing to do")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
