"""The remote visual helper: the payload is testable offline, the exit codes are the contract.

Nothing here touches a network. ``--dry-run`` renders exactly the payload the scheduled task
would run, a missing host is a setup error and not a silent PASS, and the PENDING reasons are
the enumerated ones — anything else must be exit 1.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "visual-remote-win.sh"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32",
    reason="scripts/visual-remote-win.sh is a POSIX shell script",
)
PRIVATE_IPV4 = re.compile(
    r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b"
)
#: The only reasons this helper may report as PENDING, verbatim from the brief.
PENDING_REASONS = (
    "other-os: down",
    "no interactive session",
    "no venv at BUILD_DIR",
    "dump failed",
)


def _run(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    environment = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(tmp_path),
        "BUILD_HOST_WIN": "",
        "BUILD_HOST": "",
        "WIN_BUILD_DIR": "",
    }
    return subprocess.run(
        ["sh", str(SCRIPT), *args],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def test_dry_run_renders_the_payload_from_the_arguments(tmp_path) -> None:
    completed = _run(
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--build-dir",
        r"D:\builds",
        "--task",
        "PaintVisual",
        "--dry-run",
    )
    assert completed.returncode == 0, completed.stderr
    payload = completed.stdout
    assert "tester@example.invalid" in payload
    assert r"D:\builds\repo" in payload
    assert "PaintVisual" in payload
    # The payload runs the renderer the gate uses, on the real display, into its own folder.
    assert r"scripts\visual-check.py --display" in payload
    assert '--out "D:\\builds\\visual-remote"' in payload
    # And it writes its exit code to a file, because a localized schtasks proves nothing.
    # The redirect goes first: "echo 1>file" makes cmd read the digit as a handle and print
    # "ECHO is off.", "echo 1 > file" writes a trailing space. A live run showed both.
    assert '> "D:\\builds\\visual-win.rc" echo %ERRORLEVEL%' in payload


def test_a_missing_host_is_a_setup_error_not_a_pending_report(tmp_path) -> None:
    completed = _run(tmp_path)
    assert completed.returncode == 1
    assert "no Windows host" in completed.stderr
    assert "PENDING" not in completed.stderr


def test_an_invalid_task_name_is_refused_before_anything_remote(tmp_path) -> None:
    completed = _run(
        tmp_path, "--host", "tester@example.invalid", "--task", "bad name; rm", "--dry-run"
    )
    assert completed.returncode == 2
    assert "invalid task name" in completed.stderr


def test_the_pending_reasons_are_the_enumerated_ones() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    found = set(re.findall(r'pending "(.*?)"', text))
    assert found, "the script reports no PENDING reason"
    for reason in found:
        assert any(reason.startswith(allowed) for allowed in PENDING_REASONS), reason


def test_the_script_carries_no_host_and_no_user_path() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    assert PRIVATE_IPV4.search(text) is None
    assert re.search(r"[A-Za-z]:\\\\?Users\\\\", text) is None
    assert "BUILD_HOST_WIN" in text
    assert "known_hosts_coachhud_win" in text
