"""The remote build helper: `win|linux|auto`, the payloads, and the dual-boot rules.

Nothing here touches a network. ``--dry-run`` renders exactly the payload that would run on
the host, and ``auto`` is driven against a stand-in ``ssh``/``scp`` in ``PATH`` so the
"exactly one OS is booted" rule is proven offline: no host up is exit 3, both up is exit 1
and nothing is chosen, one up builds on that one.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "build-remote.sh"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32",
    reason="scripts/build-remote.sh is a POSIX shell script",
)
PRIVATE_IPV4 = re.compile(
    r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}"
    r"|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b"
)

#: A stand-in for ``ssh``: it answers the commands build-remote.sh sends, from environment
#: variables, so the report-to-exit-code mapping is proven without a machine.
FAKE_SSH = """#!/bin/sh
# Written by tests/test_remote_build_script.py: never used against a real host.
count=$#
eval "command_text=\\${$count}"
eval "host=\\${$((count - 1))}"
case "$host" in
    *"${FAKE_DOWN_HOST:-__no_host_is_down__}"*) exit 255 ;;
esac
case "$command_text" in
    "echo ok")
        echo ok
        ;;
    *'printf %s "$HOME"'*)
        printf '/home/user'
        ;;
    # Before the payload branch: the cleanup line names the payload it removes, and it is
    # the removal, not a second round, that has to be recorded.
    *rm\\ -f*)
        printf '%s\\n' "$command_text" >> "${FAKE_LOG:-/dev/null}"
        ;;
    *build-remote-*.sh* | *build-remote-*.ps1*)
        printf 'build-remote: fake round\\n'
        printf 'COACHHUD_ARTIFACTS=%s\\n' "${FAKE_ARTIFACTS:-/home/user/coachhud-build/dist}"
        ;;
esac
exit 0
"""

#: A stand-in for ``scp``: an upload is recorded, a download writes the file it was asked
#: for, so the "collect the artefacts" half is asserted on real files.
FAKE_SCP = """#!/bin/sh
# Written by tests/test_remote_build_script.py: never used against a real host.
count=$#
eval "source_path=\\${$((count - 1))}"
eval "dest_path=\\${$count}"
case "$source_path" in
    *:*)
        mkdir -p "$(dirname "$dest_path")"
        printf 'collected\\n' > "$dest_path"
        ;;
    *)
        printf 'upload %s\\n' "$dest_path" >> "${FAKE_LOG:-/dev/null}"
        ;;
esac
exit 0
"""


def _environment(tmp_path: Path, **extra: str) -> dict[str, str]:
    """A clean environment: no dotenv, no host from the developer's machine."""
    environment = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(tmp_path),
        # No dotenv at all: a developer's gitignored .build.env must not change the result.
        "COACHHUD_BUILD_ENV": "",
        "BUILD_HOST": "",
        "BUILD_HOST_WIN": "",
        "BUILD_HOST_LINUX": "",
        "BUILD_REMOTE_DEST": str(tmp_path / "collected"),
    }
    environment.update(extra)
    return environment


def _run(tmp_path: Path, *args: str, **extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["sh", str(SCRIPT), *args],
        cwd=tmp_path,
        env=_environment(tmp_path, **extra),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def _with_fakes(tmp_path: Path) -> dict[str, str]:
    """Put the ssh/scp stand-ins in PATH and return the extra environment they need."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name, body in (("ssh", FAKE_SSH), ("scp", FAKE_SCP)):
        path = bin_dir / name
        path.write_text(body, encoding="utf-8")
        path.chmod(0o755)
    log = tmp_path / "calls.log"
    log.write_text("", encoding="utf-8")
    return {"PATH": f"{bin_dir}:/usr/bin:/bin", "FAKE_LOG": str(log)}


def test_the_linux_dry_run_renders_the_whole_remote_round(tmp_path) -> None:
    completed = _run(tmp_path, "linux", "--ref", "v1.14.0", "--dry-run")
    assert completed.returncode == 0, completed.stderr
    payload = completed.stdout
    assert "target: linux" in payload
    assert "ref: v1.14.0" in payload
    # The checkout, the environment, the gate chain, the build and the smoke tests: the
    # same round the Windows payload runs, with the tools this host has.
    assert 'git -C "$REPO" fetch --all --prune' in payload
    assert 'python3 -m venv "$REPO/.venv"' in payload
    assert 'pip install --quiet -e ".[dev,packaging]"' in payload
    assert "scripts/run_steps.py all" in payload
    assert "sh scripts/build-linux.sh" in payload
    assert "--doctor" in payload
    assert 'echo "COACHHUD_ARTIFACTS=$REPO/dist"' in payload


def test_the_windows_dry_run_renders_the_payload_that_already_exists(tmp_path) -> None:
    completed = _run(tmp_path, "win", "--ref", "v1.14.0", "--dry-run")
    assert completed.returncode == 0, completed.stderr
    payload = completed.stdout
    assert "target: win" in payload
    # One payload, not a second copy: @@REF@@ is the only thing this script substitutes.
    assert "@@REF@@" not in payload
    assert '$Ref = "v1.14.0"' in payload
    assert "build-exe.ps1" in payload


def test_an_unknown_platform_is_a_usage_error(tmp_path) -> None:
    completed = _run(tmp_path, "macos")
    assert completed.returncode == 2
    assert "usage: scripts/build-remote.sh win|linux|auto" in completed.stderr


def test_an_invalid_ref_is_rejected_before_anything_runs(tmp_path) -> None:
    completed = _run(tmp_path, "linux", "--ref", "main;rm -rf /")
    assert completed.returncode == 2
    assert "invalid ref" in completed.stderr


def test_a_missing_host_is_pending_not_an_error(tmp_path) -> None:
    for platform in ("win", "linux"):
        completed = _run(tmp_path, platform)
        assert completed.returncode == 3, platform
        assert "SKIP: BUILD_HOST_" in completed.stderr
        assert "REMOTE: pending" in completed.stderr


def test_auto_with_no_host_up_reports_pending(tmp_path) -> None:
    fakes = _with_fakes(tmp_path)
    completed = _run(
        tmp_path,
        "auto",
        BUILD_HOST_WIN="tester@windows.invalid",
        BUILD_HOST_LINUX="tester@linux.invalid",
        FAKE_DOWN_HOST=".",
        **fakes,
    )
    assert completed.returncode == 3, completed.stderr
    assert "SKIP: no host up" in completed.stderr
    assert "REMOTE: pending" in completed.stderr


def test_auto_refuses_to_choose_when_both_hosts_answer(tmp_path) -> None:
    """One machine cannot be booted twice: an ambiguous pair is an error, never a guess."""
    fakes = _with_fakes(tmp_path)
    completed = _run(
        tmp_path,
        "auto",
        BUILD_HOST_WIN="tester@windows.invalid",
        BUILD_HOST_LINUX="tester@linux.invalid",
        **fakes,
    )
    assert completed.returncode == 1, completed.stderr
    assert "AMBIGUOUS" in completed.stderr
    assert "windows.invalid" in completed.stderr and "linux.invalid" in completed.stderr


def test_auto_builds_on_the_one_host_that_answers(tmp_path) -> None:
    """The Linux OS is the booted one: the round is the Linux one, artefacts collected."""
    fakes = _with_fakes(tmp_path)
    completed = _run(
        tmp_path,
        "auto",
        BUILD_HOST_WIN="tester@windows.invalid",
        BUILD_HOST_LINUX="tester@linux.invalid",
        FAKE_DOWN_HOST="windows.invalid",
        FAKE_ARTIFACTS="/home/user/coachhud-build/dist",
        **fakes,
    )
    assert completed.returncode == 0, completed.stderr
    assert "build-remote: Linux build verified" in completed.stdout
    collected = tmp_path / "collected"
    assert (collected / "coachhud-linux-x64.tar.gz").is_file()
    assert (collected / "SHA256SUMS").is_file()
    # The payload lives outside the checkout and is removed on the way out. Inside it, a
    # payload left by an interrupted run made the next remote `test` step fail: the hygiene
    # gate scans everything under the repository, and the payload carries absolute paths.
    calls = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert "upload tester@linux.invalid:/tmp/coachhud-build-remote-" in calls
    assert "rm -f /tmp/coachhud-build-remote-" in calls
    assert "/home/user/coachhud-build/build-remote-" not in calls


def test_the_windows_round_is_the_one_that_runs_when_windows_answers(tmp_path) -> None:
    fakes = _with_fakes(tmp_path)
    completed = _run(
        tmp_path,
        "auto",
        BUILD_HOST_WIN="tester@windows.invalid",
        BUILD_HOST_LINUX="tester@linux.invalid",
        FAKE_DOWN_HOST="linux.invalid",
        FAKE_ARTIFACTS=r"D:\build\dist",
        **fakes,
    )
    assert completed.returncode == 0, completed.stderr
    assert "build-remote: Windows build verified" in completed.stdout
    collected = tmp_path / "collected"
    assert (collected / "coachhud-win64.zip").is_file()


def test_the_helper_never_carries_a_private_address() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    assert PRIVATE_IPV4.search(text) is None
