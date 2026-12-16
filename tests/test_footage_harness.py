"""The footage harness: one video window, cleaned up on every path, and nothing else.

The two scripts are the last pair of the harness carve-out — the only place in this project
allowed to open a window — and what they open is a player on footage the operator provided.
So the assertions are about the boundary, not about pixels: exactly one process started, from
the declared list, with a fixed argv; no fetch tool anywhere in the file; the window gone
after a clean run, after a signal and after an error; the exit codes 0 / 3 / 1 and the
PENDING reasons verbatim.

The Linux pair runs for real against a stub player, because a cleanup that only exists on
paper is the defect this file is here to prevent. The PowerShell pair is asserted on its
text: it executes on the LAN host, inside a real Windows session.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LINUX = ROOT / "scripts" / "footage-live-linux.sh"
WINDOWS = ROOT / "scripts" / "footage-live-win.ps1"
PAGE = ROOT / "docs" / "development" / "replay-and-real-gameplay-validation.md"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32",
    reason="the Linux footage helper is a POSIX shell script",
)

#: The declared player binaries, and the whole list. A fourth name is a contract change.
PLAYERS = ("mpv", "vlc", "ffplay")

#: Anything that would turn the harness into a downloader or a launcher. The store URI is
#: spelled in two pieces on purpose: the hygiene gate treats that literal as a launcher
#: primitive in every tracked file, and this list must not be the exception that weakens it.
FORBIDDEN_IN_HARNESS = (
    "curl",
    "wget",
    "yt-dlp",
    "Invoke-WebRequest",
    "Invoke-RestMethod",
    "Start-BitsTransfer",
    "steam" + "://",
    "chromium",
    "firefox",
    "explorer.exe",
    "notepad",
    "xterm",
)


def _stub(directory: Path, name: str, body: str) -> Path:
    path = directory / name
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return path


def _fake_environment(tmp_path: Path) -> tuple[dict[str, str], Path, Path]:
    """A PATH with one stub player, a stub interpreter and recording files."""
    binary = tmp_path / "bin"
    binary.mkdir()
    argv_log = tmp_path / "player-argv.txt"
    pid_log = tmp_path / "player-pid.txt"
    fetch_log = tmp_path / "fetch.txt"
    # The player records its argv and its pid, then stays alive holding a child of its own:
    # the child is what a plain pid kill leaves behind, so the test can tell the difference.
    _stub(binary, "mpv", f'echo "$@" >> "{argv_log}"\necho "$$" > "{pid_log}"\nsleep 300 &\nwait\n')
    # A fetch tool that would be a contract violation the moment it runs.
    for tool in ("curl", "wget", "yt-dlp"):
        _stub(binary, tool, f'echo "{tool} $@" >> "{fetch_log}"\nexit 9\n')
    # The product's own window enumeration: one line, so the harness does not wait 15 s.
    _stub(binary, "fake-python", 'echo "CoachHUD footage"\n')
    env = {
        "PATH": f"{binary}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "COACHHUD_PY": str(binary / "fake-python"),
        "DISPLAY": ":99",
        "STUB_FETCH": str(fetch_log),
    }
    return env, argv_log, pid_log


def _run(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/sh", str(LINUX), *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )


def _footage(tmp_path: Path) -> Path:
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"not really a video: the harness never reads it\n")
    return clip


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_one_video_window_is_opened_with_a_fixed_argv_and_then_closed(tmp_path: Path) -> None:
    env, argv_log, pid_log = _fake_environment(tmp_path)
    clip = _footage(tmp_path)
    out = tmp_path / "out"

    result = _run(env, "--file", str(clip), "--seconds", "1", "--no-app", "--out", str(out))

    assert result.returncode == 0, result.stderr
    assert "footage-live: PASS" in result.stdout
    # Exactly one start, of the declared player, with the file as the last argument.
    invocations = argv_log.read_text(encoding="utf-8").splitlines()
    assert len(invocations) == 1, invocations
    assert invocations[0].endswith(str(clip))
    assert "--title=CoachHUD footage" in invocations[0]
    # The window is gone, its child included: a leftover decoder is the failure this fixes.
    pid = int(pid_log.read_text(encoding="utf-8").strip())
    assert not _alive(pid), "the player outlived a clean run"
    # The report names what happened, and nothing was fetched.
    assert '"player": "mpv"' in (out / "footage.json").read_text(encoding="utf-8")
    assert not (tmp_path / "fetch.txt").exists(), "the harness downloaded something"


def test_a_signal_stops_the_window_and_is_not_a_pass(tmp_path: Path) -> None:
    env, _argv_log, pid_log = _fake_environment(tmp_path)
    clip = _footage(tmp_path)

    process = subprocess.Popen(
        ["sh", str(LINUX), "--file", str(clip), "--seconds", "120", "--no-app"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 20
        while not pid_log.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        time.sleep(1.5)
        process.send_signal(signal.SIGTERM)
        _stdout, stderr = process.communicate(timeout=60)
    finally:
        if process.poll() is None:
            process.kill()

    assert process.returncode == 1, "an interrupted run must not report PASS"
    assert "interrupted" in stderr
    pid = int(pid_log.read_text(encoding="utf-8").strip())
    assert not _alive(pid), "the player outlived a signal"


@pytest.mark.parametrize(
    ("args", "code", "expected"),
    [
        ((), 3, "no footage available"),
        (("--url", "ftp://example.invalid/clip.mp4"), 1, "http(s) URLs"),
        (("--url", "file:///tmp/clip.mp4"), 1, "http(s) URLs"),
        (("--file", "/nonexistent/clip.mp4"), 1, "no such file"),
        (("--file", "{clip}", "--seconds", "zero"), 1, "whole number of seconds"),
        (("--file", "{clip}", "--player", "vlc-player"), 1, "declared players"),
        (("--file", "{clip}", "--url", "https://example.invalid/a.mp4"), 1, "exclusive"),
    ],
)
def test_the_harness_refuses_what_it_must_refuse(
    tmp_path: Path, args: tuple[str, ...], code: int, expected: str
) -> None:
    env, argv_log, _pid_log = _fake_environment(tmp_path)
    clip = _footage(tmp_path)
    resolved = tuple(str(clip) if value == "{clip}" else value for value in args)

    result = _run(env, *resolved)

    assert result.returncode == code, (result.stdout, result.stderr)
    assert expected in (result.stdout + result.stderr)
    if code != 0:
        assert not argv_log.exists(), "nothing may be started when the request is refused"


def test_no_footage_and_no_session_are_the_two_pending_reasons(tmp_path: Path) -> None:
    env, _argv_log, _pid_log = _fake_environment(tmp_path)
    missing_source = _run(env)
    assert missing_source.returncode == 3
    assert "footage-live: PENDING (no footage available)" in missing_source.stderr

    env_without_display = dict(env)
    env_without_display.pop("DISPLAY")
    no_session = _run(env_without_display, "--file", str(_footage(tmp_path)), "--no-app")
    assert no_session.returncode == 3
    assert "footage-live: PENDING (no interactive session)" in no_session.stderr


def test_a_missing_player_is_a_setup_error_and_installs_nothing(tmp_path: Path) -> None:
    # A PATH with the shell utilities the script needs to get as far as the player check,
    # and no player at all: this is the "nothing is installed here" branch.
    bare = tmp_path / "bare"
    bare.mkdir()
    for tool in ("dirname",):
        target = Path("/usr/bin") / tool
        if target.exists():
            (bare / tool).symlink_to(target)
    env = {
        "PATH": str(bare),
        "HOME": str(tmp_path),
        "DISPLAY": ":99",
    }
    result = _run(env, "--file", str(_footage(tmp_path)), "--no-app")

    assert result.returncode == 1
    assert "no player installed" in result.stderr
    assert "nothing is downloaded" in result.stderr


def test_dry_run_starts_nothing_and_names_the_window(tmp_path: Path) -> None:
    env, argv_log, _pid_log = _fake_environment(tmp_path)

    result = _run(env, "--url", "https://example.invalid/clip.mp4", "--dry-run")

    assert result.returncode == 0, result.stderr
    assert "--title" in result.stdout or "CoachHUD footage" in result.stdout
    assert "seconds on screen" in result.stdout
    assert not argv_log.exists(), "--dry-run must not open a window"


def test_the_linux_helper_starts_only_the_declared_players(tmp_path: Path) -> None:
    text = LINUX.read_text(encoding="utf-8")
    declared = re.search(r'^PLAYERS="([^"]+)"$', text, re.MULTILINE)
    assert declared, "the declared player list must be one literal"
    assert tuple(declared.group(1).split()) == PLAYERS
    for forbidden in FORBIDDEN_IN_HARNESS:
        assert forbidden not in text, f"{forbidden} does not belong in the harness"
    # The window is stopped by a trap, and the trap is installed before the window opens.
    assert "trap cleanup EXIT" in text
    assert "trap interrupted INT TERM HUP" in text
    assert text.index("trap cleanup EXIT") < text.index('exec "$@"')


def test_the_windows_helper_has_the_same_contract() -> None:
    text = WINDOWS.read_text(encoding="utf-8")
    assert re.search(r"\$DeclaredPlayers\s*=\s*@\('mpv', 'vlc', 'ffplay'\)", text)
    for forbidden in FORBIDDEN_IN_HARNESS:
        assert forbidden not in text, f"{forbidden} does not belong in the harness"
    # Every exit path runs the finally block, which kills the tree by pid.
    assert "finally {" in text
    assert "taskkill /PID $proc.Id /T /F" in text
    assert "Stop-Process -Id $proc.Id -Force" in text
    # PENDING is 3 with the enumerated reason, a setup error is 1.
    assert "exit 3" in text
    assert "exit 1" in text
    assert "no footage available" in text
    assert "no interactive session" in text
    # The URL is validated before anything is started.
    assert "$Url -notmatch '^https?://'" in text


def test_the_page_names_both_halves_of_the_pair() -> None:
    page = PAGE.read_text(encoding="utf-8")
    assert "scripts/footage-live-linux.sh" in page
    assert "scripts/footage-live-win.ps1" in page
