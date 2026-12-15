"""The remote probe helpers: parametrised, self-cleaning, and quiet about who they talk to.

Nothing here touches a network. ``--dry-run`` renders exactly the payloads that would be
uploaded to the host, so the shape of the remote work is testable offline, and the
"no host configured" path is asserted to end in PENDING rather than an error.

The Linux helper is also driven end to end against a stand-in ``ssh``/``scp`` in
``PATH``: the mapping from the remote report to the process exit code is the part that
used to be untested, and it is the part a person trusts when the report says PASS.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WINDOWS_SCRIPT = ROOT / "scripts" / "probe-remote-win.sh"
LINUX_SCRIPT = ROOT / "scripts" / "probe-remote-linux.sh"
SCRIPTS = [WINDOWS_SCRIPT, LINUX_SCRIPT]

# The helpers are POSIX shell scripts: they are run from the Linux box that drives the
# host, where `sh` exists. On a Windows machine there is no /usr/bin to run them from,
# and the payload assertions would be about the shell rather than the script.
pytestmark = pytest.mark.skipif(
    sys.platform == "win32",
    reason="scripts/probe-remote-*.sh are POSIX shell scripts",
)
PRIVATE_IPV4 = re.compile(
    r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b"
)

#: A stand-in for ``ssh``: it answers the commands scripts/probe-remote-linux.sh sends,
#: from environment variables, so the report-to-exit-code mapping is proven offline.
FAKE_SSH = """#!/bin/sh
# Written by tests/test_remote_probe_script.py: never used against a real host.
command_text=
for argument in "$@"; do
    command_text=$argument
done
case "$command_text" in
    *probe-env.sh*)
        printf 'XDG_RUNTIME_DIR=/run/user/1000\\n'
        printf 'DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus\\n'
        printf 'XDG_SESSION_TYPE=%s\\n' "${FAKE_SESSION_TYPE:-x11}"
        printf 'DISPLAY=%s\\n' "${FAKE_DISPLAY-:0}"
        printf 'WAYLAND_DISPLAY=%s\\n' "${FAKE_WAYLAND_DISPLAY:-}"
        printf 'ACTIVE=%s\\n' "${FAKE_ACTIVE:-yes}"
        ;;
    *probe-run.sh*)
        [ "${FAKE_ECHO_COMMAND:-0}" = 1 ] && printf 'command: %s\\n' "$command_text"
        printf '  frame: 1024x768 from mss\\n'
        printf '%s\\n' "${FAKE_REPORT:-capture-probe: PASS (window: xterm)}"
        if [ -n "${FAKE_SETUP:-}" ]; then
            printf 'PROBE_SETUP=%s\\n' "$FAKE_SETUP"
            exit 0
        fi
        printf 'PROBE_RC=%s\\n' "${FAKE_RC:-0}"
        ;;
    *VENV_OK*)
        [ "${FAKE_VENV:-1}" = 1 ] && printf 'VENV_OK\\n'
        ;;
    *HOME*)
        printf '%s\\n' "${FAKE_REMOTE_HOME:-/home/user}"
        ;;
    *)
        printf 'ok\\n'
        ;;
esac
exit 0
"""


def _fake_remote(tmp_path: Path) -> Path:
    """Create a `bin` directory holding the stand-in ssh and scp, and return it."""
    binary = tmp_path / "bin"
    binary.mkdir(exist_ok=True)
    for name, body in (("ssh", FAKE_SSH), ("scp", "#!/bin/sh\nexit 0\n")):
        tool = binary / name
        tool.write_text(body, encoding="utf-8")
        tool.chmod(0o755)
    return binary


def _run(tmp_path: Path, *args: str, **extra: str) -> subprocess.CompletedProcess[str]:
    script = Path(extra.pop("script", WINDOWS_SCRIPT))
    path = extra.pop("path", "/usr/bin:/bin")
    environment = {
        "PATH": path,
        "HOME": str(tmp_path),
        # No dotenv at all: a developer's gitignored .build.env must not change
        # what this gate proves.
        "COACHHUD_BUILD_ENV": "",
        "BUILD_HOST_WIN": "",
        "BUILD_HOST_LINUX": "",
        "BUILD_HOST": "",
        "WIN_BUILD_DIR": "",
        **extra,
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


def _run_linux(tmp_path: Path, *args: str, **extra: str) -> subprocess.CompletedProcess[str]:
    """Run the Linux helper against the stand-in ssh/scp, never against a network."""
    binary = _fake_remote(tmp_path)
    return _run(
        tmp_path,
        *args,
        script=LINUX_SCRIPT,
        path=f"{binary}:/usr/bin:/bin",
        **extra,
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
    text = WINDOWS_SCRIPT.read_text(encoding="utf-8")
    assert PRIVATE_IPV4.search(text) is None
    assert re.search(r"[A-Za-z]:\\\\?Users\\\\", text) is None
    # The host comes from the environment or a gitignored dotenv, never from the file.
    assert "BUILD_HOST_WIN" in text
    assert "known_hosts_coachhud_win" in text


def test_the_linux_dry_run_renders_both_payloads(tmp_path) -> None:
    completed = _run_linux(
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--build-dir",
        "/home/user/coachhud-build",
        "--dry-run",
    )

    assert completed.returncode == 0, completed.stderr
    payload = completed.stdout
    assert "tester@example.invalid" in payload
    assert "/home/user/coachhud-build" in payload
    # The display is discovered from logind and the probe runs in the user's own scope.
    assert "loginctl show-session" in payload
    assert "systemd-run --user --scope" in payload
    # One ordinary terminal window, closed again, and the probe reads that window.
    assert 'command -v "$window"' in payload
    assert "sleep 600" in payload
    assert "trap close_window EXIT INT TERM" in payload
    assert '--probe-window "$match"' in payload
    # On Wayland there is no window to open: the portal screen source is the target.
    assert "portal:screen" in payload
    # The synthetic target is an application, never a game and never a launcher.
    assert "notepad" not in payload
    # No launcher URI of any kind: the harness opens one application and nothing else.
    assert "steam" + "://" not in payload


def test_the_linux_script_carries_no_host_and_no_user_path() -> None:
    text = LINUX_SCRIPT.read_text(encoding="utf-8")
    assert PRIVATE_IPV4.search(text) is None
    assert "/home/" not in text
    assert "BUILD_HOST_LINUX" in text
    assert "known_hosts_coachhud_linux" in text


def test_the_linux_helper_without_a_host_is_pending(tmp_path) -> None:
    completed = _run_linux(tmp_path)

    assert completed.returncode == 3
    assert "SKIP: no Linux host" in completed.stderr
    assert "PROBE: pending" in completed.stderr


def test_the_linux_helper_reads_only_the_dotenv_it_is_given(tmp_path) -> None:
    config = tmp_path / ".config" / "coachhud"
    config.mkdir(parents=True)
    (config / "build.env").write_text("BUILD_HOST_LINUX=tester@example.invalid\n", encoding="utf-8")

    completed = _run_linux(tmp_path, "--host", "tester@example.invalid", "--dry-run")
    assert completed.returncode == 0, completed.stderr

    # The default list is suppressed, so the dotenv is not what supplied the host here.
    suppressed = _run_linux(tmp_path)
    assert suppressed.returncode == 3
    assert "SKIP: no Linux host" in suppressed.stderr


def test_the_linux_helper_needs_a_venv_in_the_build_directory(tmp_path) -> None:
    completed = _run_linux(
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--build-dir",
        "/home/user/coachhud-build",
        FAKE_VENV="0",
    )

    assert completed.returncode == 3
    assert "PENDING (no venv at BUILD_DIR)" in completed.stderr


def test_no_logged_in_session_is_pending_with_that_reason(tmp_path) -> None:
    completed = _run_linux(
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--build-dir",
        "/home/user/coachhud-build",
        FAKE_ACTIVE="no",
        FAKE_DISPLAY="",
        FAKE_WAYLAND_DISPLAY="",
    )

    assert completed.returncode == 3
    assert "PENDING (no interactive session)" in completed.stderr


def test_a_passing_remote_probe_exits_zero(tmp_path) -> None:
    completed = _run_linux(
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--build-dir",
        "/home/user/coachhud-build",
        FAKE_ECHO_COMMAND="1",
    )

    assert completed.returncode == 0, completed.stderr
    assert "capture-probe: PASS (window: xterm)" in completed.stdout
    assert "probe-remote-linux: PASS" in completed.stdout
    # The X11 session gets one synthetic window and looks for it by name.
    assert "COACH_OPEN_WINDOW=1" in completed.stdout
    assert "COACH_MATCH=xterm" in completed.stdout


def test_a_wayland_session_probes_the_portal_source_instead(tmp_path) -> None:
    completed = _run_linux(
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--build-dir",
        "/home/user/coachhud-build",
        FAKE_ECHO_COMMAND="1",
        FAKE_SESSION_TYPE="wayland",
        FAKE_DISPLAY="",
        FAKE_WAYLAND_DISPLAY="wayland-0",
        FAKE_REPORT="capture-probe: PASS (window: )",
    )

    assert completed.returncode == 0, completed.stderr
    # No window is opened: the compositor does not expose other applications' windows.
    assert "COACH_OPEN_WINDOW=0" in completed.stdout
    assert "COACH_MATCH=portal:screen" in completed.stdout


def test_a_pending_remote_probe_is_pending_and_keeps_the_reason(tmp_path) -> None:
    reason = "capture-probe: PENDING (no candidate window (nothing visible matches))"
    completed = _run_linux(
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--build-dir",
        "/home/user/coachhud-build",
        FAKE_RC="3",
        FAKE_REPORT=reason,
    )

    assert completed.returncode == 3
    assert reason in completed.stdout
    assert "PROBE: pending" in completed.stderr or "probe pending" in completed.stderr


def test_a_failing_remote_probe_is_an_error_not_a_pending(tmp_path) -> None:
    completed = _run_linux(
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--build-dir",
        "/home/user/coachhud-build",
        FAKE_RC="1",
        FAKE_REPORT="Traceback (most recent call last):",
    )

    assert completed.returncode == 1
    assert "the probe failed (exit 1)" in completed.stderr
    assert "PROBE: pending" not in completed.stderr


def test_a_missing_synthetic_target_is_a_setup_error_with_the_hint(tmp_path) -> None:
    completed = _run_linux(
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--build-dir",
        "/home/user/coachhud-build",
        FAKE_SETUP="no xterm on the host: install it, or pass --window",
    )

    assert completed.returncode == 1
    assert "no xterm on the host" in completed.stderr
    assert "PROBE: pending" not in completed.stderr


def test_the_two_linux_payloads_discover_the_session_the_same_way() -> None:
    """Session discovery is one snippet, copied: a fix in one helper must reach both.

    The probe and the visual run ask different questions of the same session, so they share
    the lookup verbatim. It drifted once already — both picked the manager session that
    `systemd --user` creates, and both reported `no interactive session` on a live desktop.
    """
    visual = (ROOT / "scripts" / "visual-remote-linux.sh").read_text(encoding="utf-8")
    probe = LINUX_SCRIPT.read_text(encoding="utf-8")

    def snippet(text: str) -> str:
        start = text.index("uid=$(id -u)")
        end = text.index('echo "ACTIVE=$active"')
        return text[start:end]

    assert snippet(probe) == snippet(visual)
    # The three parts of the fix, asserted once so the snippet itself cannot silently rot.
    shared = snippet(visual)
    assert "-p Class --value" in shared, "the session with a seat is the graphical one"
    assert 'show-user "$(id -un)" -p Display' in shared, "GNOME publishes Display on the user"
    assert '[ -S "$runtime/wayland-0" ]' in shared, "the socket is the fallback for Wayland"
    assert 'display=":$display"' in shared, "logind reports a bare number"


@pytest.mark.parametrize("script", SCRIPTS, ids=["windows", "linux"])
def test_the_helpers_are_executable_shell_scripts(script: Path) -> None:
    assert script.is_file()
    assert script.stat().st_mode & 0o111, f"{script.name} is not executable"
    first_line = script.read_text(encoding="utf-8").splitlines()[0]
    assert first_line == "#!/bin/sh"
