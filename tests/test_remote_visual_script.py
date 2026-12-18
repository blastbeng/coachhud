"""The remote visual helpers: the payloads are testable offline, the exit codes are the contract.

Nothing here touches a network. ``--dry-run`` renders exactly what would run inside the
logged-in session on each OS, a missing host is a setup error and not a silent PASS, and the
PENDING reasons are the enumerated ones — anything else must be exit 1.
"""

from __future__ import annotations

import getpass
import re
import socket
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
    # The value is the one captured right after the renderer: anything running between the two
    # — the walk, when it was asked for — would otherwise be reported as the renderer's result.
    assert '> "D:\\builds\\visual-win.rc" echo %VISUAL_RC%' in payload
    assert "set VISUAL_RC=%ERRORLEVEL%" in payload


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


def _linux_env_payload(tmp_path: Path) -> str:
    """Return the session-detection payload the dry run would upload."""
    completed = _run(
        LINUX,
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--repo",
        "/opt/builds/build",
        "--dry-run",
    )
    assert completed.returncode == 0, completed.stderr
    payload = completed.stdout.split("--- visual-env.sh ---", 1)[1]
    return payload.split("--- visual-run.sh ---", 1)[0]


def test_the_session_is_the_one_with_a_seat_not_the_manager_session(tmp_path) -> None:
    """GNOME on Wayland: the user has a manager session with no seat and no display.

    Picking the first session by number found that one, so a machine with a live desktop
    reported `no interactive session`. The payload runs here against a logind stand-in
    that reproduces the real answer of that machine, including the empty `Display` on the
    session object and the bare number on the user object.
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    loginctl = bin_dir / "loginctl"
    user = getpass.getuser()
    loginctl.write_text(
        f"""#!/bin/sh
case "$1 $2" in
    "list-sessions --no-legend")
        echo "1 1000 {user} - 2636 manager - no -"
        echo "2 1000 {user} seat0 2685 user tty2 no -"
        echo "62 1000 {user} - 58812 user - no -"
        ;;
esac
case "$1 $2 $3 $4" in
    "show-session 1 -p Class") echo manager ;;
    "show-session 1 -p Seat") echo "" ;;
    "show-session 2 -p Class") echo user ;;
    "show-session 2 -p Seat") echo seat0 ;;
    "show-session 2 -p Active") echo yes ;;
    "show-session 2 -p Type") echo wayland ;;
    "show-session 2 -p Display") echo "" ;;
    "show-session 2 -p WaylandDisplay") echo "" ;;
    "show-user {user} -p Display") echo 2 ;;
esac
""",
        encoding="utf-8",
    )
    loginctl.chmod(0o755)
    runtime = tmp_path / "run"
    runtime.mkdir()
    # `[ -S ]` wants a real socket: that is what the compositor leaves behind, and
    # closing it keeps the path.
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(runtime / "wayland-0"))
    listener.close()

    payload = tmp_path / "visual-env.sh"
    payload.write_text(_linux_env_payload(tmp_path), encoding="utf-8")
    completed = subprocess.run(
        ["sh", str(payload)],
        env={
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "XDG_RUNTIME_DIR": str(runtime),
            "HOME": str(tmp_path),
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
    report = dict(line.split("=", 1) for line in completed.stdout.splitlines() if "=" in line)
    assert report["SESSION"] == "2", report
    assert report["ACTIVE"] == "yes"
    assert report["DISPLAY"] == ":2", "the user display needs its colon"
    assert report["WAYLAND_DISPLAY"] == "wayland-0", "the socket names the compositor"
    assert report["XDG_SESSION_TYPE"] == "wayland"


def test_a_session_without_display_is_reported_as_no_session(tmp_path) -> None:
    """A user with no graphical session at all: the enumerated PENDING reason, verbatim."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    loginctl = bin_dir / "loginctl"
    user = getpass.getuser()
    loginctl.write_text(
        f"""#!/bin/sh
case "$1 $2" in
    "list-sessions --no-legend") echo "7 1000 {user} - 900 user pts/0 no -" ;;
esac
case "$1 $2 $3 $4" in
    "show-session 7 -p Class") echo user ;;
    "show-session 7 -p Seat") echo "" ;;
    "show-session 7 -p Active") echo yes ;;
    "show-session 7 -p Type") echo tty ;;
    "show-session 7 -p Display") echo "" ;;
    "show-session 7 -p WaylandDisplay") echo "" ;;
    "show-user {user} -p Display") echo "" ;;
esac
""",
        encoding="utf-8",
    )
    loginctl.chmod(0o755)
    runtime = tmp_path / "run"
    runtime.mkdir()
    payload = tmp_path / "visual-env.sh"
    payload.write_text(_linux_env_payload(tmp_path), encoding="utf-8")
    completed = subprocess.run(
        ["sh", str(payload)],
        env={
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "XDG_RUNTIME_DIR": str(runtime),
            "HOME": str(tmp_path),
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
    assert "DISPLAY=\n" in completed.stdout or completed.stdout.strip().endswith("DISPLAY=")
    assert "WAYLAND_DISPLAY=" not in completed.stdout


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
    assert completed.returncode == 1
    assert "invalid task name" in completed.stderr


@pytest.mark.parametrize("script", (WINDOWS, LINUX))
def test_a_locale_reaches_the_renderer_on_the_host(script, tmp_path) -> None:
    """`--locale` is what makes a level-3 run in de-DE or ru-RU possible at all."""
    completed = _run(
        script,
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--locale",
        "de-DE",
        "--dry-run",
    )
    assert completed.returncode == 0, completed.stderr
    payload = completed.stdout
    assert "locale: de-DE" in payload
    assert "--locale de-DE" in payload


@pytest.mark.parametrize("script", (WINDOWS, LINUX))
def test_without_a_locale_the_host_renders_the_whole_matrix(script, tmp_path) -> None:
    completed = _run(script, tmp_path, "--host", "tester@example.invalid", "--dry-run")
    assert completed.returncode == 0, completed.stderr
    assert "locale: (whole matrix)" in completed.stdout
    assert "--locale" not in completed.stdout


@pytest.mark.parametrize("script", (WINDOWS, LINUX))
def test_an_unknown_locale_is_a_setup_error_not_a_failed_render(script, tmp_path) -> None:
    """The shipped catalogs answer the question, so a typo never becomes "dump failed"."""
    completed = _run(script, tmp_path, "--host", "tester@example.invalid", "--locale", "xx-XX")
    assert completed.returncode == 1, completed.stderr
    assert "unknown locale 'xx-XX'" in completed.stderr
    assert "de-DE" in completed.stderr, "the error names the catalogs that do ship"


def test_the_windows_payload_can_run_the_packaged_build(tmp_path) -> None:
    """The artifact a user downloads has no scripts\\ tree: it reaches the same renderer."""
    completed = _run(
        WINDOWS,
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--build-dir",
        r"D:\builds",
        "--binary",
        r"D:\builds\dist\CoachHUD\CoachHUD.exe",
        "--dry-run",
    )
    assert completed.returncode == 0, completed.stderr
    payload = completed.stdout
    # A packaged build is a second front door to the gate, not the script: it takes the
    # CLI's own flag names (--visual-display/--visual-out), while the venv branch keeps the
    # script's (--display/--out). A live Windows run is what found the difference.
    assert (
        r'"D:\builds\dist\CoachHUD\CoachHUD.exe" --visual-check --visual-display --visual-out '
        r'"D:\builds\visual-remote"'
    ) in payload
    assert "scripts\\visual-check.py" not in payload.split("--- visual-win.cmd ---", 1)[1]


def test_the_linux_payload_can_run_the_packaged_build(tmp_path) -> None:
    completed = _run(
        LINUX,
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--repo",
        "/opt/builds/build",
        "--binary",
        "$HOME/build/dist/coachhud/coachhud",
        "--dry-run",
    )
    assert completed.returncode == 0, completed.stderr
    payload = completed.stdout
    assert (
        "$HOME/build/dist/coachhud/coachhud --visual-check --visual-display --visual-out "
        "/opt/builds/build/visual-remote"
    ) in payload
    assert (
        ".venv/bin/python scripts/visual-check.py"
        not in payload.split("--- visual-run.sh ---", 1)[1]
    )


@pytest.mark.parametrize(
    ("script", "extra"),
    (
        (
            WINDOWS,
            (
                "--build-dir",
                r"D:\builds",
                "--binary",
                r"D:\builds\dist\CoachHUD\CoachHUD.exe",
            ),
        ),
        (
            LINUX,
            (
                "--repo",
                "/opt/builds/build",
                "--binary",
                "$HOME/build/dist/coachhud/coachhud",
            ),
        ),
    ),
)
def test_a_packaged_run_takes_the_executables_locale_flag(script, extra, tmp_path) -> None:
    """`--locale` is the CLI's UI language; the renderer's language is `--visual-locale`.

    The executable accepts both, so the wrong one does not fail: it renders the whole matrix
    and quietly overrides the interface language, which is how a `--binary --locale en` run
    produced 64 images instead of 8.
    """
    completed = _run(
        script,
        tmp_path,
        "--host",
        "tester@example.invalid",
        *extra,
        "--locale",
        "de-DE",
        "--dry-run",
    )
    assert completed.returncode == 0, completed.stderr
    payload = completed.stdout
    assert "--visual-locale de-DE" in payload
    assert "--locale de-DE" not in payload


def test_a_packaged_run_checks_the_executable_and_not_the_venv() -> None:
    """A wrong --binary path is a setup error (exit 1), not one of the PENDING reasons."""
    for script in (WINDOWS, LINUX):
        text = script.read_text(encoding="utf-8")
        assert "BINARY_OK" in text
        assert "no executable at" in text
        assert "--binary" in text


# ------------------------------------------------------ the walk rides in the same round
def test_the_windows_walk_round_drives_the_walk_inside_the_same_task(tmp_path) -> None:
    """Level 3 renders the pixels; the walk is what proves the widgets behind them.

    One round on a dual-boot host is expensive, so the walk is appended to the same payload
    instead of asking for a second connection — and the renderer's own exit code stays the
    payload's contract, or a red render would be reported as a green walk.
    """
    completed = _run(
        WINDOWS,
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--build-dir",
        r"D:\builds",
        "--walk",
        "--dry-run",
    )
    assert completed.returncode == 0, completed.stderr
    payload = completed.stdout
    assert r"scripts\qa-walk.py --display --out" in payload
    assert r"D:\builds\qa-walk-remote" in payload
    assert r"D:\builds\walk.rc" in payload
    # The renderer's code is captured before the walk runs and written to the real rc file.
    assert "set VISUAL_RC=%ERRORLEVEL%" in payload
    assert '> "D:\\builds\\visual-win.rc" echo %VISUAL_RC%' in payload
    # Inside the payload, not in the header line that announces the walk.
    body = payload.split("--- visual-win.cmd ---")[-1]
    assert body.index("set VISUAL_RC=%ERRORLEVEL%") < body.index("qa-walk.py")


def test_the_linux_walk_round_runs_the_walk_after_the_renderer(tmp_path) -> None:
    completed = _run(
        LINUX,
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--build-dir",
        "$HOME/builds",
        "--walk",
        "--dry-run",
    )
    assert completed.returncode == 0, completed.stderr
    payload = completed.stdout
    assert "scripts/qa-walk.py --display --out $HOME/builds/qa-walk-remote" in payload
    assert 'echo "WALK_RC=$walk"' in payload
    # `set -eu` would abort on a red renderer: the payload keeps its code and carries on.
    assert "if .venv/bin/python scripts/visual-check.py" in payload
    assert payload.index("visual-check.py") < payload.index("qa-walk.py")
    assert "exit $visual" in payload


@pytest.mark.parametrize("script", (WINDOWS, LINUX))
def test_a_failed_walk_reports_the_failure_detail_not_the_first_step(script) -> None:
    """walk.json repeats ``detail`` on every passed step before the failure's own detail."""
    text = script.read_text(encoding="utf-8")
    assert "| tail -n 1)" in text
    details = [line for line in text.splitlines() if "detail=$(sed" in line or '"detail":' in line]
    assert details, "the script does not read the failure detail"
    assert all("head -n 1" not in line for line in details)


@pytest.mark.parametrize("script", (WINDOWS, LINUX))
def test_without_walk_the_payload_never_mentions_the_walk(script, tmp_path) -> None:
    """The walk is a separate question, and a routine render must not pay for it."""
    completed = _run(script, tmp_path, "--host", "tester@example.invalid", "--dry-run")
    assert completed.returncode == 0, completed.stderr
    assert "qa-walk.py" not in completed.stdout
    assert "walk: no" in completed.stdout


@pytest.mark.parametrize("script", (WINDOWS, LINUX))
def test_walk_with_a_packaged_binary_is_refused_before_anything_remote(script, tmp_path) -> None:
    """A packaged build ships no scripts/ tree, so the pair is a contradiction, not a render."""
    completed = _run(
        script,
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--binary",
        "some/where/coachhud",
        "--walk",
        "--dry-run",
    )
    assert completed.returncode == 1
    assert "--walk needs the checkout" in completed.stderr
    assert "PENDING" not in completed.stderr


@pytest.mark.parametrize("script", (WINDOWS, LINUX))
def test_update_baseline_reaches_the_renderer_and_is_refused_for_a_packaged_build(
    script, tmp_path
) -> None:
    """A platform's baselines are produced on the host that owns its fonts and DPI.

    The flag is forwarded only to the checkout renderer: a packaged build renders and
    checks, it never rewrites the reference images.
    """
    completed = _run(
        script,
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--update-baseline",
        "--dry-run",
    )
    assert completed.returncode == 0, completed.stderr
    assert "baseline: update (pulled back into tests/visual/baseline)" in completed.stdout
    assert "--update-baseline" in completed.stdout
    # The reference set is an offscreen render: the gate compares offscreen on the same tag.
    assert "visual-check.py --out" in completed.stdout
    assert "visual-check.py --display --out" not in completed.stdout

    refused = _run(
        script,
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--binary",
        "some/where/coachhud",
        "--update-baseline",
        "--dry-run",
    )
    assert refused.returncode == 1
    assert "--update-baseline needs the checkout" in refused.stderr
    assert "PENDING" not in refused.stderr


def test_linux_update_baseline_pins_the_runner_font_for_the_offscreen_reference(tmp_path) -> None:
    """The reference must be reachable from the runner, not only from the host's desktop font.

    Ubuntu 26.04 resolves Sans Serif to Noto Sans while the ubuntu runner uses DejaVu Sans; a
    reference rendered with the host default would fail every offscreen run on the same tag. The
    baseline render therefore pins DejaVu Sans, and a routine display render does not.
    """
    text = LINUX.read_text(encoding="utf-8")
    assert "<string>DejaVu Sans</string>" in text
    assert "include ignore_missing" in text
    completed = _run(
        LINUX,
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--update-baseline",
        "--dry-run",
    )
    assert completed.returncode == 0, completed.stderr
    assert "baseline font: DejaVu Sans (pinned for the offscreen reference)" in completed.stdout
    assert "FONTCONFIG_FILE=" in completed.stdout
    plain = _run(LINUX, tmp_path, "--host", "tester@example.invalid", "--dry-run")
    assert plain.returncode == 0, plain.stderr
    assert "baseline font: no" in plain.stdout
    assert "FONTCONFIG_FILE=" not in plain.stdout


@pytest.mark.parametrize("script", (WINDOWS, LINUX))
def test_the_helper_prints_the_renderers_diff_summary_not_only_the_skip(script) -> None:
    """The report needs a real number from level 3, so the summary line must travel back."""
    text = script.read_text(encoding="utf-8")
    assert "visual-check: (diffed|wrote|" in text
    assert "baseline difference" in text
    assert "no baseline/p" not in text


def test_the_windows_manual_round_runs_the_driver_in_the_same_task(tmp_path) -> None:
    """The manual pass opens one synthetic notepad, runs the driver, and closes it again."""
    completed = _run(
        WINDOWS,
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--build-dir",
        r"D:\builds",
        "--manual",
        "--dry-run",
    )
    assert completed.returncode == 0, completed.stderr
    payload = completed.stdout
    body = payload.split("--- visual-win.cmd ---")[-1]
    assert r"scripts\manual-pass.py --out" in body
    assert r"D:\builds\manual-remote" in body
    assert any(
        line.strip().startswith("start ") and line.strip().endswith("notepad.exe")
        for line in body.splitlines()
    )
    assert "taskkill /im notepad.exe /f" in body
    assert r"D:\builds\manual.rc" in body
    assert "scripts\\manual-pass.py" in payload.split("--- visual-win.cmd ---")[0]


def test_the_windows_manual_round_is_refused_for_a_packaged_build(tmp_path) -> None:
    completed = _run(
        WINDOWS,
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--binary",
        r"D:\builds\CoachHUD.exe",
        "--manual",
        "--dry-run",
    )
    assert completed.returncode == 1
    assert "--manual needs the checkout" in completed.stderr


def test_without_manual_the_payload_never_mentions_manual_pass(tmp_path) -> None:
    completed = _run(WINDOWS, tmp_path, "--host", "tester@example.invalid", "--dry-run")
    assert completed.returncode == 0, completed.stderr
    assert "manual-pass.py" not in completed.stdout
    assert "notepad.exe" not in completed.stdout
    assert "manual: no" in completed.stdout


def test_the_linux_manual_round_runs_the_driver_in_the_same_session(tmp_path) -> None:
    """The manual pass opens one synthetic xterm, runs the driver, and closes it again."""
    completed = _run(
        LINUX,
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--repo",
        "/opt/builds/coachhud-build",
        "--manual",
        "--dry-run",
    )
    assert completed.returncode == 0, completed.stderr
    payload = completed.stdout
    assert (
        "manual: scripts/manual-pass.py, pulled into artifacts/manual/remote-linux-<timestamp>"
        in payload
    )
    assert "session: logind, user scope through systemd-run --user --scope" in payload
    body = payload.split("--- visual-run.sh ---")[-1]
    assert (
        ".venv/bin/python scripts/manual-pass.py --out /opt/builds/coachhud-build/manual-pass-remote"
        in body
    )
    assert 'xterm -T "manual pass target" -geometry 100x30 -e sleep 600 &' in body
    assert "command -v xterm" in body
    assert "target=$!" in body
    assert 'kill "$target"' in body
    assert 'echo "MANUAL_RC=$manual"' in body
    # The manual driver runs after the renderer in the same user scope.
    assert body.index("scripts/visual-check.py --display") < body.index("scripts/manual-pass.py")


def test_the_linux_manual_round_is_refused_for_a_packaged_build(tmp_path) -> None:
    completed = _run(
        LINUX,
        tmp_path,
        "--host",
        "tester@example.invalid",
        "--binary",
        "/opt/builds/coachhud/dist/coachhud/coachhud",
        "--manual",
        "--dry-run",
    )
    assert completed.returncode == 1
    assert "--manual needs the checkout" in completed.stderr


def test_without_manual_the_linux_payload_never_mentions_manual_pass(tmp_path) -> None:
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
    assert "manual-pass.py" not in completed.stdout
    assert "xterm" not in completed.stdout
    assert "manual: no" in completed.stdout
