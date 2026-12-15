"""The remote probe helper: parametrised, self-cleaning, and quiet about who it talks to.

Nothing here touches a network. ``--dry-run`` renders exactly the payload that would be
scheduled on the Windows host, so the shape of the remote work is testable offline, and the
"no host configured" path is asserted to end in PENDING rather than an error.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "probe-remote-win.sh"

# The helper is a POSIX shell script: it is run from the Linux box that drives the
# Windows host, where `sh` exists. On a Windows machine there is no /usr/bin to run it
# from, and the payload assertions would be about the shell rather than the script.
pytestmark = pytest.mark.skipif(
    sys.platform == "win32",
    reason="scripts/probe-remote-win.sh is a POSIX shell script",
)
PRIVATE_IPV4 = re.compile(
    r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b"
)


def _run(tmp_path: Path, *args: str, **extra: str) -> subprocess.CompletedProcess[str]:
    environment = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(tmp_path),
        # No dotenv at all: a developer's gitignored .build.env must not change
        # what this gate proves.
        "COACHHUD_BUILD_ENV": "",
        "BUILD_HOST_WIN": "",
        "BUILD_HOST": "",
        "WIN_BUILD_DIR": "",
        **extra,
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
        "--window",
        "mspaint.exe",
        "--match",
        "Paint",
        "--task",
        "ProbePainting",
        "--dry-run",
    )
    assert completed.returncode == 0, completed.stderr
    payload = completed.stdout
    assert "tester@example.invalid" in payload
    assert r"D:\builds\repo" in payload
    assert 'start "" mspaint.exe' in payload
    assert "--probe-window Paint" in payload
    assert "taskkill /im mspaint.exe /f" in payload
    assert "ProbePainting" in payload
    # The payload is written to the build directory, never into the checkout.
    assert r"D:\builds\probe-win.txt" in payload


def test_no_host_is_a_pending_report_not_a_failure(tmp_path) -> None:
    completed = _run(tmp_path)
    assert completed.returncode == 3
    assert "SKIP: no Windows host" in completed.stderr
    assert "PROBE: pending" in completed.stderr


def test_an_invalid_task_name_is_refused_before_anything_remote(tmp_path) -> None:
    completed = _run(
        tmp_path, "--host", "tester@example.invalid", "--task", "bad name; rm", "--dry-run"
    )
    assert completed.returncode == 2
    assert "invalid task name" in completed.stderr


def test_the_dotenv_override_is_the_only_file_read(tmp_path) -> None:
    dotenv = tmp_path / "operator.env"
    dotenv.write_text("BUILD_HOST_WIN=tester@example.invalid\n", encoding="utf-8")

    completed = _run(tmp_path, "--dry-run", COACHHUD_BUILD_ENV=str(dotenv))

    assert completed.returncode == 0, completed.stderr
    assert "tester@example.invalid" in completed.stdout


def test_an_empty_override_reads_no_dotenv_at_all(tmp_path) -> None:
    # HOME is tmp_path for the run, so this is the user-level dotenv the script would
    # otherwise read; the empty override has to suppress it.
    config = tmp_path / ".config" / "coachhud"
    config.mkdir(parents=True)
    (config / "build.env").write_text("BUILD_HOST_WIN=tester@example.invalid\n", encoding="utf-8")

    completed = _run(tmp_path)

    assert completed.returncode == 3
    assert "SKIP: no Windows host" in completed.stderr


def test_the_script_carries_no_host_and_no_user_path() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    assert PRIVATE_IPV4.search(text) is None
    assert re.search(r"[A-Za-z]:\\\\?Users\\\\", text) is None
    # The host comes from the environment or a gitignored dotenv, never from the file.
    assert "BUILD_HOST_WIN" in text
    assert "known_hosts_coachhud_win" in text
