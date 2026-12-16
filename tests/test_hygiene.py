"""The hygiene gate must catch what it claims to catch, and pass on the tree.

This file is listed in the gate's explicit exception set because it has to contain
sample strings that look like violations.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check-hygiene.py"

VIOLATIONS = [
    "http://192.168.1.20:8080/v1",
    "host: 10.4.4.9",
    "gateway at 172.20.0.3",
    "see fd12:3456:789a::1 for details",
    "connect to devbox.local",
    "backup runs on nas.lan",
    "/home/somebody/projects/coachhud",
    r"C:\Users\somebody\AppData\Roaming",
    "token ghp_0123456789abcdefghijABCDEF",
    "glpat-abcdefghij1234",
    "AKIAIOSFODNN7EXAMPLE",
    "xoxb-1234567890-abcdefghij",
    "sk-proj-abcdefghijklmnop1234",
    "-----BEGIN RSA PRIVATE KEY-----",
    "we call SendInput here",
    "then keybd_event(vk, 0, 0, 0)",
    "SetWindowsHookEx(WH_KEYBOARD_LL, proc, 0, 0)",
    "ReadProcessMemory(h, addr, buf, size, None)",
    "with scapy sniffing on the wire",
    "mitmproxy --mode regular",
    "run it with sudo please",
    "os.startfile(game_path)",
    'subprocess.call(["xdg-open", "steam://rungameid/1"])',
    'password = "Xk9f2LmQ7vB4nR8tZ1"',
    "api_key=Zx8Qw3Er5Ty7Ui9Op1As",
]

CLEAN = [
    "https://blastbeng.github.io/coachhud/",
    "base_url = 'http://127.0.0.1:4000/v1'",
    "data lives in ~/.local/share/coachhud",
    'api_key = ""',
    'api_key_env = "COACH_API_KEY"',
    "max_tokens = 700",
    'tokenizer = "cl100k"',
    "windows-capture>=1.3.0; sys_platform == 'win32'",
    "Placeholder: <litellm-host>",
    "score = 0.92",
]


def _load_gate():
    spec = importlib.util.spec_from_file_location("check_hygiene", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def gate():
    return _load_gate()


@pytest.mark.parametrize("line", VIOLATIONS)
def test_violations_are_flagged(gate, line: str) -> None:
    assert gate.check_line(line), f"not flagged: {line}"


@pytest.mark.parametrize("line", CLEAN)
def test_clean_lines_pass(gate, line: str) -> None:
    assert gate.check_line(line) == [], f"false positive: {line}"


def test_launcher_primitives_are_flagged(gate) -> None:
    for line in ('webbrowser: "steam://rungameid/730"', "Start-Process -FilePath game.exe"):
        assert gate.check_line(line), line
    # The smoke test in the build script is not a game launcher: it runs the artefact.
    assert gate.check_line("Start-Process -FilePath $Exe", "scripts/build-exe.ps1") == []


def test_only_the_harness_group_may_launch_a_window(gate) -> None:
    # The six harness scripts are the declared carve-out: each pair opens one non-game
    # window (or one video window) on the test machine and closes it on every exit path.
    for rel in (
        "scripts/probe-remote-win.sh",
        "scripts/probe-remote-linux.sh",
        "scripts/visual-remote-win.sh",
        "scripts/visual-remote-linux.sh",
        "scripts/footage-live-win.ps1",
        "scripts/footage-live-linux.sh",
    ):
        assert gate.check_line("Start-Process -FilePath mpv", rel) == [], rel
        assert gate.check_line("xdg-open something", rel) == [], rel
    # Everywhere else the primitive is a defect, the app included, and the carve-out is a
    # closed list: a new script does not inherit it because it happens to live in scripts/.
    for rel in (
        "coachhud/ui/app.py",
        "scripts/run_steps.py",
        "scripts/qa-remote-linux.sh",
        "scripts/footage-montage.py",
    ):
        assert gate.check_line("Start-Process -FilePath mpv", rel), rel
    # cmd.exe's `start ""` form belongs to the same group: allowed where the harness opens
    # its one declared window, flagged everywhere else, the app included.
    assert gate.check_line('start "" "video.mp4"', "scripts/footage-live-win.ps1") == []
    assert gate.check_line('start "" "video.mp4"', "coachhud/ui/app.py")
    # The payload test names the string the probe sends, so only the launcher rule is waived
    # there: a secret or an input primitive in that file is still a finding.
    payload = "tests/test_remote_probe_script.py"
    assert gate.check_line('start "" mspaint.exe', payload) == []
    assert gate.check_line("SendInput(hwnd)", payload), "the waiver is the launcher rule only"
    assert gate.check_line('api_key = "sk-live-0123456789abcdef"', payload)
    # A store/launcher URI is different: it resolves through a protocol handler and starts
    # something by name, so it is flagged even inside the carve-out.
    assert gate.check_line('explorer "steam://rungameid/730"', "scripts/footage-live-win.ps1") == [
        "launcher primitive (no game launcher)"
    ]


def test_the_harness_group_is_exactly_the_six_declared_scripts() -> None:
    # "Those six are the only members of this group": the carve-out is a closed list, so a
    # seventh script inheriting the prefix would be a contract change, not a new file.
    declared = {
        "probe-remote-win.sh",
        "probe-remote-linux.sh",
        "visual-remote-win.sh",
        "visual-remote-linux.sh",
        "footage-live-win.ps1",
        "footage-live-linux.sh",
    }
    present = {
        path.name
        for path in (ROOT / "scripts").iterdir()
        if path.name.startswith(("probe-remote-", "visual-remote-", "footage-live-"))
    }
    assert present == declared, sorted(present ^ declared)


def test_a_process_spawn_is_only_allowed_in_the_chokepoint(gate) -> None:
    line = "process = subprocess.Popen(args)"
    assert gate.check_line(line) == []
    assert gate.check_line(line, "coachhud/security/spawn.py") == []
    for stripped in (
        "coachhud/llamacpp/server.py",
        "coachhud/llamacpp/device.py",
        "coachhud/delivery/clipboard.py",
        "coachhud/delivery/tts.py",
        "coachhud/pipeline/context.py",
        "coachhud/pipeline/runner.py",
    ):
        flagged = gate.check_line(line, stripped)
        assert any("process spawn outside the chokepoint" in reason for reason in flagged), stripped
    # Outside coachhud/ the dev scripts legitimately run git, pytest and the gates.
    assert gate.check_line(line, "scripts/run_steps.py") == []


@pytest.mark.parametrize(
    "rel",
    [
        ".env",
        ".build.env",
        "config.local.toml",
        "memory.db",
        ".venv/lib/python3.12/site-packages/x.py",
        # The corpus is third-party gameplay: no frame of it is ever published.
        "replay-corpus/rpg/dialogue-quest/frames/0001.png",
        "replay-corpus/rpg/dialogue-quest/meta.json",
        # Model weights and their partial downloads are never committed either.
        "Ornith-1.5-9B-Q4_K_M.gguf",
        "models/Ornith-1.5-9B-Q4_K_M.gguf",
        "models/Ornith-1.5-9B-Q4_K_M.gguf.part",
        "artifacts/capture-probe/frame.png",
    ],
)
def test_forbidden_paths_are_flagged(gate, rel: str) -> None:
    assert gate.check_path(rel)


def test_the_ignore_file_covers_weights_artefacts_and_footage() -> None:
    """The gate catches a stray file; `.gitignore` is what keeps it out of `git add`."""
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    entries = {line.strip() for line in ignored if line.strip() and not line.startswith("#")}
    for pattern in ("models/", "*.gguf", "*.part", "artifacts/", "replay-corpus/"):
        assert pattern in entries, f".gitignore no longer ignores {pattern}"


def test_repository_is_clean() -> None:
    completed = subprocess.run(
        [sys.executable, str(SCRIPT)], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
