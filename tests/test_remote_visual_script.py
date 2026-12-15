"""The remote visual helpers: the payloads are testable offline, the exit codes are the contract.

Nothing here touches a network. ``--dry-run`` renders exactly what would run inside the
logged-in session on each OS, a missing host is a setup error and not a silent PASS, and the
PENDING reasons are the enumerated ones — anything else must be exit 1.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = ROOT / "scripts" / "visual-remote-win.sh"
LINUX = ROOT / "scripts" / "visual-remote-linux.sh"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32",
    reason="the remote visual helpers are POSIX shell scripts",
)
PRIVATE_IPV4 = re.compile(
    r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b"
)
#: The only reasons these helpers may report as PENDING, verbatim from the brief.
PENDING_REASONS = (
    "other-os: down",
    "no interactive session",
    "no venv at BUILD_DIR",
    "portal denied",
    "dump failed",
)


def _run(script: Path, tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    environment = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(tmp_path),
        # No dotenv at all: a developer's gitignored .build.env must not change
        # what this gate proves.
        "COACHHUD_BUILD_ENV": "",
        "BUILD_HOST_WIN": "",
        "BUILD_HOST_LINUX": "",
        "BUILD_HOST": "",
        "WIN_BUILD_DIR": "",
        "LINUX_BUILD_DIR": "",
        "LINUX_REPO": "",
        "VISUAL_OUT_DIR": "",
    }
    return subprocess.run(
        ["sh", str(script), *args],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def test_the_windows_dry_run_renders_the_payload_from_the_arguments(tmp_path) -> None:
    completed = _run(
        WINDOWS,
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
    # The redirect goes first: "echo 1>file" makes cmd read the digit as a handle and print
    # "ECHO is off.", "echo 1 > file" writes a trailing space. A live run showed both.
    assert '> "D:\\builds\\visual-win.rc" echo %ERRORLEVEL%' in payload


def test_the_linux_dry_run_renders_both_payloads(tmp_path) -> None:
    completed = _run(
        LINUX,
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--repo",
        "/opt/builds/coachhud-build",
        "--dry-run",
    )
    assert completed.returncode == 0, completed.stderr
    payload = completed.stdout
    # The display is read from logind, never guessed from the SSH environment.
    assert "loginctl list-sessions" in payload
    assert "WaylandDisplay" in payload
    # And the render lands in the user's own scope, on the real display.
    assert (
        "scripts/visual-check.py --display --out /opt/builds/coachhud-build/visual-remote"
        in payload
    )
    assert "session: logind, user scope through systemd-run" in payload


@pytest.mark.parametrize("script", (WINDOWS, LINUX))
def test_a_missing_host_is_a_setup_error_not_a_pending_report(script, tmp_path) -> None:
    completed = _run(script, tmp_path)
    assert completed.returncode == 1
    assert "no Windows host" in completed.stderr or "no Linux host" in completed.stderr
    assert "PENDING" not in completed.stderr


@pytest.mark.parametrize("script", (WINDOWS, LINUX))
def test_the_pending_reasons_are_the_enumerated_ones(script) -> None:
    text = script.read_text(encoding="utf-8")
    found = set(re.findall(r'pending "(.*?)"', text))
    assert found, "the script reports no PENDING reason"
    for reason in found:
        assert any(reason.startswith(allowed) for allowed in PENDING_REASONS), reason


@pytest.mark.parametrize("script", (WINDOWS, LINUX))
def test_the_scripts_carry_no_host_and_no_user_path(script) -> None:
    text = script.read_text(encoding="utf-8")
    assert PRIVATE_IPV4.search(text) is None
    assert re.search(r"[A-Za-z]:\\\\?Users\\\\", text) is None
    assert "BUILD_HOST" in text
    assert "known_hosts_coachhud_" in text


def test_an_invalid_task_name_is_refused_before_anything_remote(tmp_path) -> None:
    completed = _run(
        WINDOWS, tmp_path, "--host", "tester@example.invalid", "--task", "bad name; rm", "--dry-run"
    )
    assert completed.returncode == 2
    assert "invalid task name" in completed.stderr
