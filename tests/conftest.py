"""Test isolation: every test writes into a throwaway directory, never the user's.

The suite must be safe to run on a machine where CoachHUD is installed and in use. Two
things make that true and both live here:

* ``QT_QPA_PLATFORM`` becomes ``offscreen`` only when the developer has not chosen a
  platform, so a display run stays possible;
* ``COACHHUD_HOME`` and ``COACHHUD_CONFIG_HOME`` point at a temporary folder for the whole
  session, and the real configuration and data folders are snapshotted before the first
  test and compared at the end. A test that writes a memory database or a log into the
  user's home fails the suite in :func:`pytest_sessionfinish` instead of going unnoticed.
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
from pathlib import Path

import pytest

# The platform must be decided before any test imports PySide6.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# The offscreen plugin finds no fonts inside a PySide6 wheel on Windows and then paints no
# text at all: every render would be textless and every character would look like a
# missing glyph. The basic font database reads `QT_QPA_FONTDIR`, so point it at the system
# fonts — same rule as the platform, a default the developer can override.
if sys.platform == "win32":
    os.environ.setdefault(
        "QT_QPA_FONTDIR",
        str(
            Path(os.environ.get("WINDIR") or os.environ.get("SYSTEMROOT") or r"C:\Windows")
            / "Fonts"
        ),
    )

#: The two folders the app owns on a real machine; the suite must not touch them.
REAL_DIRS: tuple[Path, ...] = (
    Path.home() / ".config" / "coachhud",
    Path.home() / ".local" / "share" / "coachhud",
)


def _snapshot(folders: tuple[Path, ...]) -> dict[str, tuple[tuple[str, int], ...]]:
    """Return a comparable listing of every file under ``folders``."""
    seen: dict[str, tuple[tuple[str, int], ...]] = {}
    for folder in folders:
        entries: list[tuple[str, int]] = []
        if folder.exists():
            for path in sorted(folder.rglob("*")):
                try:
                    entries.append((str(path.relative_to(folder)), path.stat().st_size))
                except OSError:  # a file that vanished mid-listing is not a change
                    continue
        seen[str(folder)] = tuple(entries)
    return seen


_SESSION_HOME: tempfile.TemporaryDirectory[str] | None = None
# Taken at import time, not in the fixture: a run that collects nothing (a mistyped path, a
# `-k` that selects no test, `--collect-only`) never starts the fixture, and comparing against
# an empty baseline would then report every real file as "written by the tests".
_BEFORE: dict[str, tuple[tuple[str, int], ...]] = _snapshot(REAL_DIRS)


@pytest.fixture(scope="session", autouse=True)
def isolated_app_directories() -> object:
    """Point both CoachHUD folders at one temporary directory for the whole session."""
    global _SESSION_HOME
    # ``ignore_cleanup_errors``: a test that leaves a SQLite handle open makes Windows refuse
    # to remove the temporary folder, and that is housekeeping, not a result. The assertion
    # that matters — the real folders are untouched — lives in ``pytest_sessionfinish``.
    _SESSION_HOME = tempfile.TemporaryDirectory(
        prefix="coachhud-tests-", ignore_cleanup_errors=True
    )
    root = Path(_SESSION_HOME.name)
    previous = {
        key: os.environ.get(key)
        for key in ("COACHHUD_HOME", "COACHHUD_CONFIG_HOME", "COACHHUD_CONFIG")
    }
    os.environ["COACHHUD_HOME"] = str(root / "data")
    os.environ["COACHHUD_CONFIG_HOME"] = str(root / "config")
    os.environ.pop("COACHHUD_CONFIG", None)
    yield root
    for key, value in previous.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    _close_the_app_log()
    _SESSION_HOME.cleanup()
    _SESSION_HOME = None


def _live_coaching_loops() -> list[threading.Thread]:
    """Return the coaching timer threads that are still ticking."""
    return [
        thread
        for thread in threading.enumerate()
        if thread.name == "coachhud-continuous" and thread.is_alive()
    ]


@pytest.fixture(autouse=True)
def no_coaching_loop_outlives_a_test() -> object:
    """No test may leave a coaching timer ticking into the next one.

    ``MainWindow`` starts its timer on construction and that timer looks at the screen:
    a window built without closing it left a ``coachhud-continuous`` thread alive for the
    rest of the session, which is how a Windows runner crashed inside a Win32 window
    enumeration while another test was running. The loop is stopped either way, so one
    leak cannot poison the run, and the test that leaked is named in the failure.
    """
    yield
    leaked = _live_coaching_loops()
    for thread in leaked:
        owner = getattr(getattr(thread, "_target", None), "__self__", None)
        if owner is not None and hasattr(owner, "stop"):
            owner.stop()
        thread.join(2.0)
    if leaked:
        raise AssertionError(
            f"the test left {len(leaked)} coaching loop(s) running: pass "
            "trigger_threaded=False or close the window"
        )


def _close_the_app_log() -> None:
    """Release the log file before the temporary folder is deleted.

    Windows refuses to remove a file another handle still owns, and the rotating handler the
    app installed holds ``coachhud.log`` open: without this the teardown fails with WinError 32.
    """
    try:
        from coachhud import applog
    except Exception:  # pragma: no cover - a broken import cannot hold a handler
        return
    applog.shutdown()


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Fail the run when the suite wrote into the real user directories."""
    after = _snapshot(REAL_DIRS)
    changed = [key for key, value in after.items() if _BEFORE.get(key, ()) != value]
    if changed:
        print(
            "tests wrote into the real CoachHUD directories: " + ", ".join(changed),
            flush=True,
        )
        session.exitstatus = 1
